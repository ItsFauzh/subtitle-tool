# 產生安裝畫面用的圖（跟程式一樣的深色＋淺藍配色）：wizard*.png（左側大圖）、wizard-small*.png（右上角小圖）
# 改了圖示或配色才需要重新執行：powershell -ExecutionPolicy Bypass -File installer\make_images.ps1
Add-Type -AssemblyName System.Drawing
$root = Split-Path $PSScriptRoot -Parent
$out = $PSScriptRoot

function Get-Font($size, $bold) {
    $style = if ($bold) { [Drawing.FontStyle]::Bold } else { [Drawing.FontStyle]::Regular }
    foreach ($name in "GenSenRounded2 TW B", "Microsoft JhengHei UI") {
        $f = New-Object Drawing.Font($name, $size, $style, [Drawing.GraphicsUnit]::Pixel)
        if ($f.Name -eq $name) { return $f }
    }
    return New-Object Drawing.Font("Segoe UI", $size, $style, [Drawing.GraphicsUnit]::Pixel)
}

function Get-IconBitmap($px) {
    $ico = New-Object Drawing.Icon("$root\icon.ico", 256, 256)
    $src = $ico.ToBitmap()
    $bmp = New-Object Drawing.Bitmap($px, $px)
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.InterpolationMode = "HighQualityBicubic"; $g.PixelOffsetMode = "HighQuality"
    $g.DrawImage($src, 0, 0, $px, $px)
    $g.Dispose(); $src.Dispose(); $ico.Dispose()
    return $bmp
}

# 左側大圖：深色漸層、淡淡的藍色光暈、圖示和名稱
function New-Wizard($scale) {
    $w = [int](164 * $scale); $h = [int](314 * $scale)
    $bmp = New-Object Drawing.Bitmap($w, $h)
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.SmoothingMode = "AntiAlias"; $g.TextRenderingHint = "AntiAliasGridFit"
    $bg = New-Object Drawing.Drawing2D.LinearGradientBrush(([Drawing.Point]::new(0, 0)), ([Drawing.Point]::new(0, $h)),
        [Drawing.ColorTranslator]::FromHtml("#14202b"), [Drawing.ColorTranslator]::FromHtml("#0d1217"))
    $g.FillRectangle($bg, 0, 0, $w, $h)
    # 光暈
    $cx = $w / 2; $cy = $h * 0.36; $r = $w * 0.62
    $path = New-Object Drawing.Drawing2D.GraphicsPath
    $path.AddEllipse($cx - $r, $cy - $r, 2 * $r, 2 * $r)
    $glow = New-Object Drawing.Drawing2D.PathGradientBrush($path)
    $glow.CenterColor = [Drawing.Color]::FromArgb(70, 92, 200, 255)
    $glow.SurroundColors = @([Drawing.Color]::FromArgb(0, 92, 200, 255))
    $g.FillPath($glow, $path)
    # 圖示
    $ip = [int](76 * $scale)
    $icon = Get-IconBitmap $ip
    $g.DrawImage($icon, [int]($cx - $ip / 2), [int]($cy - $ip / 2), $ip, $ip)
    # 名稱
    $fmt = New-Object Drawing.StringFormat; $fmt.Alignment = "Center"
    $g.DrawString("字幕產生器", (Get-Font (19 * $scale) $true), [Drawing.Brushes]::White,
        ([Drawing.RectangleF]::new(0, ($cy + $ip / 2 + 16 * $scale), $w, 40 * $scale)), $fmt)
    $sub = New-Object Drawing.SolidBrush([Drawing.ColorTranslator]::FromHtml("#7fa6bd"))
    $g.DrawString("語音辨識 · 繁體中文字幕", (Get-Font (10.5 * $scale) $false), $sub,
        ([Drawing.RectangleF]::new(0, ($cy + $ip / 2 + 44 * $scale), $w, 30 * $scale)), $fmt)
    # 底部的淺藍細線
    $accent = New-Object Drawing.SolidBrush([Drawing.ColorTranslator]::FromHtml("#5cc8ff"))
    $g.FillRectangle($accent, [int]($cx - 14 * $scale), [int]($h - 30 * $scale), [int](28 * $scale), [int](3 * $scale))
    $g.Dispose(); $icon.Dispose()
    return $bmp
}

# 右上角小圖：只有圖示（透明背景）
function New-Small($scale) {
    $s = [int](55 * $scale)
    $bmp = New-Object Drawing.Bitmap($s, $s)
    $g = [Drawing.Graphics]::FromImage($bmp)
    $g.InterpolationMode = "HighQualityBicubic"
    $icon = Get-IconBitmap ([int]($s * 0.86))
    $o = [int](($s - $icon.Width) / 2)
    $g.DrawImage($icon, $o, $o, $icon.Width, $icon.Height)
    $g.Dispose(); $icon.Dispose()
    return $bmp
}

foreach ($sc in 1, 2) {
    $suffix = if ($sc -eq 1) { "" } else { "@2x" }
    (New-Wizard $sc).Save("$out\wizard$suffix.png", [Drawing.Imaging.ImageFormat]::Png)
    (New-Small $sc).Save("$out\wizard-small$suffix.png", [Drawing.Imaging.ImageFormat]::Png)
}
Write-Host "完成：$out\wizard*.png"
