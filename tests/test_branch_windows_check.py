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
    assert re.search(r"^    branches: \[develop, linux\]$", triggers, re.MULTILINE)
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


def test_every_machine_that_builds_for_linux_has_what_qt_asks_for():
    """PyInstaller only warns when a library is missing. GitHub's machines lack this one, no other package brings it,
    and v2.9.4 was published without it. Now the build of the packages stops there."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    lists = [re.search(r"apt-get install -y ((?:.*\\\n)+.*)", text).group(1).split()
             for text in (release, *re.split(r"\n  (?=release-steps:|linux-machine:)", _CODE)[1:])]
    assert len(lists) == 3
    for packages in lists:
        assert "libxcb-shape0" in packages


def test_the_referee_is_there_wherever_the_tests_run():
    """scapy tells the tests whether nethelper/ reads a packet right. It is no longer in requirements.txt,
    and a test file that misses it is skipped without a word."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    wanted = re.search(r"^scapy\S+", (ROOT / "requirements-dev.txt").read_text(encoding="utf-8"), re.MULTILINE).group(0)
    jobs = [job for text in (release, _CODE) for job in re.split(r"\n  [\w-]+:\n    (?=name:|runs-on:)", text)
            if re.search(r"pytest tests/ |run_test_suite", job)]
    assert len(jobs) == 5
    for job in jobs:
        assert f'"{wanted}"' in job.partition("app.py --smoke")[0], job[:80]


def test_what_only_root_can_try_is_tried_as_root():
    """The Linux helper gives up every right but one. Nobody but root has any to give up."""
    job = _CODE.split("\n  release-steps:\n", 1)[1].split("\n  service:\n", 1)[0]
    line = next(ln for ln in job.splitlines() if "sudo" in ln and "pytest" in ln)
    assert "tests/test_nethelper_service.py" in line and "tests/test_nethelper_real.py" in line


def test_the_linux_packages_are_tried_on_newer_systems_than_the_one_that_builds_them():
    """v2.9.4 passed every check on Ubuntu 22.04, where it was built, and ended on Network Map on an
    updated 24.04 and 26.04. The branch check and the release both try the packages there, and on Debian."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    for name, job in (("branch check", _CODE.split("\n  release-steps:\n", 1)[1].split("\n  service:\n", 1)[0]),
                      ("release", release.split("\n  build-linux:\n", 1)[1].split("\n  release:\n", 1)[0])):
        built, _, after = job.partition("pyinstaller NetSentinel.spec")
        made, _, after = after.partition("python packaging/linux/build_packages.py")
        assert built and made and "bash tools/try_linux_packages.sh dist" in after, name
    script = (ROOT / "tools" / "try_linux_packages.sh").read_text(encoding="utf-8")
    systems = re.search(r"^SYSTEMS=\((.+)\)$", script, re.MULTILINE).group(1).split()
    assert {"ubuntu:22.04", "ubuntu:24.04", "ubuntu:26.04", "debian:12", "debian:13"} <= set(systems)
    assert "runuser -u someone" in script and script.count("--smoke-maps") >= 3, "as a normal user, as root, and the AppImage"


def test_the_snap_is_tried_with_the_real_sandbox_and_stays_off_the_release_page():
    """Only a whole Ubuntu has snapd. A snap from a file gets no updates, so the page does not offer it, and a fault of the
    store must not hold up the release for Windows."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    snap, publish = release.split("\n  build-snap:\n", 1)[1].split("\n  release:\n", 1)
    machine = _CODE.split("\n  linux-machine:\n", 1)[1].split("\n  service:\n", 1)[0]
    for job in (snap, machine):
        assert "runs-on: ubuntu-24.04" in job, "the base of the snap"
        made, _, after = job.partition("sudo snapcraft pack --destructive-mode")
        assert made and "sudo bash tools/try_snap.sh netsentinel_*_amd64.snap" in after and "snap-review" in after
    assert re.search(r"^    needs: \[build-windows, build-macos, build-linux\]$", publish, re.MULTILINE)
    assert ".snap" not in publish
    script = (ROOT / "tools" / "try_snap.sh").read_text(encoding="utf-8")
    before, command, after = script.partition("\nsnap connect netsentinel:network-control\n")
    assert command and before.count("--smoke-maps") == 1 and "connect_snap" in before and "join_group" in after


def _steps(text: str) -> dict:
    """What each named step of a job runs. Comments are not what it runs."""
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    found = {}
    for step in code.split("\n      - ")[1:]:
        name, _, run = step.partition("\n        run: ")
        if name.startswith("name: ") and run:
            found[name[6:].splitlines()[0]] = re.split(r"\n(?! {10}|\n)", run)[0].rstrip()
    return found


