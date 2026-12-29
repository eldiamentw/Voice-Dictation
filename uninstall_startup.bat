@echo off
setlocal EnableExtensions

set "SHORTCUT_PATH=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup\VoiceDictation.lnk"

if exist "%SHORTCUT_PATH%" (
    del /f /q "%SHORTCUT_PATH%"
    echo Removed Voice Dictation from Windows Startup.
) else (
    echo Voice Dictation was not in Windows Startup.
)

echo.
pause
