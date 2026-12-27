#ifndef MyAppVersion
  #define MyAppVersion "1.0.0"
#endif

[Setup]
AppId={{8F9B7F2A-3D7C-4B3C-9E6A-5D2B1F4C8A11}
AppName=ついとる
AppVersion={#MyAppVersion}
AppPublisher=ha-3-et
AppPublisherURL=https://github.com/ha-3-et/twtoru
DefaultDirName={localappdata}\Programs\twtoru
DefaultGroupName=ついとる
PrivilegesRequired=lowest
ArchitecturesInstallIn64BitMode=x64compatible
OutputDir=..\dist
OutputBaseFilename=twtoru-setup
SetupIconFile=..\public\assets\logo\favicon\favicon.ico
UninstallDisplayIcon={app}\twtoru.exe
Compression=lzma2
SolidCompression=yes
WizardStyle=modern
DisableProgramGroupPage=yes

[Languages]
Name: "japanese"; MessagesFile: "compiler:Languages\Japanese.isl"

[Tasks]
Name: "desktopicon"; Description: "デスクトップにショートカットを作成する"; GroupDescription: "追加タスク:"; Flags: unchecked

[Files]
Source: "..\dist\twtoru.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "installed.flag"; DestDir: "{app}"; Flags: ignoreversion

[Icons]
Name: "{group}\ついとる"; Filename: "{app}\twtoru.exe"
Name: "{autodesktop}\ついとる"; Filename: "{app}\twtoru.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\twtoru.exe"; Description: "ついとるを起動する"; Flags: nowait postinstall skipifsilent

[Code]
function PrepareToInstall(var NeedsRestart: Boolean): String;
var
  ResultCode: Integer;
begin
  Exec(ExpandConstant('{sys}\taskkill.exe'), '/F /T /IM twtoru.exe', '', SW_HIDE, ewWaitUntilTerminated, ResultCode);
  Sleep(500);
  Result := '';
end;
