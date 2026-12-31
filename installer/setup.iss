; 「你說啥？」安裝程式（Inno Setup 6.7+）。不要直接編譯這個檔案，請執行 build.ps1（它會先準備好要放進去的檔案）。
#ifndef AppVer
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{5B1C7E2A-8D4F-4C1B-9A3E-2F6D8B0C4E71}
AppName=你說啥？
AppVersion={#AppVer}
AppVerName=你說啥？ {#AppVer}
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
OutputBaseFilename=你說啥-安裝程式
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\你說啥.exe
UninstallDisplayName=你說啥？
Compression=lzma2/max
SolidCompression=yes
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
; uv 下載的 Python 用到資料夾連結（junction），開著這個防護的話，安裝程式開的子程式會讀不到。
; 這個安裝程式不需要系統管理員權限，沒有提權風險，所以關掉
RedirectionGuard=no

; ---- 外觀：和軟體一樣的深灰色（配色檔是 build.ps1 用 style.py 產生的，版面在下面的 [Code]） ----
WizardStyle=modern dark includetitlebar hidebevels
WizardStyleFile=..\build\style.vsf
WizardBackColor=#131416
WizardImageFile=wizard.png,wizard@125.png,wizard@150.png,wizard@200.png,wizard@250.png
WizardImageBackColor=none
WizardSmallImageFile=

[Languages]
Name: "zh"; MessagesFile: "ChineseTraditional.isl"

[Messages]
zh.WelcomeLabel1=歡迎安裝「你說啥？」
zh.WelcomeLabel2=把影片自動轉成繁體中文字幕，還能編輯、%n調整字幕樣式，輸出成 SRT 或字幕影片。%n%n安裝時會從網路下載需要的元件（約 2 GB），%n請保持網路連線。
zh.ClickNext=
zh.WizardSelectDir=選擇安裝位置
zh.SelectDirDesc=「你說啥？」會裝在這個資料夾
zh.DiskSpaceGBLabel=至少需要 [gb] GB 的空間
zh.WizardSelectTasks=建立捷徑
zh.SelectTasksDesc=之後也可以從開始功能表打開
zh.WizardReady=準備安裝
zh.ReadyLabel1=確認一下設定，沒問題就按「安裝」
zh.WizardPreparing=安裝之前
zh.PreparingDesc=有一件事需要先確認
zh.WizardInstalling=正在安裝
zh.InstallingLabel=需要幾分鐘，請保持網路連線，不要關閉這個視窗
zh.FinishedHeadingLabel=安裝完成
zh.FinishedLabel=第一次產生字幕時，會自動下載辨識模型%n（約 6.3 GB），所以要等比較久。%n%n之後有新版本時，程式會自動提示你更新。
zh.FinishedLabelNoIcons=第一次產生字幕時，會自動下載辨識模型%n（約 6.3 GB），所以要等比較久。%n%n之後有新版本時，程式會自動提示你更新。
zh.ClickFinish=
zh.ExitSetupMessage=還沒安裝完成，確定要結束嗎？%n%n之後再執行一次安裝程式，就可以重新安裝。
zh.ConfirmUninstall=確定要移除「%1」嗎？%n%n你的專案、詞庫和下載過的模型都會留著。
zh.UninstalledAll=「%1」已經移除。
zh.WizardUninstalling=正在解除安裝
zh.UninstallStatusLabel=把「%1」從這台電腦移除，請稍候
zh.StatusUninstalling=正在刪除檔案…
zh.ButtonBack=上一步
zh.ButtonNext=下一步
zh.ButtonInstall=安裝
zh.ButtonFinish=完成
zh.ButtonWizardBrowse=瀏覽
zh.ButtonBrowse=瀏覽

[Tasks]
Name: "desktopicon"; Description: "在桌面建立捷徑"

[Files]
Source: "..\build\stage\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[InstallDelete]
; 1.3.1 和更早的版本叫「字幕產生器」：蓋過舊版安裝時，刪掉舊名字的捷徑，才不會有兩個。
; 舊的 {app}\字幕產生器.exe 要留著，釘選在工作列的圖示還在用它（解除安裝時會一起刪掉）
Type: files; Name: "{autoprograms}\字幕產生器.lnk"
Type: files; Name: "{autodesktop}\字幕產生器.lnk"

[Icons]
Name: "{autoprograms}\你說啥"; Filename: "{app}\你說啥.exe"; AppUserModelID: "SubtitleTool.App"
Name: "{autodesktop}\你說啥"; Filename: "{app}\你說啥.exe"; AppUserModelID: "SubtitleTool.App"; Tasks: desktopicon

[Run]
Filename: "{app}\你說啥.exe"; Description: "開啟「你說啥？」"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 安裝後才下載的東西也要一起刪掉（使用者的資料在 %APPDATA%\SubtitleTool、模型在自己選的資料夾，都不會刪）
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\installed.json"

[Code]
const   { 和軟體一樣的顏色（這裡的寫法是 $BBGGRR） }
  cText = $F0EDED;
  cSub = $B1ABA9;
  cDim = $948D8B;
  cBack = $161413;
  cPanel = $1E1B1A;
  cField = $292624;

var
  ModelPage: TInputDirWizardPage;
  ReadyText: array [0..2] of TNewStaticText;
  FailReason: String;  { 安裝元件失敗的原因（bootstrap.ps1 說的） }

{ ---- 版面。Windows 開「高對比」時不會套用深色樣式，這時候只排位置，顏色照系統的 ---- }

procedure Tint(Control: TNewStaticText; Color: TColor);
begin
  if not IsDarkInstallMode then Exit;
  Control.StyleElements := Control.StyleElements - [seFont];
  Control.Font.Color := Color;
end;

{ 圓角的底：先畫成 4 倍大再縮小，邊緣才會平滑 }
procedure Rounded(Page: TWinControl; Top, W, H: Integer; Color: TColor);
var
  Image: TBitmapImage;
begin
  if not IsDarkInstallMode then Exit;
  Image := TBitmapImage.Create(WizardForm);
  Image.Parent := Page;
  Image.SetBounds(0, Top, W, H);
  Image.Stretch := True;
  Image.Bitmap.Width := W * 4;
  Image.Bitmap.Height := H * 4;
  with Image.Bitmap.Canvas do
  begin
    Brush.Color := cBack;
    Pen.Color := cBack;
    Rectangle(0, 0, W * 4, H * 4);
    Brush.Color := Color;
    Pen.Color := Color;
    RoundRect(0, 0, W * 4, H * 4, ScaleX(64), ScaleX(64));
  end;
end;

{ 標題、說明，下面是內容的範圍（安裝和解除安裝共用） }
procedure PageLayout(Form: TSetupForm; Panel: TPanel; Title, Desc: TNewStaticText; Content: TNewNotebook);
var
  W: Integer;
begin
  W := Form.ClientWidth - ScaleX(52);
  Panel.SetBounds(0, 0, Form.ClientWidth, ScaleY(96));
  Title.SetBounds(ScaleX(26), ScaleY(28), W, ScaleY(28));
  Title.Font.Size := 14;
  Desc.SetBounds(ScaleX(26), ScaleY(62), W, ScaleY(20));
  Desc.Font.Size := 10;
  Tint(Desc, cSub);
  Content.SetBounds(ScaleX(26), ScaleY(108), W, Form.ClientHeight - ScaleY(108 + 70));
end;

{ 進度條（最外圈 1 點是空的），下面是目前在做什麼 }
procedure ProgressLayout(Bar: TNewProgressBar; Status: TNewStaticText; W: Integer);
begin
  Bar.SetBounds(-1, ScaleY(4), W + 2, ScaleY(4) + 2);
  Status.SetBounds(0, ScaleY(28), W, ScaleY(20));
  Status.Font.Size := 10;
end;

{ 右下角的按鈕，從右往左排 }
procedure PlaceButton(Button: TNewButton; Form: TSetupForm; var Right: Integer; Width: Integer);
begin
  if not Button.Visible then Exit;
  Button.SetBounds(Right - ScaleX(Width), Form.ClientHeight - ScaleY(18 + 36), ScaleX(Width), ScaleY(36));
  Button.Font.Size := 10;
  Right := Button.Left - ScaleX(8);
end;

{ 選資料夾的那一列：輸入框和「瀏覽」 }
procedure FolderRow(Page: TWinControl; Edit: TEdit; Browse: TNewButton);
var
  W: Integer;
begin
  W := WizardForm.InnerNotebook.Width - ScaleX(96);
  Rounded(Page, 0, W, ScaleY(36), cField);
  Edit.Font.Size := 10;
  if IsDarkInstallMode then
  begin
    Edit.AutoSize := False;
    Edit.BorderStyle := bsNone;
    Edit.StyleElements := [];
    Edit.Color := cField;
    Edit.Font.Color := cText;
    Edit.SetBounds(ScaleX(12), ScaleY(9), W - ScaleX(24), ScaleY(18));
  end
  else
    Edit.SetBounds(0, ScaleY(5), W, ScaleY(26));
  Browse.SetBounds(W + ScaleX(8), 0, ScaleX(88), ScaleY(36));
  Browse.Font.Size := 10;
end;

{ 「準備安裝」的一組文字：小標題，下面是內容 }
function ReadyLabel(const Text: String; Top, Height: Integer): TNewStaticText;
begin
  Result := TNewStaticText.Create(WizardForm);
  Result.Parent := WizardForm.ReadyPage;
  Result.AutoSize := False;
  Result.Caption := Text;
  if IsDarkInstallMode then Result.Color := cPanel;
  Result.SetBounds(ScaleX(20), Top, WizardForm.InnerNotebook.Width - ScaleX(40), Height);
end;

procedure ReadyRow(Index: Integer; const Title: String);
begin
  Tint(ReadyLabel(Title, ScaleY(20 + 56 * Index), ScaleY(18)), cDim);
  ReadyText[Index] := ReadyLabel('', ScaleY(39 + 56 * Index), ScaleY(20));
  ReadyText[Index].Font.Size := 10;
end;

procedure InitializeWizard;
var
  F: TWizardForm;
  Side, W: Integer;
begin
  { 選擇辨識模型的位置。預設是 Hugging Face 的位置：以前下載過的模型可以直接用 }
  ModelPage := CreateInputDirPage(wpSelectDir, '選擇模型存放位置', '第一次產生字幕時，會把辨識模型（約 6.3 GB）下載到這個資料夾',
    '建議選空間比較大的磁碟。如果之前已經下載過模型，選同一個資料夾就不用重新下載。', False, '');
  ModelPage.Add('');
  ModelPage.Values[0] := GetPreviousData('ModelDir', ExpandConstant('{%USERPROFILE}\.cache\huggingface\hub'));

  F := WizardForm;
  F.OuterNotebook.SetBounds(0, 0, F.ClientWidth, F.ClientHeight);
  F.NextButton.BringToFront;
  F.BackButton.BringToFront;
  F.CancelButton.BringToFront;
  { Tab 鍵的順序和畫面一樣：取消、上一步、下一步 }
  F.CancelButton.TabOrder := 1;
  F.BackButton.TabOrder := 2;
  F.NextButton.TabOrder := 3;

  { 歡迎和安裝完成：左邊的圖和右下角的按鈕底部對齊，文字在右邊 }
  F.WizardBitmapImage.SetBounds(ScaleX(18), F.ClientHeight - ScaleY(18 + 400), ScaleX(208), ScaleY(400));
  F.WizardBitmapImage2.SetBounds(ScaleX(18), F.ClientHeight - ScaleY(18 + 400), ScaleX(208), ScaleY(400));
  Side := ScaleX(18 + 208 + 32);
  W := F.ClientWidth - Side - ScaleX(26);
  F.WelcomeLabel1.SetBounds(Side, ScaleY(92), W, ScaleY(32));
  F.WelcomeLabel2.SetBounds(Side, ScaleY(134), W, ScaleY(180));
  F.WelcomeLabel2.Font.Size := 10;
  Tint(F.WelcomeLabel2, cSub);
  F.FinishedHeadingLabel.SetBounds(Side, ScaleY(92), W, ScaleY(32));
  F.FinishedLabel.SetBounds(Side, ScaleY(134), W, ScaleY(120));
  F.FinishedLabel.Font.Size := 10;
  Tint(F.FinishedLabel, cSub);
  F.RunList.Font.Size := 10;

  PageLayout(F, F.MainPanel, F.PageNameLabel, F.PageDescriptionLabel, F.InnerNotebook);
  W := F.InnerNotebook.Width;

  { 選擇安裝位置 }
  F.SelectDirBitmapImage.Visible := False;
  F.SelectDirLabel.Visible := False;
  F.SelectDirBrowseLabel.Visible := False;
  FolderRow(F.SelectDirPage, F.DirEdit, F.DirBrowseButton);
  F.DiskSpaceLabel.SetBounds(0, ScaleY(48), W, ScaleY(20));
  Tint(F.DiskSpaceLabel, cDim);

  { 選擇模型存放位置 }
  FolderRow(ModelPage.Surface, ModelPage.Edits[0], ModelPage.Buttons[0]);
  ModelPage.SubCaptionLabel.SetBounds(0, ScaleY(48), W, ScaleY(40));
  Tint(ModelPage.SubCaptionLabel, cDim);

  { 建立捷徑 }
  F.SelectTasksLabel.Visible := False;
  F.TasksList.SetBounds(-ScaleX(4), 0, W, ScaleY(60));
  F.TasksList.Font.Size := 10;

  { 準備安裝 }
  F.ReadyLabel.Visible := False;
  Rounded(F.ReadyPage, 0, W, ScaleY(192), cPanel);
  ReadyRow(0, '安裝位置');
  ReadyRow(1, '模型位置');
  ReadyRow(2, '捷徑');

  { 正在安裝 }
  ProgressLayout(F.ProgressGauge, F.StatusLabel, W);
  F.FilenameLabel.SetBounds(0, ScaleY(52), W, ScaleY(20));
  Tint(F.FilenameLabel, cDim);
end;

procedure CurPageChanged(CurPageID: Integer);
var
  F: TWizardForm;
  Right: Integer;
begin
  F := WizardForm;
  if CurPageID = wpReady then
  begin
    ReadyText[0].Caption := MinimizePathName(WizardDirValue, ReadyText[0].Font, ReadyText[0].Width);
    ReadyText[1].Caption := MinimizePathName(ModelPage.Values[0], ReadyText[1].Font, ReadyText[1].Width);
    if WizardIsTaskSelected('desktopicon') then
      ReadyText[2].Caption := '桌面和開始功能表'
    else
      ReadyText[2].Caption := '開始功能表';
  end;
  if CurPageID = wpFinished then
  begin
    { 「開啟」的勾選框接在說明文字的下面 }
    F.FinishedLabel.Caption := Trim(F.FinishedLabel.Caption);
    F.AdjustLabelHeight(F.FinishedLabel);
    F.RunList.SetBounds(F.FinishedLabel.Left - ScaleX(4), F.FinishedLabel.Top + F.FinishedLabel.Height + ScaleY(20), F.FinishedLabel.Width, ScaleY(40));
  end;
  Right := F.ClientWidth - ScaleX(26);
  PlaceButton(F.NextButton, F, Right, 104);
  PlaceButton(F.BackButton, F, Right, 88);
  PlaceButton(F.CancelButton, F, Right, 72);
  if F.NextButton.Visible and F.NextButton.Enabled then F.ActiveControl := F.NextButton;
end;

procedure InitializeUninstallProgressForm;
var
  F: TUninstallProgressForm;
  Right: Integer;
begin
  F := UninstallProgressForm;
  F.OuterNotebook.SetBounds(0, 0, F.ClientWidth, F.ClientHeight);
  F.CancelButton.BringToFront;
  F.WizardSmallBitmapImage.Visible := False;
  PageLayout(F, F.MainPanel, F.PageNameLabel, F.PageDescriptionLabel, F.InnerNotebook);
  ProgressLayout(F.ProgressBar, F.StatusLabel, F.InnerNotebook.Width);
  Right := F.ClientWidth - ScaleX(26);
  PlaceButton(F.CancelButton, F, Right, 72);
end;

procedure RegisterPreviousData(PreviousDataKey: Integer);
begin
  SetPreviousData(PreviousDataKey, 'ModelDir', ModelPage.Values[0]);
end;

{ 模型資料夾能不能用。先在這裡檢查，才不會按了安裝之後才失敗 }
function ModelDirProblem(const Dir: String): String;
var
  Drive, Test: String;
  Existed: Boolean;
begin
  Result := '';
  Drive := AddBackslash(ExtractFileDrive(Dir));
  if not DirExists(Drive) then
  begin
    Result := '找不到磁碟「' + Drive + '」，請選擇其他位置。';
    Exit;
  end;
  Existed := DirExists(Dir);
  Test := AddBackslash(Dir) + '.subtitle-tool-test';
  if ForceDirectories(Test) then
  begin
    RemoveDir(Test);
    if not Existed then RemoveDir(Dir);
  end
  else
    Result := '這個資料夾不能寫入，請選擇其他資料夾（例如 D:\字幕模型）。';
end;

function NextButtonClick(CurPageID: Integer): Boolean;
var
  Dir: String;
begin
  Result := True;
  if CurPageID = ModelPage.ID then
  begin
    Dir := ModelDirProblem(ModelPage.Values[0]);
    if Dir <> '' then
    begin
      MsgBox(Dir, mbError, MB_OK);
      Result := False;
    end;
    Exit;
  end;
  if CurPageID = wpSelectDir then
  begin
    Dir := Lowercase(AddBackslash(WizardDirValue));
    if (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf64}'))), Dir) = 1) or
       (Pos(Lowercase(AddBackslash(ExpandConstant('{commonpf32}'))), Dir) = 1) or
       (Pos(Lowercase(AddBackslash(ExpandConstant('{win}'))), Dir) = 1) then
    begin
      MsgBox('這個資料夾需要系統管理員權限，程式之後也沒辦法自動更新。' + #13#10 + '請選擇其他資料夾（例如 D:\你說啥）。', mbError, MB_OK);
      Result := False;
    end;
  end;
end;

{ 「準備安裝」的內容自己排（見上面的 ReadyRow），不用內建的文字框 }
function UpdateReadyMemo(Space, NewLine, MemoUserInfoInfo, MemoDirInfo, MemoTypeInfo,
  MemoComponentsInfo, MemoGroupInfo, MemoTasksInfo: String): String;
begin
  Result := '';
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
  if StartsWith(T, '安裝元件失敗：') then FailReason := Copy(T, 8, 500);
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
  FailReason := '';
  if not ExecAndLogOutput('powershell.exe', Params, '', SW_HIDE, ewWaitUntilTerminated, Code, @OnBootstrapLog) or (Code <> 0) then
  begin
    if FailReason = '' then
      FailReason := '安裝元件的步驟沒有執行完，可能是被防毒軟體擋住了。請重新執行安裝程式。';
    MsgBox('安裝沒有完成。' + #13#10 + #13#10 + FailReason + #13#10 + #13#10 +
      '安裝紀錄：' + ExpandConstant('{%TEMP}\subtitle-tool-install.log'), mbError, MB_OK);
  end;
  WizardForm.ProgressGauge.Style := npbstNormal;
end;
