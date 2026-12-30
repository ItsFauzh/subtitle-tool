# 建立安裝檔：dist\字幕產生器-安裝程式.exe
# 需要：git、Inno Setup 6（winget install JRSoftware.InnoSetup）、.venv（執行 install.bat 會建立）
# 用法：powershell -ExecutionPolicy Bypass -File installer\build.ps1 [-Version 1.0.0]
param([string]$Version = "1.0.0")

$ErrorActionPreference = "Stop"
$root = Split-Path $PSScriptRoot -Parent
$git = (Get-Command git -ErrorAction SilentlyContinue).Source
if (-not $git) { $git = "C:\Program Files\Git\cmd\git.exe" }
$iscc = @("$env:LOCALAPPDATA\Programs\Inno Setup 6\ISCC.exe", "${env:ProgramFiles(x86)}\Inno Setup 6\ISCC.exe",
          "$env:ProgramFiles\Inno Setup 6\ISCC.exe") | Where-Object { Test-Path $_ } | Select-Object -First 1
if (-not $iscc) { throw "找不到 Inno Setup 6，請先執行：winget install JRSoftware.InnoSetup" }
$csc = "$env:WINDIR\Microsoft.NET\Framework64\v4.0.30319\csc.exe"

Set-Location $root
if (& $git status --porcelain) { Write-Warning "有還沒提交的修改，安裝檔只會包含已經提交的版本" }
$sha = (& $git rev-parse HEAD).Trim()
$repo = "ItsFauzh/subtitle-tool"

# 1. 從 git 取出這個版本的檔案（不會包含使用者資料或暫存檔）
$build = Join-Path $root "build"
$stage = Join-Path $build "stage"
Remove-Item $stage -Recurse -Force -ErrorAction SilentlyContinue
New-Item -ItemType Directory -Force $stage | Out-Null
& $git archive --format=zip -o "$build\src.zip" HEAD
Expand-Archive "$build\src.zip" $stage -Force
Remove-Item "$build\src.zip"
$files = & $git ls-files

# 2. 安裝資訊（自動更新用）
@{ repo = $repo; branch = "main"; sha = $sha; files = @($files) } | ConvertTo-Json |
    ForEach-Object { [IO.File]::WriteAllText("$stage\installed.json", $_, (New-Object Text.UTF8Encoding $false)) }

# 3. uv（安裝時用來下載 Python 和元件）
$cache = Join-Path $build "cache"
New-Item -ItemType Directory -Force $cache | Out-Null
if (-not (Test-Path "$cache\uv.exe")) {
    $ProgressPreference = "SilentlyContinue"
    Invoke-WebRequest "https://github.com/astral-sh/uv/releases/latest/download/uv-x86_64-pc-windows-msvc.zip" -OutFile "$cache\uv.zip"
    Expand-Archive "$cache\uv.zip" "$cache\uv" -Force
    Copy-Item (Get-ChildItem "$cache\uv" -Recurse -Filter uv.exe | Select-Object -First 1).FullName "$cache\uv.exe"
    Remove-Item "$cache\uv.zip", "$cache\uv" -Recurse -Force
}
New-Item -ItemType Directory -Force "$stage\tools" | Out-Null
Copy-Item "$cache\uv.exe" "$stage\tools\uv.exe"

# 4. 字幕產生器.exe（啟動程式，有圖示）
& $csc /nologo /target:winexe /optimize+ /codepage:65001 "/win32icon:$root\icon.ico" "/out:$stage\字幕產生器.exe" `
    /reference:System.Windows.Forms.dll "$root\installer\launcher.cs"
if ($LASTEXITCODE) { throw "編譯啟動程式失敗" }

# 5. 安裝畫面的配色
& "$root\.venv\Scripts\python.exe" "$root\installer\style.py" (Split-Path $iscc) "$build\style.vsf"
if ($LASTEXITCODE) { throw "產生安裝畫面的配色失敗" }

# 6. 打包成安裝檔
& $iscc /Qp "/DAppVer=$Version" "$root\installer\setup.iss"
if ($LASTEXITCODE) { throw "建立安裝檔失敗" }
$out = Join-Path $root "dist\字幕產生器-安裝程式.exe"
Write-Host ""
Write-Host "完成：$out（$([math]::Round((Get-Item $out).Length / 1MB, 1)) MB，版本 $Version / $($sha.Substring(0,7))）" -ForegroundColor Green
