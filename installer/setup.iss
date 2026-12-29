; 字幕產生器安裝程式（Inno Setup）。不要直接編譯這個檔案，請執行 build.ps1（它會先準備好要放進去的檔案）。
#ifndef AppVer
  #define AppVer "1.0.0"
#endif

[Setup]
AppId={{5B1C7E2A-8D4F-4C1B-9A3E-2F6D8B0C4E71}
AppName=字幕產生器
AppVersion={#AppVer}
AppPublisher=Fauzh
AppPublisherURL=https://github.com/ItsFauzh/subtitle-tool
DefaultDirName={localappdata}\Programs\SubtitleTool
; 裝在使用者自己的資料夾：不需要系統管理員權限，之後自動更新也能直接覆蓋檔案
PrivilegesRequired=lowest
DisableProgramGroupPage=yes
DisableDirPage=auto
OutputDir=..\dist
OutputBaseFilename=字幕產生器-安裝程式
SetupIconFile=..\icon.ico
UninstallDisplayIcon={app}\字幕產生器.exe
UninstallDisplayName=字幕產生器
Compression=lzma2/max
SolidCompression=yes
WizardStyle=modern
ArchitecturesAllowed=x64compatible
ArchitecturesInstallIn64BitMode=x64compatible
CloseApplications=yes
; uv 下載的 Python 用到資料夾連結（junction），開著這個防護的話，安裝程式開的子程式會讀不到。
; 這個安裝程式不需要系統管理員權限，沒有提權風險，所以關掉
RedirectionGuard=no

[Languages]
Name: "zh"; MessagesFile: "ChineseTraditional.isl"

[Messages]
zh.FinishedLabel=字幕產生器已經安裝好了。%n%n第一次產生字幕時會自動下載辨識模型（約 3 GB）。之後有新版本時，程式會自動提示你更新。

[Tasks]
Name: "desktopicon"; Description: "在桌面建立捷徑"; GroupDescription: "捷徑："

[Files]
Source: "..\build\stage\*"; DestDir: "{app}"; Flags: recursesubdirs createallsubdirs ignoreversion

[Icons]
Name: "{autoprograms}\字幕產生器"; Filename: "{app}\字幕產生器.exe"; AppUserModelID: "SubtitleTool.App"
Name: "{autodesktop}\字幕產生器"; Filename: "{app}\字幕產生器.exe"; AppUserModelID: "SubtitleTool.App"; Tasks: desktopicon

[Run]
; 下載 Python 和辨識需要的元件（約 2 GB）。會開一個視窗顯示進度
Filename: "powershell.exe"; Parameters: "-NoProfile -ExecutionPolicy Bypass -File ""{app}\installer\bootstrap.ps1"" -AppDir ""{app}"""; StatusMsg: "正在下載並安裝元件（約 2 GB，需要幾分鐘）…"; Flags: waituntilterminated
Filename: "{app}\字幕產生器.exe"; Description: "開啟字幕產生器"; Flags: nowait postinstall skipifsilent

[UninstallDelete]
; 安裝後才下載的東西也要一起刪掉（使用者的資料在 %APPDATA%\SubtitleTool，不會刪）
Type: filesandordirs; Name: "{app}\runtime"
Type: filesandordirs; Name: "{app}\python"
Type: filesandordirs; Name: "{app}\ffmpeg"
Type: filesandordirs; Name: "{app}\__pycache__"
Type: files; Name: "{app}\installed.json"