_SNAP_STEPS = ("Build the snap out of the .deb", "The life of the snap inside its sandbox",
               "What the checker of the Snap Store says")


def test_the_checker_of_the_store_gets_a_snap_that_it_may_open():
    """v2.9.5: sudo builds the snap, so it is root's, and snapd lets the checker open only the files of the account that
    starts it. The job failed with a snap that was fine."""
    checked = []
    for path in sorted((ROOT / ".github" / "workflows").glob("*.yml")):
        for name, run in _steps(path.read_text(encoding="utf-8")).items():
            before, checker, _ = run.partition("review-tools.snap-review netsentinel_*_amd64.snap")
            if checker:
                checked.append(path.name)
                assert 'sudo chown "$(id -u):$(id -g)" netsentinel_*_amd64.snap\n' in before, (path.name, name)
    assert checked == ["branch-windows.yml", "release.yml", "snap.yml"]


def test_the_snap_of_a_published_release_is_made_like_the_one_of_the_release():
    """snap.yml makes up for a build-snap that failed. It may prove things and hand out a file, never publish one."""
    workflows = ROOT / ".github" / "workflows"
    text = (workflows / "snap.yml").read_text(encoding="utf-8")
    code = "\n".join(ln for ln in text.splitlines() if not ln.lstrip().startswith("#"))
    release = (workflows / "release.yml").read_text(encoding="utf-8").split("\n  build-snap:\n", 1)[1]
    ours, theirs, branch = _steps(text), _steps(release), _steps(_CODE.split("\n  linux-machine:\n", 1)[1])
    for name in _SNAP_STEPS:
        assert ours[name] == theirs[name] == branch[name], name

    triggers = code.split("\non:\n", 1)[1].split("\npermissions:", 1)[0]
    assert re.findall(r"^  (\w+):", triggers, re.MULTILINE) == ["workflow_dispatch"]
    assert re.findall(r"^permissions:\n((?:  .+\n)+)", code, re.MULTILINE) == ["  contents: read\n"]
    assert code.count("permissions:") == 1 and "persist-credentials: false" in code
    for word in ("secrets.", "GITHUB_TOKEN", "GH_TOKEN", "id-token", "snapcraft upload", "snapcraft login", "gh release"):
        assert word not in code, word
    # The recipe of that release, and a version that was looked at before a shell command gets it.
    assert "ref: refs/tags/v${{ inputs.version }}\n" in code and "sha256sum --check" in code
    assert code.index("Is it a version?") < code.index("actions/checkout@")
    assert all("${{" not in run for run in ours.values())


def test_the_accounts_of_the_trial_get_no_settings_folder_of_github():
    """XDG_CONFIG_HOME of GitHub's own account went along to "someone", who may not open it: the app ended at its start."""
    for name in ("try_linux_packages.sh", "try_snap.sh"):
        script = (ROOT / "tools" / name).read_text(encoding="utf-8")
        assert 0 < script.find('unset "${!XDG_@}"') < script.find("runuser"), name


def test_the_trial_blames_no_package_for_what_the_machine_brings():
    """Docker's images forbid every package to start its service, so the helper was "missing" on all five systems. And the
    tests before it had left their folder in /tmp, which looked like a leftover of the package."""
    script = (ROOT / "tools" / "try_linux_packages.sh").read_text(encoding="utf-8")
    assert "rm -f /usr/sbin/policy-rc.d" in script.split("\nwith_systemd() {", 1)[1].split("\nEND\n", 1)[0]
    assert "-not -path '/tmp/netsentinel-test-*'" in script.split("\nnothing_left() {", 1)[1].split("\n}\n", 1)[0]


def test_the_release_page_has_what_the_linux_build_makes():
    """The one file of v2.9.4 is gone. A name that only one of the lists knows is missing on the page, or has no checksum."""
    release = (ROOT / ".github" / "workflows" / "release.yml").read_text(encoding="utf-8")
    page = (ROOT / "scripts" / "extract_changelog.py").read_text(encoding="utf-8")
    build, publish = release.split("\n  build-linux:\n", 1)[1].split("\n  release:\n", 1)
    for name in ("netsentinel_*_amd64.deb", "NetSentinel-*-x86_64.AppImage"):
        assert f"dist/{name}" in build and f'-name "{name}"' in publish
        assert f"artifacts/linux-packages/{name}" in publish and f"`{name}`" in page
    assert '-name "NetSentinel"' not in publish and "linux-binary" not in release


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
