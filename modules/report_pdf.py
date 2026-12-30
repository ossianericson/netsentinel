"""
PDF report generation for NetSentinel — save_pdf_report().

Tries backends in order: weasyprint → headless Edge → headless Chrome.
Extracted from modules/report_exporter.py (S2-2 sprint split).
save_pdf_report() is re-exported from modules/report_exporter for backwards compatibility.
"""

import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Optional

from modules.report_html import generate_html


class NoPdfBackendError(RuntimeError):
    """No PDF engine is installed: weasyprint is absent and no headless Edge/Chrome was found.

    Its own type so a caller can tell the user what to install without reading the message
    (RULE-A2). A ``RuntimeError`` so existing ``except RuntimeError`` callers still catch it.
    ``html`` is what was to be printed, for a caller that can do it itself (ui/print_pdf.py).
    """
    html = ""


def _check_location_takes_the_file(output_path: Path) -> None:
    """Raise the real ``OSError`` if ``output_path`` cannot be written — before any backend runs.

    Measured with Edge installed: headless Edge exits non-zero *with no reason* for a missing
    folder or a protected one, so every such failure used to fall through to
    ``NoPdfBackendError`` ("install Edge"). Opening for append creates nothing that matters and
    never truncates an existing file; a file this check created is removed again.
    """
    existed = output_path.exists()
    with open(output_path, "ab"):
        pass
    if not existed:
        try:
            output_path.unlink()
        except OSError:
            pass  # non-fatal — a backend overwrites it, and a failed run leaves 0 bytes at worst


def save_pdf_report(
    output_path: Path,
    module1_data=None,
    module2_data=None,
    module3_data=None,
    module4_data=None,
    module5_data=None,
    diagnostics_data=None,
    network_info_data=None,
    overall_verdict: str = "",
    overall_level: str = "CLEAN",
    html_content: Optional[str] = None,
) -> Path:
    """
    Generate a PDF report from ``html_content``, or else from the same HTML template as
    save_report() filled with the scan data given.

    Strategy (tries in order):
      1. weasyprint — pure Python, best fidelity (pip install weasyprint)
      2. headless Microsoft Edge (Windows) — msedge.exe --headless --print-to-pdf
      3. headless Google Chrome / Chromium — chrome --headless --print-to-pdf
      4. Fallback — saves HTML and raises RuntimeError listing install options

    Returns the Path to the saved PDF on success.
    Raises OSError if ``output_path`` cannot take a file, NoPdfBackendError (a RuntimeError) if
    no PDF backend is available, and RuntimeError if weasyprint is installed but fails.
    """
    _check_location_takes_the_file(Path(output_path))
    if html_content is None:
        html_content = generate_html(
            module1_data, module2_data, module3_data, module4_data, module5_data,
            diagnostics_data, network_info_data,
            overall_verdict, overall_level,
        )

    # ── Backend 1: weasyprint ───────────────────────────────────────────────
    try:
        import weasyprint  # type: ignore
        weasyprint.HTML(string=html_content).write_pdf(str(output_path))
        return output_path
    except ImportError:
        pass  # non-fatal
    except Exception as exc:
        raise RuntimeError(f"weasyprint failed: {exc}") from exc

    # ── Backends 2 & 3: headless browser ───────────────────────────────────
    with tempfile.NamedTemporaryFile(
        suffix=".html", delete=False, mode="w", encoding="utf-8"
    ) as tmp:
        tmp.write(html_content)
        tmp_html = tmp.name

    try:
        browser_candidates: list = []
        if sys.platform == "win32":
            import os
            browser_candidates += [
                os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(os.environ.get("ProgramFiles", ""), "Microsoft", "Edge", "Application", "msedge.exe"),
                os.path.join(os.environ.get("ProgramFiles(x86)", ""), "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(os.environ.get("ProgramFiles", ""), "Google", "Chrome", "Application", "chrome.exe"),
                os.path.join(os.environ.get("LocalAppData", ""), "Google", "Chrome", "Application", "chrome.exe"),
            ]
        elif sys.platform == "darwin":
            browser_candidates += [
                "/Applications/Google Chrome.app/Contents/MacOS/Google Chrome",
                "/Applications/Microsoft Edge.app/Contents/MacOS/Microsoft Edge",
                "chromium-browser",
                "chromium",
            ]
        else:
            browser_candidates += ["google-chrome", "chromium-browser", "chromium", "microsoft-edge"]

        import os
        pdf_out = str(output_path)
        for browser in browser_candidates:
            if not os.path.isabs(browser) or os.path.isfile(browser):
                try:
                    result = subprocess.run(
                        [
                            browser,
                            "--headless",
                            "--disable-gpu",
                            "--no-sandbox",
                            f"--print-to-pdf={pdf_out}",
                            # as_uri(), not f"file:///{tmp_html}": %TEMP% sits under the
                            # user profile, and `#` is legal in a Windows account name,
                            # so `C:\Users\C#dev\...\tmpX.html` interpolated raw becomes
                            # `file:///C:\Users\C` plus a fragment. Measured on real
                            # headless Edge, that exits 0 and prints an 83,902-byte PDF
                            # of the browser's own "file not found" page — so the caller
                            # sees success and the user opens a report containing a
                            # browser error, rather than reaching the RuntimeError below.
                            Path(tmp_html).as_uri(),
                        ],
                        capture_output=True,
                        timeout=30,
                    )
                    if result.returncode == 0 and Path(pdf_out).exists():
                        return output_path
                except (FileNotFoundError, subprocess.TimeoutExpired):
                    continue
                except Exception:
                    continue
    finally:
        # The report names every device: never leave a copy in the temp folder.
        try:
            Path(tmp_html).unlink(missing_ok=True)
        except OSError:
            pass  # non-fatal

    nobody = NoPdfBackendError(
        "No PDF backend available.\n"
        "Install one of:\n"
        "  pip install weasyprint\n"
        "  OR install Google Chrome or Microsoft Edge"
    )
    nobody.html = html_content
    raise nobody
