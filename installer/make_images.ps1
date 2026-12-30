# 產生安裝畫面左邊的圖 wizard*.png：用 Windows 內建的 Edge 把 wizard.html 拍成圖片
# 改了 wizard.html 才需要重新執行：powershell -ExecutionPolicy Bypass -File installer\make_images.ps1
$edge = "${env:ProgramFiles(x86)}\Microsoft\Edge\Application\msedge.exe"
$temp = Join-Path $env:TEMP "subtitle-make-images"
# 安裝程式會挑大小最接近的那張。這些是螢幕縮放 100%、125%、150%、200%、250% 時實際顯示的寬度
foreach ($p in ("", 208), ("@125", 277), ("@150", 346), ("@200", 443), ("@250", 550)) {
    $png = "$PSScriptRoot\wizard$($p[0]).png"
    $scale = ($p[1] / 208).ToString([Globalization.CultureInfo]::InvariantCulture)
    Start-Process $edge -Wait -ArgumentList "--headless", "--user-data-dir=`"$temp`"", "--hide-scrollbars", "--default-background-color=00000000",
        "--window-size=208,400", "--force-device-scale-factor=$scale", "--screenshot=`"$png`"", "`"$PSScriptRoot\wizard.html`""
}
Remove-Item $temp -Recurse -Force -ErrorAction SilentlyContinue
Write-Host "完成：$PSScriptRoot\wizard*.png"
