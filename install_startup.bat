@echo off
setlocal EnableExtensions

cd /d "%~dp0"

set "STARTUP_DIR=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"
set "SHORTCUT_PATH=%STARTUP_DIR%\VoiceDictation.lnk"
set "HOTKEY_SCRIPT=%~dp0hotkey.ahk"

set "AHK_EXE="
if exist "C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe" set "AHK_EXE=C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe"
if not defined AHK_EXE if exist "C:\Program Files\AutoHotkey\v2\AutoHotkey32.exe" set "AHK_EXE=C:\Program Files\AutoHotkey\v2\AutoHotkey32.exe"
if not defined AHK_EXE if exist "%LOCALAPPDATA%\Programs\AutoHotkey\v2\AutoHotkey64.exe" set "AHK_EXE=%LOCALAPPDATA%\Programs\AutoHotkey\v2\AutoHotkey64.exe"

set "WORK_DIR=%~dp0"

powershell -NoProfile -ExecutionPolicy Bypass -Command "$ws = New-Object -ComObject WScript.Shell; $sc = $ws.CreateShortcut($env:SHORTCUT_PATH); if ($env:AHK_EXE) { $sc.TargetPath = $env:AHK_EXE; $sc.Arguments = [char]34 + $env:HOTKEY_SCRIPT + [char]34 } else { $sc.TargetPath = $env:HOTKEY_SCRIPT }; $sc.WorkingDirectory = $env:WORK_DIR; $sc.Description = 'Local Voice Dictation (F9)'; $sc.Save()"

if errorlevel 1 (
    echo ERROR: Failed to create Startup shortcut.
    pause
    exit /b 1
)

if defined AHK_EXE (
    start "" "%AHK_EXE%" "%HOTKEY_SCRIPT%"
) else (
    start "" "%HOTKEY_SCRIPT%"
)

echo.
echo Installed! Voice Dictation will now start automatically when you sign in to Windows.
echo Hotkey listener is running now: connect a microphone and press F9 anytime (no cmd needed).
echo.
pause
