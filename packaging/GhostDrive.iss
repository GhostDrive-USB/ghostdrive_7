; Inno Setup script for the Windows installer.
; Built in CI with: ISCC.exe /DAppVersion=<version> /DStageDir=<abs path to stage> GhostDrive.iss
; The stage folder contains: GhostDrive\, GhostDriveAgents\, core\
;
; Per-user install (no admin rights needed). core\ is installed BESIDE the app
; folder, which is where main.py looks for it.

#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif
#ifndef StageDir
  #define StageDir "stage"
#endif

[Setup]
AppId={{6F1B2C9E-4D1A-4C8B-9E0A-5A3D7C2B1F00}
AppName=GhostDrive
AppVersion={#AppVersion}
AppPublisher=GhostDrive
DefaultDirName={localappdata}\GhostDrive
DefaultGroupName=GhostDrive
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
; Relative paths resolve from this script's folder, so ..\output is the repo root's output\.
OutputDir=..\output
OutputBaseFilename=GhostDrive-Setup-x64
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
SetupIconFile=ghost.ico
UninstallDisplayIcon={app}\GhostDrive\GhostDrive.exe

[Files]
Source: "{#StageDir}\GhostDrive\*"; DestDir: "{app}\GhostDrive"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#StageDir}\GhostDriveAgents\*"; DestDir: "{app}\GhostDriveAgents"; Flags: recursesubdirs createallsubdirs ignoreversion
Source: "{#StageDir}\core\*"; DestDir: "{app}\core"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{group}\GhostDrive"; Filename: "{app}\GhostDrive\GhostDrive.exe"
Name: "{autodesktop}\GhostDrive"; Filename: "{app}\GhostDrive\GhostDrive.exe"; Tasks: desktopicon

[Tasks]
Name: "desktopicon"; Description: "Create a desktop shortcut"; Flags: unchecked

[Run]
Filename: "{app}\GhostDrive\GhostDrive.exe"; Description: "Launch GhostDrive"; Flags: nowait postinstall skipifsilent
