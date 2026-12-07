; Both downloads use the exact same verified PyInstaller application tree.
#ifndef AppVersion
  #error AppVersion must be supplied by scripts/package_release.py
#endif
#ifndef SourceDir
  #error SourceDir must be supplied by scripts/package_release.py
#endif
#ifndef PackageDir
  #error PackageDir must be supplied by scripts/package_release.py
#endif
#ifndef PackageName
  #define PackageName "ArcQuill-v" + AppVersion + "-setup"
#endif
#ifndef RegistrationId
  #define RegistrationId "ArcQuill.Desktop"
#endif
#ifndef ShortcutGroup
  #define ShortcutGroup "ArcQuill"
#endif

[Setup]
AppId={#RegistrationId}
AppName=ArcQuill
AppVersion={#AppVersion}
AppPublisher=ArcQuill
AppPublisherURL=https://github.com/whitede22/ArcQuill
AppSupportURL=https://github.com/whitede22/ArcQuill/issues
AppUpdatesURL=https://github.com/whitede22/ArcQuill/releases/latest
DefaultDirName={localappdata}\Programs\ArcQuill
DefaultGroupName={#ShortcutGroup}
PrivilegesRequired=lowest
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
MinVersion=10.0
DisableDirPage=no
DisableProgramGroupPage=yes
UsePreviousAppDir=yes
WizardStyle=modern
Compression=lzma2
SolidCompression=yes
OutputDir={#PackageDir}
OutputBaseFilename={#PackageName}
SetupIconFile=..\assets\arcquill.ico
UninstallDisplayIcon={app}\ArcQuill.exe
UninstallDisplayName=ArcQuill
CloseApplications=yes
CloseApplicationsFilter=ArcQuill.exe
RestartApplications=no
SetupLogging=yes
LicenseFile=..\LICENSE
InfoBeforeFile=install-info.txt

[Languages]
Name: "english"; MessagesFile: "compiler:Default.isl"
Name: "chinesesimplified"; MessagesFile: "compiler:Languages\ChineseSimplified.isl"

[Tasks]
Name: "desktopicon"; Description: "{cm:DesktopIcon}"; GroupDescription: "{cm:Shortcuts}"; Flags: unchecked

[Files]
Source: "{#SourceDir}\ArcQuill.exe"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\update-manifest.json"; DestDir: "{app}"; Flags: ignoreversion
Source: "{#SourceDir}\_internal\*"; DestDir: "{app}\_internal"; Flags: ignoreversion recursesubdirs createallsubdirs

[Icons]
Name: "{group}\ArcQuill"; Filename: "{app}\ArcQuill.exe"; WorkingDir: "{app}"
Name: "{autodesktop}\ArcQuill"; Filename: "{app}\ArcQuill.exe"; WorkingDir: "{app}"; Tasks: desktopicon

[Run]
Filename: "{app}\ArcQuill.exe"; Description: "{cm:LaunchApp}"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; Runtime belongs to the app, including DLLs added by in-app ZIP updates.
Type: filesandordirs; Name: "{app}\_internal"

[CustomMessages]
english.DesktopIcon=Create a desktop shortcut
english.Shortcuts=Shortcuts:
english.LaunchApp=Launch ArcQuill
english.DataNote=Uninstalling removes the application, but keeps your vocabulary and settings in %USERPROFILE%\.arcquill.
english.InvalidDirectory=Choose an independent ArcQuill folder. Do not install to a drive root, Desktop, Downloads, a user data folder, or an unrelated nonempty folder.
chinesesimplified.DesktopIcon=创建桌面快捷方式
chinesesimplified.Shortcuts=快捷方式：
chinesesimplified.LaunchApp=启动 ArcQuill
chinesesimplified.DataNote=卸载仅移除程序。词库与配置保留在 %USERPROFILE%\.arcquill，可在重新安装后继续使用。
chinesesimplified.InvalidDirectory=请选择独立的 ArcQuill 文件夹。请勿选择磁盘根目录、桌面、下载目录、用户数据目录或其他已有文件的文件夹。

[Code]
function IsSafeDirectory: Boolean;
var
  Dir, Home: String;
  FindRec: TFindRec;
begin
  Result := False;
  Dir := RemoveBackslashUnlessRoot(ExpandFileName(WizardDirValue));
  Home := RemoveBackslashUnlessRoot(GetEnv('USERPROFILE'));
  if (Length(Dir) <= 3) or
     (CompareText(Dir, Home) = 0) or
     (CompareText(Dir, ExpandConstant('{userdesktop}')) = 0) or
     (CompareText(Dir, Home + '\Downloads') = 0) or
     (Pos(Lowercase(Home + '\.arcquill'), Lowercase(Dir) + '\') = 1) then Exit;
  if DirExists(Dir) and not
     (FileExists(Dir + '\ArcQuill.exe') and DirExists(Dir + '\_internal')) then
  begin
    if FindFirst(Dir + '\*', FindRec) then
    begin
      try
        repeat
          if (FindRec.Name <> '.') and (FindRec.Name <> '..') then Exit;
        until not FindNext(FindRec);
      finally
        FindClose(FindRec);
      end;
    end;
  end;
  Result := True;
end;

function PrepareToInstall(var NeedsRestart: Boolean): String;
begin
  Result := '';
  if not IsSafeDirectory then Result := CustomMessage('InvalidDirectory');
end;

procedure InitializeWizard;
begin
  WizardForm.FinishedLabel.Caption := WizardForm.FinishedLabel.Caption + #13#10#13#10 + CustomMessage('DataNote');
end;

function InitializeUninstall: Boolean;
begin
  Result := True;
  if not UninstallSilent then
    Result := MsgBox(CustomMessage('DataNote'), mbInformation, MB_OKCANCEL) = IDOK;
end;
