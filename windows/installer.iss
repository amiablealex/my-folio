; Makes my-folio-setup.exe: iscc /DVersion=0.7.0 windows\installer.iss
; Installs for one person, so it never asks for an administrator.

[Setup]
AppId={{7C0E5B0E-52A5-4B7C-9E0B-3C6B6D1F8A40}
AppName=my-folio
AppVersion={#Version}
AppVerName=my-folio {#Version}
AppPublisher=my-folio
AppPublisherURL=https://github.com/amiablealex/my-folio
VersionInfoVersion={#Version}
DefaultDirName={localappdata}\Programs\my-folio
DisableDirPage=yes
DisableProgramGroupPage=yes
DisableReadyPage=yes
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0.17763
CloseApplications=yes
RestartApplications=no
SetupIconFile=my-folio.ico
UninstallDisplayIcon={app}\my-folio.exe
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir=..\dist
OutputBaseFilename=my-folio-setup

[Tasks]
Name: desktopicon; Description: "Add a shortcut to the desktop"

[InstallDelete]
; Nothing left over from the version before.
Type: filesandordirs; Name: "{app}\_internal"

[Files]
Source: "..\dist\my-folio\*"; DestDir: "{app}"; Flags: recursesubdirs ignoreversion

[Icons]
Name: "{userprograms}\my-folio"; Filename: "{app}\my-folio.exe"
Name: "{userdesktop}\my-folio"; Filename: "{app}\my-folio.exe"; Tasks: desktopicon

[Run]
Filename: "{app}\my-folio.exe"; Description: "Open my-folio"; Flags: nowait postinstall skipifsilent
Filename: "{app}\my-folio.exe"; Flags: nowait; Check: Updating

[Code]
function Updating: Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to ParamCount do
    if CompareText(ParamStr(I), '/UPDATE') = 0 then
      Result := True;
end;

{ my-folio may still be locking the data and closing. }
function InitializeSetup: Boolean;
var
  Tries: Integer;
begin
  Tries := 0;
  while CheckForMutexes('my-folio-running') and (Tries < 60) do begin
    Sleep(500);
    Tries := Tries + 1;
    if not Updating then
      Tries := 60;
  end;
  Result := not CheckForMutexes('my-folio-running');
  if not Result then
    SuppressibleMsgBox('Close my-folio first, then run this again.', mbError, MB_OK, IDOK);
end;

procedure CurUninstallStepChanged(Step: TUninstallStep);
begin
  if Step = usPostUninstall then
    SuppressibleMsgBox('Your data and backups are still on this laptop, in'#13#10 +
      ExpandConstant('{localappdata}\my-folio') + #13#10#13#10 +
      'Delete that folder if you no longer want them.', mbInformation, MB_OK, IDOK);
end;
