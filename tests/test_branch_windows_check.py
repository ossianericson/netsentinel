"""The Windows branch check may prove things, never publish them; its log reader must see faults."""

import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "tools"))

import installed_app_check as check  # noqa: E402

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


def test_log_problems_sees_faults_and_ignores_warnings():
    text = ("2026-12-22 10:00:00 WARNING  netsentinel: no route to 1.1.1.1\n"
            "2026-12-22 10:00:01 ERROR    netsentinel: cycle failed\n"
            "Traceback (most recent call last):\n")
    assert len(check.log_problems(text)) == 2


def test_new_text_reads_only_what_was_added_and_all_of_a_rotated_log(tmp_path):
    log = tmp_path / "a.log"
    assert check.new_text(log, 0) == ""
    log.write_bytes(b"old\nnew\n")
    assert check.new_text(log, 4) == "new\n"
    log.write_bytes(b"x\n")
    assert check.new_text(log, 4) == "x\n"
