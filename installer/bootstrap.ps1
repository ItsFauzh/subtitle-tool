# 安裝程式最後一步：下載 Python 3.12 和字幕產生器需要的元件（約 2 GB），放在安裝資料夾裡。
# 用法：powershell -ExecutionPolicy Bypass -File bootstrap.ps1 -AppDir "安裝資料夾"
param([Parameter(Mandatory = $true)][string]$AppDir)

# 不用 "Stop"：uv 會把進度寫到 stderr，PowerShell 5.1 會誤以為是錯誤。改成檢查每一步的結束代碼
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
Start-Transcript -Path (Join-Path $env:TEMP "subtitle-tool-install.log") -Force | Out-Null
$Host.UI.RawUI.WindowTitle = "字幕產生器：安裝元件"
$uv = Join-Path $AppDir "tools\uv.exe"
$env:UV_PYTHON_INSTALL_DIR = Join-Path $AppDir "python"   # Python 也放在安裝資料夾裡，不影響電腦上其他程式
$env:UV_LINK_MODE = "copy"
$runtime = Join-Path $AppDir "runtime"

function Step($n, $text) { Write-Host ""; Write-Host "[$n/4] $text" -ForegroundColor Cyan }

try {
    Write-Host "正在安裝字幕產生器需要的元件，第一次大約要 5～15 分鐘（看網路速度），請不要關閉這個視窗。"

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

    Step 3 "下載辨識引擎和介面元件（約 2 GB）"
    & $uv pip install -r (Join-Path $AppDir "requirements.txt") --python (Join-Path $runtime "Scripts\python.exe")
    if ($LASTEXITCODE) { throw "下載元件失敗" }

    Step 4 "檢查 ffmpeg（讀取影片聲音、輸出字幕影片用）"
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

    Write-Host ""
    Write-Host "安裝完成！" -ForegroundColor Green
    Stop-Transcript | Out-Null
    Start-Sleep 2
    exit 0
}
catch {
    Write-Host ""
    Write-Host "安裝元件失敗：$_" -ForegroundColor Red
    Write-Host "請確認網路連線正常後，重新執行安裝程式。"
    Write-Host "安裝紀錄：$env:TEMP\subtitle-tool-install.log"
    Stop-Transcript | Out-Null
    Read-Host "按 Enter 關閉"
    exit 1
}
