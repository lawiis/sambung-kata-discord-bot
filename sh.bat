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
echo [0] Keluar
echo.
set /p choice=Pilih [1/2/3/0]: 

if "%choice%"=="1" goto terminal
if "%choice%"=="2" goto tray
if "%choice%"=="3" goto stopbot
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
