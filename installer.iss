; ============================================================================
; NetSentinel — Inno Setup installer script
;
; Builds a standard Windows setup EXE that:
;   • Installs NetSentinel.exe with its libraries, NetSentinel-cli.exe, NetSentinel-svc.exe
;   • Creates Start Menu shortcut
;   • Optionally creates a Desktop shortcut
;   • Registers in Add / Remove Programs (required for winget)
;   • Adds the install dir to PATH so  `netsentinel-cli`  works from any terminal
;   • Optionally installs the background Windows service
;   • Writes an Uninstaller
;
; Prerequisites (build machine only):
;   Inno Setup 6.x  — https://jrsoftware.org/isdl.php
;   ISPP (preprocessor) — included with Inno Setup 6
;
; Usage:
;   iscc installer.iss
;
; Or run via GitHub Actions (see .github/workflows/release.yml).
; The output file is:  dist\NetSentinel-Setup-{version}.exe
; ============================================================================

#define MyAppName        "NetSentinel"
#define MyAppVersion     "2.9.3"
#define MyAppPublisher   "NetSentinel Project"
#define MyAppURL         "https://github.com/ossianericson/netsentinel"
#define MyAppExeName     "NetSentinel.exe"
#define MyAppCliName     "NetSentinel-cli.exe"
#define MyAppSvcName     "NetSentinel-svc.exe"
#define MyAppSvcId       "NetSentinelLogger"
#define MyAppID          "com.netsentinel.app"
#define OoklaCliId       "Ookla.Speedtest.CLI"

