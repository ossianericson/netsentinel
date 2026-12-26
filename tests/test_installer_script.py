"""RULE-R5: the Windows app is a folder, and an update never leaves the user without a working app.

Setup itself runs in .github/workflows/branch-windows.yml. These tests keep the parts of the script
that its safety rests on; what happens without them is in docs/spikes/one-folder-build.md.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
_SCRIPT = (ROOT / "installer.iss").read_text(encoding="utf-8-sig")
_LIBRARIES = r"app-{#MyAppVersion}"


def _entries(section: str) -> list[str]:
    parts = _SCRIPT.split(f"\n[{section}]\n", 1)
    body = parts[1].split("\n[", 1)[0] if len(parts) > 1 else ""
    return [line for line in body.splitlines() if line.strip() and not line.startswith(";")]


def test_the_program_file_is_replaced_last():
    """Until then the version before still works, so an update may stop anywhere before it."""
    files = _entries("Files")
    assert files[-1].startswith(r'Source: "dist\NetSentinel\{#MyAppExeName}"; DestDir: "{app}"')
    assert "skipifsourcedoesntexist" not in files[-1]


def test_the_libraries_go_into_a_folder_of_their_own_version():
    """NetSentinel.spec builds the program to look for exactly this folder. The version in the source
    path makes the compiler stop when the build and the script disagree."""
    entry = [line for line in _entries("Files") if "recursesubdirs" in line]
    assert len(entry) == 1
    assert rf'Source: "dist\NetSentinel\{_LIBRARIES}\*"; DestDir: "{{app}}\{_LIBRARIES}"' in entry[0]


def test_other_versions_go_only_after_everything_is_in_place():
    assert not _entries("InstallDelete"), "this runs before the new files are there"
    code = _SCRIPT.split("\n[Code]\n", 1)[1]
    assert re.search(r"if CurStep = ssPostInstall then RemoveOtherVersions\(\);", code)
    assert code.count("DelTree(") == 1
    removal = code.split("procedure RemoveOtherVersions();", 1)[1].split("\nend;\n", 1)[0]
    assert removal.index(rf"not FileExists(Root + '{_LIBRARIES}\offenders.json') then Exit") < removal.index("DelTree(")
    assert rf"CompareText(Found.Name, '{_LIBRARIES}') <> 0" in removal


def test_setup_closes_the_app_that_lives_in_the_tray():
    """It answers a request to close by hiding, and then nothing could be replaced."""
    assert re.search(r"^CloseApplications\s*=\s*force$", _SCRIPT, re.MULTILINE)


def test_setup_stops_the_service_before_it_looks_for_files_in_use_and_starts_it_again():
    """Every update of a PC with the background service ended with "file in use" (exit code 5): Restart
    Manager gets no service out of the way in time. The start is in the last function of all, so the
    version before goes on recording after an update that failed."""
    from svc import _SVC_NAME
    assert f'#define MyAppSvcId       "{_SVC_NAME}"' in _SCRIPT
    code = _SCRIPT.split("\n[Code]\n", 1)[1]
    prepare = code.split("function PrepareToInstall(", 1)[1].split("\nend;\n", 1)[0]
    assert prepare.index("StopService();") < prepare.index("Exit;")
    end = code.split("procedure DeinitializeSetup();", 1)[1].split("\nend;\n", 1)[0]
    assert "if ServiceStopped then" in end
    # Its own "start" looks whether it runs, and tries again: once in six runs it stood still afterwards.
    assert re.search(r"Exec\(ExpandConstant\('\{app\}\\\{#MyAppSvcName\}'\), 'start', ''", end)
    assert "net.exe" not in end, "it starts the service once and does not look"
    assert "if CurUninstallStep = usUninstall then StopService();" in code


def test_the_uninstaller_removes_only_our_own_folder():
    assert _entries("UninstallDelete") == [rf'Type: filesandordirs; Name: "{{app}}\{_LIBRARIES}"']


def test_the_store_package_is_made_in_one_place_from_the_whole_folder():
    script = (ROOT / "packaging" / "build_msix.ps1").read_text(encoding="utf-8")
    assert 'Copy-Item "dist\\NetSentinel" "$stage\\NetSentinel" -Recurse' in script
    for part in ("NetSentinel.exe", r"app-$Version\python311.dll", r"app-$Version\offenders.json"):
        assert f'"{part}"' in script, part
    for workflow in ("release.yml", "branch-windows.yml"):
        text = (ROOT / ".github" / "workflows" / workflow).read_text(encoding="utf-8")
        assert r"packaging\build_msix.ps1 -Version" in text, workflow
        assert "makeappx" not in text, workflow


def test_the_store_manifest_starts_the_program_where_the_package_has_it():
    manifest = (ROOT / "packaging" / "AppxManifest.xml").read_text(encoding="utf-8-sig")
    assert set(re.findall(r'Executable="([^"]+)"', manifest)) == {r"NetSentinel\NetSentinel.exe"}
