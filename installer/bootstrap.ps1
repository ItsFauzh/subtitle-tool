# 安裝程式最後一步：下載 Python 3.12 和字幕產生器需要的元件（約 2 GB），放在安裝資料夾裡。
# 安裝程式會把這裡的輸出顯示在安裝畫面上（以「[」開頭的是步驟標題）。
# 用法：powershell -ExecutionPolicy Bypass -File bootstrap.ps1 -AppDir "安裝資料夾" [-ModelDir "模型資料夾"] [-NoPause]
param(
    [Parameter(Mandatory = $true)][string]$AppDir,
    [string]$ModelDir = "",
    [switch]$NoPause
)

# 不用 "Stop"：uv 會把進度寫到 stderr，PowerShell 5.1 會誤以為是錯誤。改成檢查每一步的結束代碼
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Start-Transcript -Path (Join-Path $env:TEMP "subtitle-tool-install.log") -Force | Out-Null
$Host.UI.RawUI.WindowTitle = "字幕產生器：安裝元件"
$uv = Join-Path $AppDir "tools\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $AppDir "python"   # Python 也放在安裝資料夾裡，不影響電腦上其他程式
$env:UV_LINK_MODE = "copy"
$env:NO_COLOR = "1"
$runtime = Join-Path $AppDir "runtime"

function Step($n, $text) { Write-Host "[$n/4] $text" }

try {
    # 記下模型要放哪裡（程式會從 installed.json 讀）
    if ($ModelDir) {
        if ($ModelDir -match '^[A-Za-z]:$') { $ModelDir += "\" }   # 「D:」→「D:\」
        New-Item -ItemType Directory -Force $ModelDir -ErrorAction Stop | Out-Null
        $infoPath = Join-Path $AppDir "installed.json"
        $info = Get-Content $infoPath -Raw -Encoding UTF8 | ConvertFrom-Json
        $info | Add-Member -NotePropertyName model_dir -NotePropertyValue $ModelDir -Force
        [IO.File]::WriteAllText($infoPath, ($info | ConvertTo-Json -Depth 5), (New-Object Text.UTF8Encoding $false))
        Write-Host "模型位置：$ModelDir"
    }

    Step 1 "下載 Python 3.12"
    # 已經下載過（重新安裝時）就不再下載；--no-bin/--no-registry：不改電腦的 PATH 和登錄檔
    & $uv python find 3.12 --managed-python *> $null
    if ($LASTEXITCODE) {
        & $uv python install 3.12 --no-bin --no-registry
        if ($LASTEXITCODE) { throw "下載 Python 失敗" }
    } else { Write-Host "已經有 Python 3.12" }

    Step 2 "建立執行環境"
    & $uv venv $runtime --python 3.12 --managed-python --allow-existing
    if ($LASTEXITCODE) { throw "建立執行環境失敗" }

    Step 3 "下載辨識引擎和介面元件（約 2 GB，需要幾分鐘）"
    & $uv pip install -r (Join-Path $AppDir "requirements.txt") --python (Join-Path $runtime "Scripts\python.exe")
    if ($LASTEXITCODE) { throw "下載元件失敗" }

    Step 4 "檢查 ffmpeg"
    $local = Join-Path $AppDir "ffmpeg\bin\ffmpeg.exe"
    if ((Get-Command ffmpeg -ErrorAction SilentlyContinue) -or (Test-Path $local)) {
        Write-Host "已經有 ffmpeg"
    } else {
        $zip = Join-Path $env:TEMP "subtitle-tool-ffmpeg.zip"
        Write-Host "下載 ffmpeg…"
        $ProgressPreference = "SilentlyContinue"
        Invoke-WebRequest "https://github.com/BtbN/FFmpeg-Builds/releases/download/latest/ffmpeg-master-latest-win64-gpl.zip" -OutFile $zip -ErrorAction Stop
        $tmp = Join-Path $env:TEMP "subtitle-tool-ffmpeg"
        Remove-Item $tmp -Recurse -Force -ErrorAction SilentlyContinue
        Expand-Archive $zip $tmp -ErrorAction Stop
        $bin = Get-ChildItem $tmp -Recurse -Filter ffmpeg.exe | Select-Object -First 1
        if (-not $bin) { throw "ffmpeg 壓縮檔裡找不到 ffmpeg.exe" }
        New-Item -ItemType Directory -Force (Join-Path $AppDir "ffmpeg") | Out-Null
        Copy-Item $bin.Directory.FullName (Join-Path $AppDir "ffmpeg") -Recurse -Force -ErrorAction Stop
        Remove-Item $zip, $tmp -Recurse -Force -ErrorAction SilentlyContinue
    }

    Write-Host "安裝完成"
    Stop-Transcript | Out-Null
    exit 0
}
catch {
    Write-Host "安裝元件失敗：$_"
    Write-Host "安裝紀錄：$env:TEMP\subtitle-tool-install.log"
    Stop-Transcript | Out-Null
    if (-not $NoPause) { Read-Host "按 Enter 關閉" }
    exit 1
}