[Setup]
; ── Identity ────────────────────────────────────────────────────────────────
AppId                     = {#MyAppID}
AppName                   = {#MyAppName}
AppVersion                = {#MyAppVersion}
AppVerName                = {#MyAppName} {#MyAppVersion}
AppPublisher              = {#MyAppPublisher}
AppPublisherURL           = {#MyAppURL}
AppSupportURL             = {#MyAppURL}/issues
AppUpdatesURL             = {#MyAppURL}/releases

; ── Install paths ────────────────────────────────────────────────────────────
DefaultDirName            = {autopf}\{#MyAppName}
DefaultGroupName          = {#MyAppName}
DisableProgramGroupPage   = yes

; ── Output ───────────────────────────────────────────────────────────────────
OutputDir                 = dist
OutputBaseFilename        = NetSentinel-Setup-{#MyAppVersion}
SetupIconFile             = assets\icons\NetSentinel.ico
Compression               = lzma2/ultra64
SolidCompression          = yes
WizardStyle               = modern

; ── Version metadata (the setup stub's own PE resource) ──────────────────────
; The setup stub is the file Microsoft Defender's dynamic test actually downloads
; and scans. It carried no VERSIONINFO at all, which is a reputation penalty on an
; unsigned binary — see packaging/version_info.py for the same fix on the payload
; exes, and winget PR #430336 for what it cost. All values come from the defines
; above, which bump_version.py already maintains, so this adds no new bump target.
VersionInfoVersion        = {#MyAppVersion}
VersionInfoProductVersion = {#MyAppVersion}
VersionInfoProductName    = {#MyAppName}
VersionInfoCompany        = {#MyAppPublisher}
VersionInfoDescription    = {#MyAppName} Setup
VersionInfoCopyright      = Copyright (C) {#MyAppPublisher}. MIT Licence.

; ── Architecture ─────────────────────────────────────────────────────────────
ArchitecturesInstallIn64BitMode = x64compatible

; ── Privilege & UAC ──────────────────────────────────────────────────────────
; STP/Storm modules need raw sockets → installer asks for admin.
; The shortcut uses runas so the app itself elevates on launch.
PrivilegesRequired        = admin
PrivilegesRequiredOverridesAllowed = dialog commandline

; ── Uninstaller ──────────────────────────────────────────────────────────────
UninstallDisplayIcon      = {app}\{#MyAppExeName}
UninstallDisplayName      = {#MyAppName} {#MyAppVersion}
CreateUninstallRegKey     = yes

; ── A running app ────────────────────────────────────────────────────────────
; NetSentinel runs in the tray all day. Setup asks it to close, and ends it when it does not.
; Nothing is lost: every measurement is in the database as soon as it was taken.
CloseApplications         = force

; ── Misc ──────────────────────────────────────────────────────────────────────
; PATH change requires re-login
ChangesEnvironment        = yes

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon";    Description: "{cm:CreateDesktopIcon}";                              GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "addtopath";      Description: "Add NetSentinel CLI to system PATH";                  GroupDescription: "Command line integration"; Flags: checkedonce
Name: "installservice"; Description: "Install NetSentinel as a background Windows service (requires Administrator)"; GroupDescription: "Background monitoring"; Flags: unchecked

; ── Ookla Speedtest CLI task ────────────────────────────────────────────────────────────────
; Checked by default — users who don't want it can uncheck.
; Installed via winget (Ookla.Speedtest.CLI) so no binary redistribution.
; NetSentinel works perfectly without it; this just unlocks 1 Gbps+ test speeds.
Name: "installookla";   Description: "Install Ookla Speedtest CLI (recommended — enables 1 Gbps+ speed tests)"; GroupDescription: "Speed testing"; Flags: checkedonce

[Files]
; Application icon
Source: "assets\icons\NetSentinel.ico"; DestDir: "{app}"; Flags: ignoreversion

; The libraries of the GUI, in a folder named after the version. See RemoveOtherVersions below.
Source: "dist\NetSentinel\app-{#MyAppVersion}\*"; DestDir: "{app}\app-{#MyAppVersion}"; Flags: ignoreversion recursesubdirs createallsubdirs

; CLI executable (installed to the same folder so PATH addition works)
Source: "dist\{#MyAppCliName}";     DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

; Service executable
Source: "dist\{#MyAppSvcName}";     DestDir: "{app}"; Flags: ignoreversion skipifsourcedoesntexist

; Bundled OUI offenders database
Source: "offenders.json";           DestDir: "{app}"; Flags: ignoreversion

; Npcap stub reminder (not bundled — Npcap has its own licence)
Source: "tools\diagnose-network.ps1"; DestDir: "{app}\tools"; Flags: ignoreversion skipifsourcedoesntexist

; GUI executable. Keep it last: until it is replaced, the version before still works.
Source: "dist\NetSentinel\{#MyAppExeName}"; DestDir: "{app}"; Flags: ignoreversion

[UninstallDelete]
Type: filesandordirs; Name: "{app}\app-{#MyAppVersion}"

[Icons]
; Start Menu
Name: "{group}\{#MyAppName}";                     Filename: "{app}\{#MyAppExeName}"; Parameters: ""; WorkingDir: "{app}"; IconFilename: "{app}\NetSentinel.ico"
Name: "{group}\{#MyAppName} CLI";                 Filename: "{app}\{#MyAppCliName}"; WorkingDir: "{app}"
Name: "{group}\Uninstall {#MyAppName}";           Filename: "{uninstallexe}"

; Desktop (optional)
Name: "{autodesktop}\{#MyAppName}";               Filename: "{app}\{#MyAppExeName}"; Tasks: desktopicon; IconFilename: "{app}\NetSentinel.ico"

[Registry]
; Add install dir to system PATH
Root: HKLM; Subkey: "SYSTEM\CurrentControlSet\Control\Session Manager\Environment"; ValueType: expandsz; ValueName: "Path"; ValueData: "{olddata};{app}"; Check: PathNotInPath('{app}'); Tasks: addtopath; Flags: preservestringtype

[Run]
; ── Ookla Speedtest CLI install (optional task) ───────────────────────────────────────────────
; Runs: winget install --id Ookla.Speedtest.CLI --silent --accept-package-agreements
; No binary is redistributed — winget downloads directly from Ookla's servers.
; The --source winget flag avoids disambiguation prompts.
; Failure is silently ignored — NetSentinel falls back to its built-in multithreaded
; backend if the CLI is not present.
Filename: "cmd.exe"; \
  Parameters: "/c winget install --id {#OoklaCliId} --source winget --silent --accept-package-agreements --accept-source-agreements 2>nul"; \
  Flags: runhidden waituntilterminated; \
  Tasks: installookla; \
  Check: ShouldInstallOokla; \
  StatusMsg: "Installing Ookla Speedtest CLI (for 1 Gbps+ speed tests)..."

; ── Speedtest firewall rules ──────────────────────────────────────────────────
; Added with the installer's admin context so Windows Firewall never blocks
; speed tests. Covers the Python backends running inside NetSentinel.exe.
; Ports: 443 (HTTPS), 8080 (Ookla streams), 5060 (Ookla latency probes).
; Delete first to handle clean reinstalls without duplicate rules.
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Speedtest"" >nul 2>&1"; Flags: runhidden waituntilterminated
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Speedtest UDP"" >nul 2>&1"; Flags: runhidden waituntilterminated
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""NetSentinel Speedtest"" dir=out action=allow protocol=TCP program=""{app}\{#MyAppExeName}"" remoteport=443,8080,5060"; Flags: runhidden waituntilterminated
Filename: "netsh"; Parameters: "advfirewall firewall add rule name=""NetSentinel Speedtest UDP"" dir=out action=allow protocol=UDP program=""{app}\{#MyAppExeName}"" remoteport=8080,5060"; Flags: runhidden waituntilterminated

; Best-effort: add rules for speedtest.exe once Ookla CLI is installed.
; Uses the WinGet per-user symlink path; silently skipped if not present.
Filename: "cmd.exe"; Parameters: "/c if exist ""{localappdata}\Microsoft\WinGet\Links\speedtest.exe"" (netsh advfirewall firewall delete rule name=""NetSentinel Ookla Speedtest"" >nul 2>&1 & netsh advfirewall firewall add rule name=""NetSentinel Ookla Speedtest"" dir=out action=allow protocol=TCP program=""{localappdata}\Microsoft\WinGet\Links\speedtest.exe"" remoteport=443,8080,5060 & netsh advfirewall firewall add rule name=""NetSentinel Ookla Speedtest UDP"" dir=out action=allow protocol=UDP program=""{localappdata}\Microsoft\WinGet\Links\speedtest.exe"" remoteport=8080,5060)"; Flags: runhidden waituntilterminated; Tasks: installookla

; Install service after copy (optional task)
Filename: "{app}\{#MyAppSvcName}"; Parameters: "install"; Flags: runhidden waituntilterminated; Tasks: installservice; StatusMsg: "Installing background service..."
Filename: "{app}\{#MyAppSvcName}"; Parameters: "start";   Flags: runhidden waituntilterminated; Tasks: installservice; StatusMsg: "Starting background service..."

; Offer to launch the app after installation
Filename: "{app}\{#MyAppExeName}"; Description: "{cm:LaunchProgram,{#StringChange(MyAppName, '&', '&&')}}"; Flags: nowait postinstall skipifsilent

[UninstallRun]
; Stop and remove the service if it was installed
Filename: "{app}\{#MyAppSvcName}"; Parameters: "--wait 20 stop"; Flags: runhidden waituntilterminated; RunOnceId: "StopService"
Filename: "{app}\{#MyAppSvcName}"; Parameters: "remove";         Flags: runhidden waituntilterminated; RunOnceId: "RemoveService"

; Note: Ookla CLI is NOT uninstalled here — it's a separate package the user may
; want to keep for other uses. Users can uninstall it via:
;   winget uninstall Ookla.Speedtest.CLI

; Remove speedtest firewall rules added at install time
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Speedtest"" >nul 2>&1"; Flags: runhidden
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Speedtest UDP"" >nul 2>&1"; Flags: runhidden
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Ookla Speedtest"" >nul 2>&1"; Flags: runhidden
Filename: "cmd.exe"; Parameters: "/c netsh advfirewall firewall delete rule name=""NetSentinel Ookla Speedtest UDP"" >nul 2>&1"; Flags: runhidden

[Code]
var
  ServiceStopped: Boolean;

// The background service holds its program file, and Restart Manager, which closes the app, does not get
// a service out of the way in time: the update ended with "file in use". "net stop" waits until it has
// stopped, and succeeds only when it was running. Its program is one packed file that tidies up after
// itself for a moment more.
procedure StopService();
var
  ProgramFile: String;
  ResultCode, Attempt: Integer;
  Held: TFileStream;
begin
  ProgramFile := ExpandConstant('{app}\{#MyAppSvcName}');
  if not FileExists(ProgramFile) then Exit;
  if Exec(ExpandConstant('{sys}\net.exe'), 'stop {#MyAppSvcId}', '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    ServiceStopped := ResultCode = 0;
  if not ServiceStopped then Exit;
  for Attempt := 1 to 40 do
  begin
    try
      Held := TFileStream.Create(ProgramFile, fmOpenReadWrite);
      Held.Free;
      Exit;
    except
      Sleep(500);
    end;
  end;
end;

// Also after an update that ended half-way: the version before goes on recording. This "start" looks
// whether the service runs, and tries again when it does not.
procedure DeinitializeSetup();
var
  ResultCode: Integer;
begin
  if ServiceStopped then
    Exec(ExpandConstant('{app}\{#MyAppSvcName}'), 'start', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
end;

procedure CurUninstallStepChanged(CurUninstallStep: TUninstallStep);
begin
  if CurUninstallStep = usUninstall then StopService();
end;

// Every version has its libraries in a folder of its own, such as app-2.9.2. An update puts the new
// ones next to the old ones and replaces the program file last, so when it stops half-way (a full
// disk, another person on this PC still has the app open) the version before still works. The
// folders of other versions go at the very end. offenders.json tells ours from somebody else's.
procedure RemoveOtherVersions();
var
  Root: String;
  Found: TFindRec;
begin
  Root := ExpandConstant('{app}\');
  if not FileExists(Root + 'app-{#MyAppVersion}\offenders.json') then Exit;
  if not FindFirst(Root + 'app-*', Found) then Exit;
  try
    repeat
      if (CompareText(Found.Name, 'app-{#MyAppVersion}') <> 0) and
         FileExists(Root + Found.Name + '\offenders.json') then
        DelTree(Root + Found.Name, True, True, True);
    until not FindNext(Found);
  finally
    FindClose(Found);
  end;
end;

procedure CurStepChanged(CurStep: TSetupStep);
begin
  if CurStep = ssPostInstall then RemoveOtherVersions();
end;

// Helper: check whether a path segment is already in the system PATH
function PathNotInPath(const PathToAdd: string): Boolean;
var
  CurrentPath: string;
begin
  if not RegQueryStringValue(HKLM,
    'SYSTEM\CurrentControlSet\Control\Session Manager\Environment',
    'Path', CurrentPath) then
  begin
    Result := True;
    Exit;
  end;
  Result := Pos(LowerCase(PathToAdd), LowerCase(CurrentPath)) = 0;
end;

// Helper: check if an executable exists anywhere on PATH
function FindProc(const ExeName: String): Boolean;
var
  ResultCode: Integer;
begin
  Result := Exec(ExpandConstant('{cmd}'), '/c where ' + ExeName + ' >nul 2>&1', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Result := Result and (ResultCode = 0);
end;

// Guard: skip Ookla CLI installation during silent/automated runs.
// Winget validation sandboxes run /VERYSILENT — a nested winget call hangs,
// times out, and causes the outer installer to return E_ABORT (0x80004004).
// Interactive users still get the install; headless/CI runs skip it cleanly.
function ShouldInstallOokla(): Boolean;
begin
  Result := not WizardSilent();
end;

// Before the files: the service stops (Setup looks for files in use only after this function).
// Then the pre-installation check: warn if winget is missing when Ookla CLI task is selected
function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  NeedsRestart := False;
  StopService();

  if not IsTaskSelected('installookla') then Exit;

  // Check common winget location and PATH
  if FileExists(ExpandConstant('{localappdata}\Microsoft\WindowsApps\winget.exe')) then Exit;
  if FindProc('winget') then Exit;

  // winget not found — warn interactively only; silent installs (winget validation) must not block
  if not WizardSilent then
    MsgBox(
      'The Ookla Speedtest CLI could not be automatically installed because winget ' +
      '(Windows Package Manager) was not found on this system.' + #13#10 + #13#10 +
      'NetSentinel will still work — it includes a built-in multithreaded speed test backend.' + #13#10 + #13#10 +
      'To get 1 Gbps+ speed tests later, install the Ookla CLI manually:' + #13#10 +
      '  1. Install winget from the Microsoft Store (App Installer)' + #13#10 +
      '  2. Run: winget install Ookla.Speedtest.CLI' + #13#10 + #13#10 +
      'Or use the "Install via winget" button in the Speed Test page inside NetSentinel.',
      mbInformation, MB_OK
    );
end;


