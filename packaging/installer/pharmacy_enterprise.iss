; Pharmacy Enterprise — صيدلية المؤسسة
; Inno Setup 6 script. Build with:
;   "C:\Program Files (x86)\Inno Setup 6\ISCC.exe" packaging\installer\pharmacy_enterprise.iss
; Payload: dist\PharmacyEnterprise\ (PyInstaller onedir bundle, self-contained:
; Python 3.11 + Qt + PySide6 + qfluentwidgets, no Python needed on the machine).

#define AppName "Pharmacy Enterprise"
#define AppNameAr "صيدلية المؤسسة"
#define AppVersion "6.40"
#define AppExe "PharmacyEnterprise.exe"
#define AppSrc "..\..\dist\PharmacyEnterprise"

[Setup]
; A stable AppId keeps upgrades in place instead of stacking installations.
AppId={{7A3C2F1E-8B45-4E9C-9E2B-6D1F4A5C8E31}
AppName={#AppName}
AppVersion={#AppVersion}
AppVerName={#AppName} {#AppVersion}
AppPublisher=Mohamed
AppPublisherURL=https://github.com/mo7amed789/Pharmacy-App
AppSupportURL=https://github.com/mo7amed789/Pharmacy-App
AppUpdatesURL=https://github.com/mo7amed789/Pharmacy-App
; Per-user install: pharmacy.db, backups\ and receipts\ live next to the exe and
; must be writable, which Program Files is not without elevation.
DefaultDirName={localappdata}\{#AppName}
DefaultGroupName={#AppName}
PrivilegesRequired=lowest
PrivilegesRequiredOverridesAllowed=dialog
DisableProgramGroupPage=yes
ArchitecturesInstallIn64BitMode=x64compatible
ArchitecturesAllowed=x64compatible
WizardStyle=modern
Compression=lzma2/max
SolidCompression=yes
SetupIconFile=..\..\assets\app.ico
UninstallDisplayIcon={app}\{#AppExe}
UninstallDisplayName={#AppName} — {#AppNameAr}
OutputDir=..\..\dist\installers
OutputBaseFilename=PharmacyEnterprise-Setup-{#AppVersion}
LicenseFile=..\..\docs\EULA-AR.txt
AllowNoIcons=yes
CloseApplications=yes
RestartApplications=no

[Languages]
Name: "arabic"; MessagesFile: "compiler:Languages\Arabic.isl"
Name: "english"; MessagesFile: "compiler:Default.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:CreateDesktopIcon}"; GroupDescription: "{cm:AdditionalIcons}"; Flags: checkedonce
Name: "autostart"; Description: "تشغيل البرنامج تلقائياً مع بدء Windows / Start with Windows"; GroupDescription: "بدء التشغيل:"; Flags: unchecked

[Files]
Source: "{#AppSrc}\*"; DestDir: "{app}"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\{#AppName} — {#AppNameAr}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\assets\app.ico"
Name: "{group}\{cm:UninstallProgram,{#AppName}}"; Filename: "{uninstallexe}"
Name: "{autodesktop}\{#AppName} — {#AppNameAr}"; Filename: "{app}\{#AppExe}"; WorkingDir: "{app}"; IconFilename: "{app}\_internal\assets\app.ico"; Tasks: desktopicon

[Registry]
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: string; ValueName: "PharmacyEnterprise"; ValueData: """{app}\{#AppExe}"""; Flags: uninsdeletevalue; Tasks: autostart

[Run]
Filename: "{app}\{#AppExe}"; Description: "{cm:LaunchProgram,{#AppName}}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; The shop database, backups and printed receipts are deliberately kept: an
; uninstall must never destroy invoices. Only the program files are removed.
Type: filesandordirs; Name: "{app}\_internal"
