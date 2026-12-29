; 字幕產生器安裝程式（Inno Setup 6.7+）。不要直接編譯這個檔案，請執行 build.ps1（它會先準備好要放進去的檔案）。
#ifndef AppVer
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{5B1C7E2A-8D4F-4C1B-9A3E-2F6D8B0C4E71}
AppName=字幕產生器
AppVersion={#AppVer}
AppVerName=字幕產生器 {#AppVer}
AppPublisher=Fauzh
AppPublisherURL=https://github.com/ItsFauzh/subtitle-tool
DefaultDirName={localappdata}\Programs\SubtitleTool
; 裝在使用者自己的資料夾：不需要系統管理員權限，之後自動更新也能直接覆蓋檔案
PrivilegesRequired=lowest
UsedUserAreasWarning=no
; 安裝時才下載的 Python 和元件大約 2.5 GB（模型另外放在自己選的資料夾）
ExtraDiskSpaceRequired=2684354560
DisableProgramGroupPage=yes
DisableDirPage=no
DisableWelcomePage=no
DisableReadyPage=no
OutputDir=..\dist
OutputBaseFilename=字幕產生器-安裝程式
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\字幕產生器.exe
UninstallDisplayName=字幕產生器
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
; uv 下載的 Python 用到資料夾連結（junction），開著這個防護的話，安裝程式開的子程式會讀不到。
; 這個安裝程式不需要系統管理員權限，沒有提權風險，所以關掉
RedirectionGuard=no

; ---- 外觀：深色主題，配色跟字幕產生器一樣 ----
WizardStyle=modern dark includetitlebar hidebevels
WizardBackColor=#11161c
WizardImageFile=wizard.png,wizard@2x.png
WizardSmallImageFile=wizard-small.png,wizard-small@2x.png
WizardImageAlphaFormat=defined

[Languages]
Name: "zh"; MessagesFile: "ChineseTraditional.isl"

[Messages]
zh.WelcomeLabel1=歡迎安裝字幕產生器
zh.WelcomeLabel2=把影片自動轉成繁體中文字幕，還能編輯、調整字幕樣式，輸出成 SRT 或字幕影片。%n%n安裝時會從網路下載需要的元件（約 2 GB），請保持網路連線。
zh.SelectDirLabel3=字幕產生器的程式會裝在這個資料夾。
zh.FinishedHeadingLabel=安裝完成
zh.FinishedLabel=字幕產生器已經安裝好了。%n%n第一次產生字幕時會自動下載辨識模型（約 3 GB）。之後有新版本時，程式會自動提示你更新。

[Tasks]
Name: "desktopicon"; Description: "在桌面建立捷徑"; GroupDescription: "捷徑："

[Files]
Source: "..\build\stage\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\字幕產生器"; Filename: "{app}\字幕產生器.exe"; AppUserModelID: "SubtitleTool.App"
Name: "{autodesktop}\字幕產生器"; Filename: "{app}\字幕產生器.exe"; AppUserModelID: "SubtitleTool.App"; Tasks: desktopicon

[Run]
Filename: "{app}\字幕產生器.exe"; Description: "開啟字幕產生器"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 安裝後才下載的東西也要一起刪掉（使用者的資料在 %APPDATA%\SubtitleTool、模型在自己選的資料夾，都不會刪）
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\installed.json"

[Code]
var
  ModelPage: TInputDirWizardPage;

procedure InitializeWizard;
begin
  { 選擇辨識模型的位置。預設是 Hugging Face 的位置：以前下載過的模型可以直接用 }
  ModelPage := CreateInputDirPage(wpSelectDir,
    '選擇模型存放位置', '辨識模型（約 3 GB）要放在哪裡？',
    '第一次產生字幕時，會把辨識模型下載到這個資料夾。建議選空間比較大的磁碟。' + #13#10 + #13#10 +
    '如果之前已經下載過模型，選同一個資料夾就不用重新下載。',
    False, '');
  ModelPage.Add('');
  ModelPage.Values[0] := GetPreviousData('ModelDir', ExpandConstant('{%USERPROFILE}\.cache\huggingface\hub'));
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'ModelDir', ModelPage.Values[0]);
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID = wpSelectDir then
  begin
    Dir := Lowercase(AddBackslash(WizardDirValue));
    if (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf64}'))), Dir) = 1) or
       (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf32}'))), Dir) = 1) or
       (Pos(Lowercase(AddBackslash(ExpandConstant('{win}'))), Dir) = 1) then
    begin
      MsgBox('這個資料夾需要系統管理員權限，程式之後也沒辦法自動更新。' + #13#10 + '請選擇其他資料夾（例如 D:\字幕產生器）。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := MemoDirInfo + NewLine + NewLine +
    '模型位置：' + NewLine + Space + ModelPage.Values[0] + NewLine + NewLine + MemoTasksInfo;
end;

{ 安裝元件時，把 bootstrap.ps1 的輸出顯示在安裝畫面上（不另外開黑色視窗） }
function StartsWith(const S, Prefix: String): Boolean;
begin
  Result := Copy(S, 1, Length(Prefix)) = Prefix;
end;

function HasChinese(const S: String): Boolean;
var
  I: Integer;
begin
  Result := False;
  for I := 1 to Length(S) do
    if Ord(S[I]) > 127 then begin Result := True; Exit; end;
end;

{ 步驟標題（「[1/4] …」）放上面那行；uv 常見的英文訊息翻成中文放下面那行，其他英文訊息不顯示 }
procedure OnBootstrapLog(const S: String; const Error, FirstLine: Boolean);
var
  T, D: String;
begin
  T := Trim(S);
  if T = '' then Exit;
  if StartsWith(T, '[') then
  begin
    WizardForm.StatusLabel.Caption := T;
    WizardForm.FilenameLabel.Caption := '';
    Exit;
  end;
  if StartsWith(T, 'Downloading ') then D := '正在下載：' + Copy(T, 13, 200)
  else if StartsWith(T, 'Downloaded ') then D := '下載完成：' + Copy(T, 12, 200)
  else if StartsWith(T, 'Resolved ') then D := '已確認需要的元件，開始下載…'
  else if StartsWith(T, 'Prepared ') then D := '下載完成，正在安裝…'
  else if StartsWith(T, 'Installed ') then D := '元件安裝完成'
  else if StartsWith(T, 'Audited ') then D := '元件都已經是最新的'
  else if HasChinese(T) then D := T
  else Exit;
  WizardForm.FilenameLabel.Caption := D;
end;

procedure CurStepChanged(CurStep: TSetupStep);
var
  Params: String;
  Code: Integer;
begin
  if CurStep <> ssPostInstall then Exit;
  WizardForm.StatusLabel.Caption := '正在下載並安裝元件（約 2 GB，需要幾分鐘）…';
  WizardForm.FilenameLabel.Caption := '';
  WizardForm.ProgressGauge.Style := npbstMarquee;
  Params := '-NoProfile -ExecutionPolicy Bypass -File "' + ExpandConstant('{app}\installer\bootstrap.ps1') +
    '" -AppDir "' + RemoveBackslash(ExpandConstant('{app}')) + '" -ModelDir "' + RemoveBackslash(ModelPage.Values[0]) + '" -NoPause';
  if not ExecAndLogOutput('powershell.exe', Params, '', SW_HIDE, ewWaitUntilTerminated, Code, @OnBootstrapLog) or (Code <> 0) then
    MsgBox('下載元件失敗，請確認網路連線正常後，重新執行安裝程式。' + #13#10 + #13#10 +
      '安裝紀錄：' + ExpandConstant('{%TEMP}\subtitle-tool-install.log'), mbError, MB_OK);
  WizardForm.ProgressGauge.Style := npbstNormal;
end;
