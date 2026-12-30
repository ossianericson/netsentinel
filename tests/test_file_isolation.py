"""Tests must never read or write the developer's real files (RULE-T8, file half).

`tests/conftest.py` points the per-user profile variables at a per-session temp
directory before any production module is imported. It used to do that with
`os.environ.setdefault(...)`, and Windows always sets LOCALAPPDATA, APPDATA,
USERPROFILE, HOMEDRIVE and HOMEPATH (Linux and macOS always set HOME), so the
redirect never happened: `modules/utils.py::get_app_data_dir()` resolved to the
developer's real `%LOCALAPPDATA%\\NetSentinel`.

Found 2026-12-09: `tests/test_notification_fatigue.py` calls
`router.set_snooze("svc-down-8080", ...)`, which rewrote the developer's real
`notification_snoozes.json`; the same run touched the real `NetSentinel.ini`,
`NetSentinel.db-shm` and several logs. Every later `NotificationRouter()` restores
snoozes from that file, so a timed snooze the developer had set made
`test_alert_model_v3_e2e.py::test_watched_device_off_ten_minutes_one_offline_one_back_online`
deliver no toasts.

`HOME` needs forcing on Windows too: Git Bash exports it, and conftest's
`Path.home()` patch reads it before USERPROFILE. Subprocess children never load
conftest, so they are only safe if they inherit the redirected environment.

The session dir must also go away when the session ends. conftest never deleted
it, and 887 `netsentinel-test-*` dirs sat in %TEMP% (2026-12-10), each with its own
matplotlib font cache and a 2.7 MB scapy cache.
"""
from __future__ import annotations

import ast
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

import pytest

_TESTS_DIR = Path(__file__).resolve().parent
_REPO = _TESTS_DIR.parent

_PROFILE_VARS = (
    ("LOCALAPPDATA", "APPDATA", "USERPROFILE", "HOME")
    if os.name == "nt" else ("HOME", "XDG_CONFIG_HOME")
)


def _conftest():
    """The loaded `tests/conftest.py` module."""
    target = (_TESTS_DIR / "conftest.py").resolve()
    mod = next((m for m in list(sys.modules.values())
                if getattr(m, "__file__", None) and Path(m.__file__).resolve() == target), None)
    if mod is None:
        pytest.fail("tests/conftest.py is not loaded")
    return mod


def _session_root() -> Path:
    """The temp directory conftest created for this session (its `_TMP_APPDATA`)."""
    mod = _conftest()
    if not hasattr(mod, "_TMP_APPDATA"):
        pytest.fail("tests/conftest.py no longer defines _TMP_APPDATA")
    return Path(mod._TMP_APPDATA).resolve()


def _assert_inside_root(label: str, path) -> None:
    root = _session_root()
    resolved = Path(path).resolve()
    assert resolved.is_relative_to(root), (
        f"{label} resolves to {resolved}, outside this session's temp dir {root}. "
        "A test that writes there changes the developer's real files (RULE-T8). "
        "tests/conftest.py must ASSIGN the profile variables, not setdefault() them."
    )


def test_session_root_is_a_fresh_temp_directory():
    root = _session_root()
    assert root.name.startswith("netsentinel-test-"), root
    assert root.parent == Path(tempfile.gettempdir()).resolve(), root


@pytest.mark.parametrize("var", _PROFILE_VARS)
def test_profile_variable_points_into_the_session_root(var):
    assert os.environ.get(var), f"{var} is unset during the test session"
    _assert_inside_root(f"${var}", os.environ[var])


@pytest.mark.skipif(os.name != "nt", reason="HOMEDRIVE/HOMEPATH exist only on Windows")
def test_homedrive_homepath_point_into_the_session_root():
    _assert_inside_root("$HOMEDRIVE$HOMEPATH",
                        os.environ["HOMEDRIVE"] + os.environ["HOMEPATH"])


def test_get_app_data_dir_is_inside_the_session_root():
    from modules.utils import get_app_data_dir
    _assert_inside_root("get_app_data_dir()", get_app_data_dir())


def test_home_directory_lookups_are_inside_the_session_root():
    _assert_inside_root("Path.home()", Path.home())
    _assert_inside_root("Path('~').expanduser()", Path("~").expanduser())
    _assert_inside_root("os.path.expanduser('~')", os.path.expanduser("~"))


