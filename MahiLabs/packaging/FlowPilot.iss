; Inno Setup script for the FlowPilot Windows installer.
;
; Produces FlowPilot-<version>-windows-x64-setup.exe.
;
; Chosen over NSIS because Inno Setup ships with the GitHub Windows runner
; (choco install innosetup), handles the uninstaller, the Start Menu group and
; the App Paths registration without plugins, and its generated uninstaller is
; signed with the same certificate as the installer when one is configured.
;
; Build (from MahiLabs/):
;   iscc packaging\FlowPilot.iss /DAppVersion=0.1.0
;
; Everything below refers to packaging\dist\, which build_windows.ps1 populates
; with MahiFlow\ and MahiMesh\ from PyInstaller.

#ifndef AppVersion
  #define AppVersion "0.1.0"
#endif

#define AppPublisher "Mahi Labs"
#define AppURL "https://github.com/roostersepta-sudo/FlowPilot"
#define AppExeName "mahiflow.exe"

[Setup]
AppId={{8E4C1A2F-3B7D-4C56-9A18-6F2D5E9B0C47}
AppName=FlowPilot
AppVersion={#AppVersion}
AppVerName=FlowPilot {#AppVersion}
AppPublisher={#AppPublisher}
AppPublisherURL={#AppURL}
AppSupportURL={#AppURL}/issues
AppUpdatesURL={#AppURL}/releases
DefaultDirName={autopf}\FlowPilot
DefaultGroupName=FlowPilot
DisableProgramGroupPage=yes
LicenseFile=..\LICENSE
OutputDir=dist
OutputBaseFilename=FlowPilot-{#AppVersion}-windows-x64-setup
Compression=lzma2/max
SolidCompression=yes
; The frozen tree contains Qt, VTK and ~2,600 icons; a 32-bit installer cannot
; address the resulting layout reliably.
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
; Qt's WebEngine-free build still uses shader cache directories; asking for
; them up front avoids unexplained first-run pauses.
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
WizardStyle=modern
UninstallDisplayName=FlowPilot {#AppVersion}
UninstallDisplayIcon={app}\MahiFlow\{#AppExeName}
; A stable AppUserModelID is what lets the taskbar group the two applications
; separately instead of showing the Python launcher's icon.
AppMutEx=FlowPilotSetup

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "quicklaunchicon"; Description: "{cm:CreateQuickLaunchIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked; OnlyBelowVersion: 6.1

[Files]
; Both applications, side by side, so a single install covers meshing and
; solving. Each is a self-contained PyInstaller onedir tree.
Source: "dist\MahiFlow\*"; DestDir: "{app}\MahiFlow"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "dist\MahiMesh\*"; DestDir: "{app}\MahiMesh"; Flags: ignoreversion recursesubdirs createallsubdirs
Source: "..\resources\mahiflow.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\resources\mahimesh.ico"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\LICENSE"; DestDir: "{app}"; Flags: ignoreversion
Source: "..\..\README.md"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\MahiFlow"; Filename: "{app}\MahiFlow\{#AppExeName}"; WorkingDir: "{app}\MahiFlow"; IconFilename: "{app}\mahiflow.ico"
Name: "{group}\MahiMesh"; Filename: "{app}\MahiMesh\mahimesh.exe"; WorkingDir: "{app}\MahiMesh"; IconFilename: "{app}\mahimesh.ico"
Name: "{group}\{cm:UninstallProgram,FlowPilot}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\MahiFlow"; Filename: "{app}\MahiFlow\{#AppExeName}"; WorkingDir: "{app}\MahiFlow"; IconFilename: "{app}\mahiflow.ico"; Tasks: desktopicon
Name: "{autodesktop}\MahiMesh"; Filename: "{app}\MahiMesh\mahimesh.exe"; WorkingDir: "{app}\MahiMesh"; IconFilename: "{app}\mahimesh.ico"; Tasks: desktopicon

[Run]
Filename: "{app}\MahiFlow\{#AppExeName}"; Description: "{cm:LaunchProgram,MahiFlow}"; Flags: nowait postinstall skipifsilent

[Registry]
; Register the case file extension so double-clicking a .fp file opens it.
Root: HKA; Subkey: "Software\Classes\.fp"; ValueType: string; ValueName: ""; ValueData: "FlowPilot.Case"; Flags: uninsdeletevalue
Root: HKA; Subkey: "Software\Classes\FlowPilot.Case"; ValueType: string; ValueName: ""; ValueData: "FlowPilot Case"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Classes\FlowPilot.Case\DefaultIcon"; ValueType: string; ValueName: ""; ValueData: "{app}\mahiflow.ico"
Root: HKA; Subkey: "Software\Classes\FlowPilot.Case\shell\open\command"; ValueType: string; ValueName: ""; ValueData: """{app}\MahiFlow\{#AppExeName}"" ""%1"""
; App Paths: lets Win+R find mahiflow, and gives the shell a place to look for
; the application when a user types its name.
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\mahiflow.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\MahiFlow\{#AppExeName}"; Flags: uninsdeletekey
Root: HKA; Subkey: "Software\Microsoft\Windows\CurrentVersion\App Paths\mahimesh.exe"; ValueType: string; ValueName: ""; ValueData: "{app}\MahiMesh\mahimesh.exe"; Flags: uninsdeletekey

[UninstallDelete]
; Qt and VTK write caches into the application directory on first run; they are
; not part of the installed tree, so remove them explicitly.
Type: filesandordirs; Name: "{app}\MahiFlow\_internal\PySide6\qml"
Type: filesandordirs; Name: "{app}\MahiFlow\_internal\cache"
Type: dirifempty; Name: "{app}"

[Code]
// Refuse to install over a running copy. Replacing DLLs under a live process
// produces a half-updated tree that fails in confusing ways, so this check is
// cheaper than the bug report it prevents.
function IsMahiflowRunning(): Boolean;
var
  ResultCode: Integer;
begin
  Result := False;
  if Exec('cmd.exe', '/c tasklist /FI "IMAGENAME eq mahiflow.exe" /NH | find /I "mahiflow.exe" >nul',
          '', SW_HIDE, ewWaitUntilTerminated, ResultCode) then
    Result := ResultCode = 0;
end;

function InitializeSetup(): Boolean;
begin
  if IsMahiflowRunning() then
  begin
    MsgBox('MahiFlow is running. Close it and run this installer again.', mbError, MB_OK);
    Result := False;
  end
  else
    Result := True;
end;
