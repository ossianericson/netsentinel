"""A5 guard: no fixed public resolver address in user-facing text or code (audit F8).

Advice such as "switch to 1.1.1.1 or 8.8.8.8" is wrong where those resolvers are blocked
(mainland China, filtered corporate and school networks), and code keyed on them ignores a
custom Probe Targets profile. Advice names the user's own DNS Benchmark result instead
(``modules/network_benchmark.py::_dns_tip``) or uses neutral wording.

Docstrings are skipped (developer documentation). Teaching text that explains how DNS
works may name well-known resolvers; it is allow-listed by file with the reason.
"""
import ast
import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_RESOLVER = re.compile(
    r"(?<!\d)(?<!\d\.)(8\.8\.8\.8|8\.8\.4\.4|1\.1\.1\.1|1\.0\.0\.1|9\.9\.9\.9|149\.112\.112\.112|"
    r"208\.67\.22[02]\.22[02])(?!\.?\d)"
)

ALLOWED = {
    "modules/probe_settings.py": "the default Probe Targets profile itself",
    "modules/lab_scenarios.py": "Lab Mode (Education) teaching answers",
    "ui/help_tab.py": "Help & Reference teaching text",
    "ui/pages/protocol_viz_page.py": "Protocol Visualizer teaching text",
}


def _docstring_nodes(tree: ast.AST) -> set[int]:
    ids = set()
    for node in ast.walk(tree):
        if isinstance(node, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)):
            body = getattr(node, "body", [])
            if body and isinstance(body[0], ast.Expr) and isinstance(body[0].value, ast.Constant):
                ids.add(id(body[0].value))
    return ids


def _violations() -> list[str]:
    found = []
    for folder in ("modules", "ui", "workers"):
        for path in sorted((ROOT / folder).rglob("*.py")):
            rel = path.relative_to(ROOT).as_posix()
            if rel in ALLOWED:
                continue
            tree = ast.parse(path.read_text(encoding="utf-8"))
            docs = _docstring_nodes(tree)
            for node in ast.walk(tree):
                if (isinstance(node, ast.Constant) and isinstance(node.value, str)
                        and id(node) not in docs and _RESOLVER.search(node.value)):
                    found.append(f"{rel}:{node.lineno}: {node.value[:70]!r}")
    return found


def test_no_public_resolver_literal_outside_teaching_text():
    found = _violations()
    assert not found, (
        "Fixed public resolver addresses (audit F8/A5). Read the address from "
        "load_probe_settings(), name the user's own DNS Benchmark result, or word the "
        "advice neutrally:\n  " + "\n  ".join(found)
    )


def test_allow_list_entries_exist():
    for rel in ALLOWED:
        assert (ROOT / rel).is_file(), rel