def test_known_profile_writers_are_inside_the_session_root():
    """The writers that reached the real profile before the redirect worked."""
    from modules import iot_baseline, network_log_writer
    from modules.notification_router import NotificationRouter
    _assert_inside_root("NotificationRouter._snooze_path()", NotificationRouter._snooze_path())
    _assert_inside_root("network_log_writer._default_log_dir()",
                        network_log_writer._default_log_dir())
    _assert_inside_root("iot_baseline._DEFAULT_BASELINE_PATH",
                        iot_baseline._DEFAULT_BASELINE_PATH)


def test_subprocess_child_inherits_the_redirect():
    """tests/_*_child.py and the app.py launches never load conftest: they are
    hermetic only through the environment they inherit, built the same way here."""
    code = (
        "import json, os\n"
        "from pathlib import Path\n"
        "from modules.utils import get_app_data_dir\n"
        "print(json.dumps({'get_app_data_dir()': str(get_app_data_dir()),\n"
        "                  'Path.home()': str(Path.home()),\n"
        "                  \"os.path.expanduser('~')\": os.path.expanduser('~')}))\n"
    )
    r = subprocess.run(
        [sys.executable, "-c", code], cwd=str(_REPO), capture_output=True, text=True,
        encoding="utf-8", errors="replace", timeout=120,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
    )
    assert r.returncode == 0, r.stderr[-2000:]
    for label, path in json.loads(r.stdout.strip().splitlines()[-1]).items():
        _assert_inside_root(f"child {label}", path)


# --- The session dir is removed when the session ends -------------------------

@pytest.mark.parametrize("import_cli", [
    False,
    # cli.py and svc.py arm faulthandler on a crash-log fd inside get_app_data_dir() at
    # import and never close it; tests/test_error_surfacing_s9.py imports cli in-process.
    pytest.param(True, id="cli-imported-mid-session"),
])
def test_a_finished_session_removes_its_temp_dir(tmp_path, import_cli):
    """A real pytest session, run as a child, must leave no `netsentinel-test-*` dir.

    The child gets its own TEMP, so its conftest creates the session dir inside
    `tmp_path` rather than the real %TEMP%, and nothing leaks even if this fails."""
    temp = tmp_path / "temp"
    temp.mkdir()
    code = (
        "import sys\n"
        "from pathlib import Path\n"
        "import pytest\n"
        "class ImportCli:\n"
        "    def pytest_sessionstart(self, session):\n"
        "        import cli  # noqa: F401\n"
        "        from modules import crash_net\n"
        "        print('CRASH_LOG=' + crash_net.crash_log_path())\n"
        "plugins = [ImportCli()] if sys.argv[3] == '1' else []\n"
        "rc = pytest.main(['-q', '-s', '-p', 'no:cacheprovider', sys.argv[1]], plugins=plugins)\n"
        "conftest = Path(sys.argv[2]).resolve()\n"
        "root = next(m._TMP_APPDATA for m in list(sys.modules.values())\n"
        "            if getattr(m, '__file__', None)\n"
        "            and Path(m.__file__).resolve() == conftest)\n"
        "print('SESSION_DIR=' + str(root))\n"
        "sys.exit(rc)\n"
    )
    tiny = f"{Path(__file__).resolve()}::test_session_root_is_a_fresh_temp_directory"
    r = subprocess.run(
        [sys.executable, "-c", code, tiny, str(_TESTS_DIR / "conftest.py"),
         "1" if import_cli else "0"],
        cwd=str(_REPO), capture_output=True, text=True, encoding="utf-8",
        errors="replace", timeout=300,
        env={**os.environ, "TMPDIR": str(temp), "TEMP": str(temp), "TMP": str(temp),
             "PYTHONIOENCODING": "utf-8"},
    )
    assert r.returncode == 0, (r.stdout + r.stderr)[-3000:]
    lines = [ln for ln in r.stdout.splitlines() if ln.startswith("SESSION_DIR=")]
    assert lines, r.stdout[-3000:]
    root = Path(lines[-1].split("=", 1)[1])
    assert root.name.startswith("netsentinel-test-"), root
    assert root.parent.resolve() == temp.resolve(), (
        f"the child created its session dir at {root}, not in its own TEMP {temp}")
    if import_cli:
        crash = [ln for ln in r.stdout.splitlines() if ln.startswith("CRASH_LOG=")]
        assert crash and Path(crash[-1].split("=", 1)[1]).resolve().is_relative_to(
            root.resolve()), f"cli did not arm its crash log inside {root}: {crash}"
    left = sorted(str(p.relative_to(root)) for p in root.rglob("*")) if root.exists() else []
    assert not root.exists(), (
        f"{root} still exists after the session ended (RULE-T8). conftest must remove "
        f"its session dir at exit. Left behind: {left[:20]}")


