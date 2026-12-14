; Trinh cai dat Vini3D (Inno Setup 6). Goi: ISCC /DAppVer=1.0 installer\Vini3D.iss
#ifndef AppVer
  #define AppVer "1.0"
#endif
[Setup]
AppId={{6B1F3E52-8D0A-4C7B-9E21-5A3D7C0F4B18}
AppName=Vini3D
AppVersion={#AppVer}
AppPublisher=Toan Nguyen
DefaultDirName={autopf}\Vini3D
DefaultGroupName=Vini3D
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=Vini3D-Setup-{#AppVer}
SetupIconFile=..\vini3d.ico
UninstallDisplayIcon={app}\Vini3D.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=yes
RestartApplications=no
DisableProgramGroupPage=yes
[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
[Tasks]
Name: "desktopicon"; Description: "Tao bieu tuong ngoai man hinh Desktop"; Flags: unchecked
[Files]
Source: "..\dist\Vini3D\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion
[Icons]
Name: "{autoprograms}\Vini3D"; Filename: "{app}\Vini3D.exe"
Name: "{autodesktop}\Vini3D"; Filename: "{app}\Vini3D.exe"; Tasks: desktopicon
[Run]
Filename: "{app}\Vini3D.exe"; Description: "Mo Vini3D"; Flags: nowait postinstall skipifsilent
Filename: "{app}\Vini3D.exe"; Flags: nowait; Check: WizardSilent
