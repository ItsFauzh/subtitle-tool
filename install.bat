@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo ===== 你說啥？：安裝 =====
echo.

rem 1. 找 Python 3.12（已經有虛擬環境就不用找；都沒有就用 winget 安裝）
set "PY="
if exist ".venv\Scripts\python.exe" goto :have_python
call :find_python
if not defined PY (
  echo 找不到 Python 3.12，正在用 winget 安裝…
  winget install --id Python.Python.3.12 -e --accept-package-agreements --accept-source-agreements
  call :find_python
)
if not defined PY (
  echo 安裝 Python 失敗，請到 https://www.python.org/downloads/ 手動安裝 Python 3.12 後再執行一次。
  pause & exit /b 1
)
:have_python
rem 2. 找 ffmpeg（沒有就用 winget 安裝）
where ffmpeg >nul 2>&1
if errorlevel 1 (
  echo 找不到 ffmpeg，正在用 winget 安裝…
  winget install --id Gyan.FFmpeg -e --accept-package-agreements --accept-source-agreements
)

rem 3. 建立虛擬環境並安裝套件
if not exist ".venv\Scripts\python.exe" (
  echo 建立虛擬環境…
  %PY% -m venv .venv || (echo 建立虛擬環境失敗 & pause & exit /b 1)
)
echo 安裝套件（第一次大約要幾分鐘）…
".venv\Scripts\python.exe" -m pip install --upgrade pip
".venv\Scripts\python.exe" -m pip install -r requirements.txt || (echo 安裝套件失敗 & pause & exit /b 1)

echo.
echo 安裝完成！雙擊 start.bat 就能開啟「你說啥？」。
echo （第一次產生字幕時會自動下載辨識模型，約 6.3 GB）
pause
exit /b 0

:find_python
rem 依序找：py 啟動器 → 預設安裝位置 → PATH 上的 python（略過 Microsoft Store 的假 python）
py -3.12 --version >nul 2>&1 && (set "PY=py -3.12" & exit /b 0)
if exist "%LOCALAPPDATA%\Programs\Python\Python312\python.exe" (set "PY="%LOCALAPPDATA%\Programs\Python\Python312\python.exe"" & exit /b 0)
if exist "%ProgramFiles%\Python312\python.exe" (set "PY="%ProgramFiles%\Python312\python.exe"" & exit /b 0)
for /f "delims=" %%v in ('python -c "import sys;print(sys.version_info[:2]==(3,12))" 2^>nul') do if "%%v"=="True" set "PY=python"
exit /b 0