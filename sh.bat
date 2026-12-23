@echo off
setlocal
cd /d "%~dp0"

:menu
cls
echo ========================================
echo   Sambung Kata Discord Bot Launcher
echo ========================================
echo [1] Run di terminal langsung
echo [2] Run in tray (background)
echo [3] Stop bot (jika berjalan di tray/background)
echo [4] Buka dashboard di browser
echo [0] Keluar
echo.
set /p choice=Pilih [1/2/3/4/0]: 

if "%choice%"=="1" goto terminal
if "%choice%"=="2" goto tray
if "%choice%"=="3" goto stopbot
if "%choice%"=="4" goto dashboard
if "%choice%"=="0" exit /b 0
goto menu

:terminal
echo Menjalankan bot.py di terminal...
python "%~dp0bot.py"
pause
exit /b 0

:tray
where pythonw >nul 2>&1
if %errorlevel%==0 (
    start "" pythonw "%~dp0tray.py"
) else (
    start "" /b python "%~dp0tray.py"
)
echo Bot berjalan di system tray.
timeout /t 2 >nul
exit /b 0

:stopbot
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'sambung-kata-discord-bot.*(bot\.py|tray\.py)' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"
if exist "%~dp0bot.pid" del /f /q "%~dp0bot.pid"
echo Bot dihentikan.
timeout /t 2 >nul
goto menu

:dashboard
set "DURL="
if exist "%~dp0data\.dashboard_url" set /p DURL=<"%~dp0data\.dashboard_url"
if not defined DURL set "DURL=http://127.0.0.1:8787"
start "" "%DURL%"
echo Membuka %DURL%
echo Token dashboard dicetak saat bot start, atau ada di data\.dashboard_token
echo Dashboard hanya hidup selama bot berjalan.
timeout /t 4 >nul
goto menu
