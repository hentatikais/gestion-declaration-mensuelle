; installer.iss — Inno Setup script for GestionDeclarations
; ─────────────────────────────────────────────────────────────────────────────

#ifndef IsTrial
  #define IsTrial "0"
#endif

#ifndef AppVersion
  #define AppVersion "1.9.0-beta.3"
#endif

#ifndef SourceDir
  #define SourceDir "dist_nuitka\velopack_stage"
#endif

#if IsTrial == "1"
  #define AppSuffix " (Essai)"
#else
  #define AppSuffix ""
#endif

[Setup]
; AppId volontairement identique à l'ancien AppName pour que la mise à jour
; écrase proprement l'ancienne installation sans créer de doublon dans Windows.
AppId=GestionDeclarations
AppName=GestionDeclarations
SetupIconFile=assets\icon.ico
AppVersion={#AppVersion}
AppPublisher=CinqEtoiles
AppSupportURL=https://github.com/hentatikais/gestion-erp-tunisie
WizardStyle=modern
DefaultDirName={autopf}\GestionDeclarations
UsePreviousAppDir=yes
DefaultGroupName=GestionDeclarations
UninstallDisplayIcon={app}\GestionDeclarations.exe
CloseApplications=yes
CloseApplicationsFilter=*.exe,*.dll
RestartApplications=no
Compression=lzma2
SolidCompression=yes
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
OutputDir=Output
OutputBaseFilename=GestionDeclarations_Setup
Password=

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked
Name: "moduleicons"; Description: "Créer les raccourcis par module métier (Commercial, Comptabilité, Paie, Caisse POS, Recouvrement)"; GroupDescription: "{cm:AdditionalIcons}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\GestionDeclarations{#AppSuffix}"; Filename: "{app}\GestionDeclarations.exe"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Hub Modules"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--hub"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Commercial & Stock"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=commercial"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Comptabilité SCE"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=comptabilite"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Paie & RH"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=paie"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Caisse POS"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--pos"; WorkingDir: "{app}"
Name: "{group}\GestionERP — Recouvrement"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=recouvrement"; WorkingDir: "{app}"
Name: "{autodesktop}\GestionDeclarations{#AppSuffix}"; Filename: "{app}\GestionDeclarations.exe"; WorkingDir: "{app}"; Tasks: desktopicon
Name: "{autodesktop}\GestionERP — Commercial & Stock"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=commercial"; WorkingDir: "{app}"; Tasks: moduleicons
Name: "{autodesktop}\GestionERP — Comptabilité SCE"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=comptabilite"; WorkingDir: "{app}"; Tasks: moduleicons
Name: "{autodesktop}\GestionERP — Paie & RH"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--module=paie"; WorkingDir: "{app}"; Tasks: moduleicons
Name: "{autodesktop}\GestionERP — Caisse POS"; Filename: "{app}\GestionDeclarations.exe"; Parameters: "--pos"; WorkingDir: "{app}"; Tasks: moduleicons

[Run]
Filename: "{app}\GestionDeclarations.exe"; Description: "{cm:LaunchProgram,GestionDeclarations}"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  // Ferme proprement une ancienne instance éventuelle avant mise à jour
  // (les données dans %APPDATA%\GestionDeclarations restent intactes)
  Exec('taskkill.exe', '/F /IM GestionDeclarations.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Exec('taskkill.exe', '/F /IM Update.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  // Arrêter uniquement l'instance PostgreSQL embarquée de GestionDeclarations (sans toucher aux autres serveurs PG)
  Exec('powershell.exe', '-NoProfile -ExecutionPolicy Bypass -Command "Get-CimInstance Win32_Process -Filter \"Name=''postgres.exe''\" | Where-Object { $_.CommandLine -like ''*GestionDeclarations*'' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force -ErrorAction SilentlyContinue }"', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(1000);
  Result := '';
end;
