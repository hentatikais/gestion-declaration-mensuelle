; installer.iss — Inno Setup script for GestionDeclarations
; ─────────────────────────────────────────────────────────────────────────────

#ifndef IsTrial
  #define IsTrial "0"
#endif

#if IsTrial == "1"
  #define AppSuffix " (Essai)"
#else
  #define AppSuffix ""
#endif

[Setup]
AppName=GestionDeclarations
SetupIconFile=assets\icon.ico
AppVersion=0.9
AppPublisher=CinqEtoiles
AppSupportURL=https://github.com/hentatikais/gestion-declaration-mensuelle
WizardStyle=modern
DefaultDirName={autopf}\GestionDeclarations
DefaultGroupName=GestionDeclarations
UninstallDisplayIcon={app}\GestionDeclarations.exe
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=admin
OutputDir=Output
OutputBaseFilename=GestionDeclarations_Setup
Password=

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "dist_nuitka\GestionDeclarations.dist\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\GestionDeclarations{#AppSuffix}"; Filename: "{app}\GestionDeclarations.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\GestionDeclarations{#AppSuffix}"; Filename: "{app}\GestionDeclarations.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\GestionDeclarations.exe"; Description: "{cm:LaunchProgram,GestionDeclarations}"; Flags: nowait postinstall skipifsilent
