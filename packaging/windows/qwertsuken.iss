; Установщик Qwertsuken для Windows (Inno Setup 6). Ставится без прав администратора.
#ifndef AppVersion
  #define AppVersion "0.0.0"
#endif

[Setup]
AppId={{5B1D2B47-8C2E-4F3A-9E57-1A0C5E7D3F21}
AppName=Qwertsuken
AppVersion={#AppVersion}
AppPublisher=Qwertsuken
AppPublisherURL=https://github.com/tochilka2-cmd/qwertsuken
DefaultDirName={localappdata}\Programs\Qwertsuken
DefaultGroupName=Qwertsuken
DisableProgramGroupPage=yes
PrivilegesRequired=lowest
OutputDir=..\..\dist
OutputBaseFilename=Qwertsuken-{#AppVersion}-setup
SetupIconFile=qwertsuken.ico
UninstallDisplayIcon={app}\Qwertsuken.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
CloseApplications=force

[Languages]
Name: "ru"; MessagesFile: "compiler:Languages\Russian.isl"
Name: "uk"; MessagesFile: "compiler:Languages\Ukrainian.isl"
Name: "en"; MessagesFile: "compiler:Default.isl"

[Files]
Source: "..\..\dist\Qwertsuken\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{group}\Qwertsuken"; Filename: "{app}\Qwertsuken.exe"
Name: "{group}\Настройки Qwertsuken"; Filename: "{app}\Qwertsuken.exe"; Parameters: "--settings"

[Registry]
; автозапуск включает сама программа; при удалении — убираем
Root: HKCU; Subkey: "Software\Microsoft\Windows\CurrentVersion\Run"; ValueType: none; ValueName: "Qwertsuken"; Flags: uninsdeletevalue dontcreatekey

[Run]
Filename: "{app}\Qwertsuken.exe"; Description: "Запустить Qwertsuken"; Flags: nowait postinstall

[UninstallRun]
Filename: "{sys}\taskkill.exe"; Parameters: "/F /IM Qwertsuken.exe"; Flags: runhidden; RunOnceId: "KillQwertsuken"
