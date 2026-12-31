# 發佈新版本：VERSION 裡的版本在 GitHub 還沒有 Release 的話，就建安裝檔並發佈。
# 要發佈新版本：改 VERSION，並在 CHANGELOG.md 最上面加一段「## 版本號」，提交並上傳後執行這個腳本。
# 用法：powershell -ExecutionPolicy Bypass -File installer\release.ps1
# 結束代碼：0 = 已發佈（或本來就有了），1 = 失敗。最後一行輸出是結果說明
$ErrorActionPreference = "Continue"
[Console]::OutputEncoding = [Text.Encoding]::UTF8
$env:PATH = "C:\Program Files\Git\cmd;C:\Program Files\GitHub CLI;" + $env:PATH
$root = Split-Path $PSScriptRoot -Parent
Set-Location $root
$repo = "ItsFauzh/subtitle-tool"

function Stop-Release($msg) { Write-Output $msg; exit 1 }

$ver = [IO.File]::ReadAllText("$root\VERSION").Trim()
if ($ver -notmatch '^\d+\.\d+\.\d+$') { Stop-Release "VERSION 的格式不對：$ver" }
$tag = "v$ver"

$tags = gh release list -R $repo --limit 200 --json tagName 2>$null
if ($LASTEXITCODE) { Stop-Release "連不上 GitHub" }
if (($tags | ConvertFrom-Json).tagName -contains $tag) { Write-Output "$tag 已經發佈過了"; exit 0 }

# 只發佈已經上傳的版本，安裝檔才會和 GitHub 上的程式一致
$sha = (git rev-parse HEAD).Trim()
git fetch -q origin main 2>$null
if ($LASTEXITCODE -or (git status --porcelain) -or $sha -ne (git rev-parse origin/main).Trim()) { Stop-Release "還有修改沒有上傳到 GitHub" }

# 更新內容：CHANGELOG.md 裡這個版本的那一段
$log = [IO.File]::ReadAllText("$root\CHANGELOG.md", [Text.Encoding]::UTF8) -replace "`r", ""
$m = [regex]::Match($log, "(?ms)^## $([regex]::Escape($ver))[^\n]*\n(.*?)(?=^## |\z)")
if (-not $m.Success -or -not $m.Groups[1].Value.Trim()) { Stop-Release "CHANGELOG.md 裡沒有 $ver 的更新內容" }

# 建安裝檔（先刪掉舊的，免得建立失敗時傳到舊版）
$exe = "$root\dist\你說啥-安裝程式.exe"
Remove-Item $exe -Force -ErrorAction SilentlyContinue
powershell -NoProfile -ExecutionPolicy Bypass -File "$PSScriptRoot\build.ps1" -Version $ver *> "$env:TEMP\subtitle-release-build.log"
if ($LASTEXITCODE -or -not (Test-Path $exe)) { Stop-Release "建立安裝檔失敗，紀錄在 $env:TEMP\subtitle-release-build.log" }

# GitHub 會把中文檔名改壞，所以檔案用英文名，頁面上顯示中文
$asset = "$root\dist\SubtitleTool-Setup-$ver.exe"
Copy-Item $exe $asset -Force
$notes = Join-Path $env:TEMP "subtitle-release-notes.md"
$text = $m.Groups[1].Value.Trim() + "`n`n---`n已經安裝的話（以前叫「字幕產生器」），打開時會提示更新，不用重新安裝。`n第一次安裝：下載下面的 ``SubtitleTool-Setup-$ver.exe`` 並執行，安裝時會自動下載需要的元件（約 2 GB）。`n"
[IO.File]::WriteAllText($notes, $text, (New-Object Text.UTF8Encoding $false))
gh release create $tag "$asset#你說啥-安裝程式 $ver" -R $repo --title "你說啥？ $ver" --notes-file $notes --target $sha --latest 2>$null | Out-Null
$failed = $LASTEXITCODE
Remove-Item $notes, $asset -Force -ErrorAction SilentlyContinue
if ($failed) { Stop-Release "發佈到 GitHub 失敗" }
Write-Output "已發佈 $tag"
exit 0
