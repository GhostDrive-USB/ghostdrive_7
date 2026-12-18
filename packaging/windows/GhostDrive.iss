; Inno Setup script for GhostDrive on Windows.
; Built by CI:  iscc /DAppVersion=1.2.3 /DStageDir=release\GhostDrive /Orelease packaging\windows\GhostDrive.iss
;
; Installs the same portable folder that packaging/package.py stages, per user and
; without admin rights. The default folder is under %LOCALAPPDATA%, which is
; writable (the app keeps its data next to itself) and short enough to stay
; clear of Windows' 260-character path limit. A USB drive works too.

#ifndef AppVersion
  #define AppVersion "0.0.0-dev"
#endif
#ifndef StageDir
  #define StageDir "..\..\release\GhostDrive"
#endif

[Setup]
AppId={{6C1D7B9E-3F0A-4C55-9B7E-2D6A8E4F1C30}
AppName=GhostDrive
AppVersion={#AppVersion}
AppPublisher=GhostDrive
DefaultDirName={localappdata}\GhostDrive
DefaultGroupName=GhostDrive
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
OutputBaseFilename=GhostDrive-Setup
SetupIconFile={#StageDir}\core\Everything_else\ghost.ico
UninstallDisplayIcon={app}\app\GhostDrive.exe
Compression=lzma2/ultra64
SolidCompression=yes
WizardStyle=modern

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"

[Files]
Source: "{#StageDir}\*"; DestDir: "{app}"; Excludes: "\core\Everything_else\models\models.yaml"; Flags: ignoreversion recursesubdirs createallsubdirs
; Never overwrite a persona config the user has edited.
Source: "{#StageDir}\core\Everything_else\models\models.yaml"; DestDir: "{app}\core\Everything_else\models"; Flags: onlyifdoesntexist uninsneveruninstall

[Dirs]
Name: "{app}\core\Everything_else\models"
Name: "{app}\core\Everything_else\vault"
Name: "{app}\core\Everything_else\inventory"
Name: "{app}\core\Everything_else\projects"
Name: "{app}\core\Everything_else\health"
Name: "{app}\core\Everything_else\journal"
Name: "{app}\core\Everything_else\agents\fleet"
Name: "{app}\core\Everything_else\agents\tools"

[Icons]
Name: "{group}\GhostDrive"; Filename: "{app}\app\GhostDrive.exe"; WorkingDir: "{app}\app"
Name: "{group}\Uninstall GhostDrive"; Filename: "{uninstallexe}"
Name: "{autodesktop}\GhostDrive"; Filename: "{app}\app\GhostDrive.exe"; WorkingDir: "{app}\app"; Tasks: desktopicon

[Run]
Filename: "{app}\app\GhostDrive.exe"; Description: "{cm:LaunchProgram,GhostDrive}"; Flags: nowait postinstall skipifsilent

; Uninstall removes only the files Setup installed. Vaults and other data the
; app created under core\Everything_else stay on disk.
