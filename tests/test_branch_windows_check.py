"""The Windows branch check may prove things, never publish them; its log reader must see faults."""

import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import installed_app_check as check  # noqa: E402
import service_check  # noqa: E402

_WORKFLOW = (ROOT / ".github" / "workflows" / "branch-windows.yml").read_text(encoding="utf-8")
_CODE = "\n".join(ln for ln in _WORKFLOW.splitlines() if not ln.lstrip().startswith("#"))


def test_runs_only_on_the_work_branch():
    triggers = _CODE.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.findall(r"^  (\w+):", triggers, re.MULTILINE) == ["push"]
    assert re.search(r"^    branches: \[wip/not-released\]$", triggers, re.MULTILINE)
    assert "tags" not in triggers


def test_cannot_release_tag_sign_or_publish():
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", _CODE, re.MULTILINE) == ["  contents: read\n"]
    assert _CODE.count("permissions:") == 1
    assert _CODE.count("actions/checkout@") == _CODE.count("persist-credentials: false")
    for word in ("secrets.", "GITHUB_TOKEN", "id-token", "git push", "git tag", "cosign", "signtool",
                 "gh release", "upload-artifact", "wingetcreate", "action-gh-release"):
        assert word not in _CODE, word


def test_every_system_is_tried_the_way_the_release_does_it():
    """The tag was already public when the first release run of v2.8.0 failed in the tests of macOS and
    Linux, and that of v2.9.0 on Windows: the check set PYTHONIOENCODING, which the release does not."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    job = _CODE.split("\n  release-steps:\n", 1)[1].split("\n  installer:\n", 1)[0]
    suite = "python -m pytest tests/ -v --tb=short --cov=. --cov-report=html:htmlcov"
    for step in ("macos-latest", "ubuntu-22.04", "python app.py --smoke", "pyinstaller NetSentinel.spec",
                 "ditto -c -k --sequesterRsrc --keepParent dist/NetSentinel.app dist/NetSentinel-macOS.zip",
                 "codesign --verify --deep --strict unzipped/NetSentinel.app",
                 suite, 'python-version: "3.11"'):
        assert step in job and step in release, step

    def step_env(text, name):
        step = text.split(f"- name: {name}\n", 1)[1].split("\n      - ", 1)[0]
        return re.findall(r"^          (\w+): (.+)$", step.split("run:", 1)[0], re.MULTILINE)
    windows = _CODE.split("\n  tests:\n", 1)[1].split("\n  live:\n", 1)[0]
    assert re.search(r"- mode: one process\n +run: " + re.escape(suite), windows)
    theirs = step_env(release.split("\n  build-windows:\n", 1)[1], "Run tests")
    assert theirs == [("QT_QPA_PLATFORM", "offscreen")]
    assert step_env(windows, "Run the full test suite") == step_env(job, "Run tests") == theirs

    def packages(text):
        return re.search(r"apt-get install -y ((?:.*\\\n)+.*)", text).group(1).replace("\\\n", " ").split()
    assert packages(job) == packages(release)


def test_log_problems_sees_faults_and_ignores_warnings():
    text = ("2026-12-22 10:00:00 WARNING  netsentinel: no route to 1.1.1.1\n"
            "2026-12-22 10:00:01 ERROR    netsentinel: cycle failed\n"
            "Traceback (most recent call last):\n")
    assert len(check.log_problems(text)) == 2


def test_a_window_whose_title_bar_is_above_the_screen_is_a_problem():
    room = (0, 0, 1024, 728)
    assert check.off_screen((-208, -86, 1232, 814), room), "where v2.8.0 opened on a small screen"
    assert not check.off_screen((0, 0, 1024, 728), room)
    assert not check.off_screen((-8, 0, 1032, 736), room), "the invisible border is no problem"
    assert not check.off_screen((100, 50, 1100, 800), room), "too large, but the title bar is there"


def test_new_text_reads_only_what_was_added_and_all_of_a_rotated_log(tmp_path):
    log = tmp_path / "a.log"
    assert check.new_text(log, 0) == ""
    log.write_bytes(b"old\nnew\n")
    assert check.new_text(log, 4) == "new\n"
    log.write_bytes(b"x\n")
    assert check.new_text(log, 4) == "x\n"


def test_a_newer_version_is_tried_over_the_newest_release():
    """RELEASED_VERSION is the version that users have; the update to the next one has to work."""
    version = re.search(r'setApplicationVersion\("([^"]+)"\)', (ROOT / "app.py").read_text(encoding="utf-8")).group(1)
    released = re.search(r'^  RELEASED_VERSION: "([^"]+)"$', _CODE, re.MULTILINE).group(1)
    rehearsed = re.search(r'^  REHEARSAL_VERSION: "([^"]+)"$', _CODE, re.MULTILINE).group(1)
    assert version in (released, rehearsed)
    assert [int(n) for n in rehearsed.split(".")] > [int(n) for n in released.split(".")]
    assert f"ref: v{released}\n" in _CODE


def test_a_packaged_app_keeps_its_data_in_a_folder_of_its_own(monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", "L")
    folder = check.app_data_dir("Owner.NetSentinel_abc!NetSentinel")
    assert folder == Path("L", "Packages", "Owner.NetSentinel_abc", "LocalCache", "Local", "NetSentinel")


def test_how_the_last_session_ended_is_read_from_the_newest_record(tmp_path):
    assert check.last_session_was_clean(tmp_path) is None
    (tmp_path / "sessions").mkdir()
    for age, clean in ((20, True), (10, False)):
        record = tmp_path / "sessions" / f"{age}.json"
        record.write_text('{"clean_exit": %s}' % str(clean).lower(), encoding="utf-8")
        os.utime(record, (1_700_000_000 - age, 1_700_000_000 - age))
    assert check.last_session_was_clean(tmp_path) is False


def test_a_service_that_stands_still_fails_the_check_and_says_why(monkeypatch, capsys):
    """On 2026-12-26 it was "Stopped" three minutes after Setup had started it, and no line said why."""
    rounds, told = iter([(True, "running"), (False, "stopped")]), []
    monkeypatch.setattr(service_check, "one_start", lambda _exe: next(rounds))
    monkeypatch.setattr(service_check, "tell", lambda: told.append(1))
    monkeypatch.setattr(sys, "argv", ["service_check.py", "NetSentinel-svc.exe", "--times", "2"])
    assert service_check.main() == 1 and told == [1]
    assert "1 of 2 starts worked" in capsys.readouterr().out
    step = _CODE.split("- name: The background service runs and writes its log\n", 1)[1].split("\n      - ", 1)[0]
    assert "python tools/service_check.py --tell" in step