def _make_dir(path: Path) -> Path:
    path.mkdir(parents=True)
    (path / "file.txt").write_text("x", encoding="utf-8")
    return path


def test_session_dir_cleanup_refuses_anything_but_a_session_dir(tmp_path, monkeypatch):
    """Only a `netsentinel-test-*` dir directly under the temp dir may be deleted."""
    cleanup = _conftest()._remove_session_dir
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    no_children = lambda: []  # noqa: E731 - isolate the location check from the child check

    refused = [
        _make_dir(tmp_path / "netsentinel-qsettings-abc"),          # another prefix
        _make_dir(tmp_path / "my-netsentinel-test-abc"),            # prefix not at the start
        _make_dir(tmp_path / "netsentinel-testabc"),                # no hyphen
        _make_dir(tmp_path / "sub" / "netsentinel-test-nested"),    # not directly under temp
    ]
    for path in refused:
        cleanup(path, live_children=no_children)
    cleanup(tmp_path, live_children=no_children)                    # the temp dir itself
    cleanup(tmp_path / "netsentinel-test-x" / "..", live_children=no_children)

    for path in refused:
        assert path.exists(), f"cleanup deleted {path}, which is not a session dir"
    assert (tmp_path / "netsentinel-qsettings-abc" / "file.txt").exists()

    session = _make_dir(tmp_path / "netsentinel-test-abc")
    cleanup(session, live_children=no_children)
    assert not session.exists(), "cleanup refused a real session dir: the guard refuses everything"


def test_session_dir_cleanup_skips_while_a_child_process_is_alive(tmp_path, monkeypatch):
    """A live child inherited LOCALAPPDATA and the other profile variables, so it may
    still be writing to the session dir: leave the dir for that run."""
    cleanup = _conftest()._remove_session_dir
    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    session = _make_dir(tmp_path / "netsentinel-test-busy")

    child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
    try:
        cleanup(session)   # the real psutil check
        assert session.exists(), "cleanup deleted the session dir while a child process was alive"
    finally:
        child.kill()
        child.wait(timeout=30)

    cleanup(session, live_children=lambda: None)   # children could not be listed
    assert session.exists(), "cleanup deleted the session dir without knowing about children"
    cleanup(session, live_children=lambda: [object()])
    assert session.exists()
    cleanup(session, live_children=lambda: [])
    assert not session.exists(), "cleanup kept the session dir with no children alive"


def _temp_folders_made_at_import(src: str) -> list[int]:
    """Lines that make a temp file or folder as soon as the file is imported."""
    found, todo = [], list(ast.parse(src).body)
    while todo:
        node = todo.pop()
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)):
            continue
        if isinstance(node, ast.Call):
            made = node.func.id if isinstance(node.func, ast.Name) else getattr(node.func, "attr", "")
            if made in ("mkdtemp", "mkstemp"):
                found.append(node.lineno)
        todo.extend(ast.iter_child_nodes(node))
    return sorted(found)


def test_no_test_file_makes_a_temp_folder_at_import():
    """Collecting the tests imports every file, also when no test of it runs, so nothing
    deletes such a folder: `bump_version.py` counts the tests that way, and the check of the
    Linux packages then found `/tmp/netsentinel-cli-tests-*` left behind (2026-12-30)."""
    assert _temp_folders_made_at_import("import tempfile\nD = tempfile.mkdtemp()\n") == [2]
    assert _temp_folders_made_at_import("def f():\n    return mkdtemp()\n") == []
    found = {p.name: lines for p in sorted(_TESTS_DIR.glob("test_*.py"))
             if (lines := _temp_folders_made_at_import(p.read_text(encoding="utf-8")))}
    assert not found, f"use tmp_path or the session dir of conftest.py instead: {found}"
