@echo off
setlocal EnableExtensions

cd /d "%~dp0"

echo ============================================
echo  Local Voice Dictation Launcher
echo ============================================

if not exist ".venv\.installed" (
    if not exist ".venv\Scripts\python.exe" (
        echo [1/4] Creating Python virtual environment...
        where python >nul 2>&1
        if errorlevel 1 (
            echo ERROR: Python was not found in PATH. Please install Python 3.10+ and check "Add Python to PATH".
            pause
            exit /b 1
        )
        python -m venv .venv
        if errorlevel 1 (
            echo ERROR: Failed to create virtual environment.
            pause
            exit /b 1
        )
    ) else (
        echo [1/4] Virtual environment found; completing dependency setup...
    )

    echo [2/4] Installing dependencies ^(first run may take a couple minutes^)...
    ".venv\Scripts\python.exe" -m pip install -q -r requirements.txt
    if errorlevel 1 (
        echo ERROR: Failed to install Python dependencies.
        pause
        exit /b 1
    )
    type nul > ".venv\.installed"
) else (
    echo [1/4] Virtual environment found.
)

curl.exe -sf http://127.0.0.1:8765/health >nul 2>&1
if not errorlevel 1 (
    echo [2/4] Local dictation server is already running.
    goto server_ready
)

echo [2/4] Starting local dictation server on 127.0.0.1:8765...
start "Voice Dictation Server" ".venv\Scripts\python.exe" "%~dp0server.py"

echo [3/4] Waiting for server and Whisper model to finish loading...
echo       ^(First launch downloads the ~1.6 GB "large-v3-turbo" model automatically.^)
set /a ATTEMPTS=0
:wait_loop
curl.exe -sf http://127.0.0.1:8765/health >nul 2>&1
if not errorlevel 1 goto server_ready
set /a ATTEMPTS+=1
if %ATTEMPTS% GEQ 300 (
    echo WARNING: Server is still loading after 5 minutes ^(first-run model download may still be in progress^).
    echo          Launching hotkey.ahk anyway; check the "Voice Dictation Server" window if F9 does not respond.
    goto server_ready
)
timeout /t 1 /nobreak >nul
goto wait_loop

:server_ready
echo [4/4] Launching AutoHotkey v2 script ^(hotkey.ahk^)...

set "AHK_EXE="
if exist "C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe" set "AHK_EXE=C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe"
if not defined AHK_EXE if exist "C:\Program Files\AutoHotkey\v2\AutoHotkey32.exe" set "AHK_EXE=C:\Program Files\AutoHotkey\v2\AutoHotkey32.exe"
if not defined AHK_EXE if exist "%LOCALAPPDATA%\Programs\AutoHotkey\v2\AutoHotkey64.exe" set "AHK_EXE=%LOCALAPPDATA%\Programs\AutoHotkey\v2\AutoHotkey64.exe"

if defined AHK_EXE (
    start "" "%AHK_EXE%" "%~dp0hotkey.ahk"
) else (
    start "" "%~dp0hotkey.ahk"
)

echo.
echo Ready! Press F9 anywhere to start/stop dictation.
echo Look for the green "H" AutoHotkey icon in your system tray to exit the hotkey script.
timeout /t 3 >nul
