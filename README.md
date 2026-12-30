# Push-to-toggle local voice dictation

This tool transcribes speech to text locally on Windows using Python (`FastAPI`, `sounddevice`, `faster-whisper`) and AutoHotkey v2. It supports English and Bangla with automatic language detection.

Press `F9` in any app to start speaking in English or Bangla, then press `F9` again to stop. The server transcribes your speech locally, pastes the text into the active window, and restores your previous clipboard contents. The server starts on demand and exits after 120 seconds of inactivity to free GPU VRAM and RAM.

---

## Project files

- [server.py](server.py) is the local HTTP server on `127.0.0.1:8765` with `/toggle`, `/health`, and `/shutdown` endpoints. It loads the Whisper model on demand, captures 16kHz mono microphone audio, returns UTF-8 JSON with the detected language, and exits after `IDLE_TIMEOUT_SECONDS` (default `120` seconds) in the idle state.
- [transcriber.py](transcriber.py) is the isolated transcription module. It uses `faster-whisper` with `large-v3-turbo` for English and language detection, and `OmiKhan/bangla-asr-whisper-medium-ct2` for Bangla on CUDA 12 `int8_float16` with an automatic CPU `int8` fallback. You can replace the backend with a cloud API (such as OpenAI, Gemini, or Deepgram) in this file.
- [hotkey.ahk](hotkey.ahk) is the AutoHotkey v2 script that binds `F9`. It checks for a connected microphone, starts the background server on demand with a `"Starting voice engine..."` tooltip, shows `"Listening..."`, `"Transcribing..."`, and detected language tooltips, decodes UTF-8 Bangla responses, pastes text while preserving your clipboard, and adds "Stop Voice Server Now (Free GPU)" to the system tray menu.
- [requirements.txt](requirements.txt) lists the Python package dependencies.
- [start.bat](start.bat) is the Windows launcher that creates `.venv` if needed, starts the server, waits until the model loads, and launches `hotkey.ahk`.
- [install_startup.bat](install_startup.bat) and [uninstall_startup.bat](uninstall_startup.bat) add or remove `hotkey.ahk` from Windows Startup so `F9` works after you sign in without opening `cmd`.

---

## Prerequisites

1. Windows 10 or Windows 11.
2. Python 3.10+. Download it from [python.org](https://www.python.org/downloads/) and check "Add Python to PATH" during installation.
3. AutoHotkey v2.0. Download v2.0 from [autohotkey.com](https://www.autohotkey.com/).
4. A working microphone set as your Windows default recording device.

---

## Quick start

### Option A, automatic on Windows login

1. Run `start.bat` once if you have not already done so. This creates `.venv` and downloads the Whisper model.
2. Double-click `install_startup.bat` once to add `hotkey.ahk` to your Windows Startup folder and launch it.
   - Whenever a microphone is connected, pressing `F9` starts the hidden background server if it is not running and begins dictation. No `cmd` window opens.
   - If no microphone is connected, pressing `F9` shows a `"No microphone detected"` tooltip.
   - To remove `hotkey.ahk` from Windows Startup later, double-click `uninstall_startup.bat`.

### Option B, manual launch

1. Double-click `start.bat`, or run `start.bat` from Command Prompt or PowerShell.
   - On the first run, `start.bat` creates `.venv`, installs Python packages, and downloads the Faster-Whisper `large-v3-turbo` model (about 1.6 GB). This takes a few minutes depending on your connection.
   - For NVIDIA GPU acceleration (CUDA 12 with `int8_float16`), install the CUDA runtime wheels inside `.venv`:
     ```bat
     .venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
     ```
     If these wheels are not installed or no CUDA GPU is available, `transcriber.py` falls back to CPU (`int8`).
   - When the server is ready, `"Ready! Model=large-v3-turbo ..."` appears in the server window and the green H AutoHotkey icon appears in the Windows system tray.
2. Click into any text field (such as Notepad, a browser, VS Code, or Slack).
3. Press `F9`.
   - If the server exited after being idle, a `"Starting voice engine..."` tooltip appears while it starts (about 2 to 3 seconds on GPU).
   - A short high beep plays and a `"Listening..."` tooltip appears.
   - Speak in English or Bangla. The model detects which language you spoke.
4. Press `F9` again.
   - A short lower beep plays and a `"Transcribing..."` tooltip appears.
   - The server pastes the transcribed English or Bangla Unicode text at your cursor, shows an `"English"` or `"Bangla"` tooltip to confirm the detected language, and restores your previous clipboard contents.

To stop the tool:
- To stop only the voice server and free GPU VRAM and RAM while keeping `F9` ready, right-click the green H AutoHotkey icon in the system tray and select Stop Voice Server Now (Free GPU), or run `curl -X POST -H "X-Dictation: 1" http://127.0.0.1:8765/shutdown`.
- To exit the hotkey listener, right-click the green H AutoHotkey icon in the system tray and select Exit.
- If you launched via `start.bat`, close the Voice Dictation Server console window or press `Ctrl+C` inside it.

---

## On-demand GPU and auto-exit behavior

To avoid holding GPU VRAM and system RAM when you are not dictating, the server manages its lifecycle as follows:
1. **Idle auto-exit (`IDLE_TIMEOUT_SECONDS = 120`).** After `server.py` stays in the `"idle"` state for 120 seconds with no requests, it shuts down Uvicorn and exits `pythonw.exe`, releasing all GPU VRAM and RAM.
2. **Paused while active.** While recording or transcribing, the idle timer pauses. It resets after transcription finishes and the server returns to `"idle"`.
3. **Automatic restart on `F9`.** Pressing `F9` after an auto-exit starts `server.py` in the background with a `"Starting voice engine..."` tooltip and begins recording.
4. **Manual stop.** Right-click the green H tray icon and select Stop Voice Server Now (Free GPU) to send `POST /shutdown`.

### How to change the auto-exit timeout
Open [server.py](server.py) and edit `IDLE_TIMEOUT_SECONDS` near the top of the file:
```python
IDLE_TIMEOUT_SECONDS = 120  # Seconds in idle state before exiting (set to 0 to disable)
```
Set it to a shorter duration (for example `60`), a longer duration (for example `300`), or `0` to keep the server running.

---

## Customization

### Change the hotkey
Open [hotkey.ahk](hotkey.ahk) in a text editor and change the top line:
```ahk
TOGGLE_HOTKEY := "F9"
```
Examples:
- `"F8"` for the F8 key.
- `"^!v"` for `Ctrl + Alt + V`.
- `"#h"` for `Win + H` (check that it does not conflict with the built-in Windows dictation shortcut).

Save the file and double-click `hotkey.ahk` to replace the running instance.

### Change Whisper model size, device, or languages
By default, `transcriber.py` uses `large-v3-turbo` for English and language detection, `OmiKhan/bangla-asr-whisper-medium-ct2` for Bangla spelling and punctuation, `device="auto"` (`int8_float16` on CUDA 12 GPU or `int8` on CPU), and automatic detection between English (`en`) and Bangla (`bn`). You can override these defaults with environment variables before starting `server.py`:
- Set `WHISPER_MODEL` to `small`, `medium`, `large-v3-turbo` (default), or `large-v3`.
- Set `WHISPER_BANGLA_MODEL` to a Bangla CTranslate2 model (default `OmiKhan/bangla-asr-whisper-medium-ct2`), or set it to `none` to use `WHISPER_MODEL` for Bangla.
- Set `WHISPER_DEVICE` to `auto` (default), `cuda`, or `cpu`.
- Set `WHISPER_COMPUTE_TYPE` to `auto` (default `int8_float16` on CUDA, `int8` on CPU), `float16`, or `int8`.
- Set `WHISPER_LANGUAGES` to a comma-separated list of languages for auto-detection, defaulting to `en,bn` (use `auto` to allow all Whisper languages).
- Set `WHISPER_LANGUAGE` to a single language code (for example `en` or `bn`) to skip auto-detection and force that language.

Example in Command Prompt before running `start.bat`:
```bat
set WHISPER_MODEL=large-v3
set WHISPER_LANGUAGES=en,bn
start.bat
```

### Swap Faster-Whisper for a cloud API
All speech-to-text logic is in [transcriber.py](transcriber.py). To use a cloud API instead:
1. Create a new class in `transcriber.py` with a `transcribe(self, audio_path: str) -> str` method.
2. Return an instance of your new class from `create_transcriber()`.

`server.py` and `hotkey.ahk` do not require changes.

---

## Troubleshooting

### "Dictation server unreachable. Is start.bat running?"
- Check the Voice Dictation Server terminal window. If it displays `"Loading Faster-Whisper model..."`, wait a few more seconds, especially on the first launch while the model downloads.
- If the server window closed, open Command Prompt in the project folder and run:
  ```bat
  .venv\Scripts\python.exe server.py
  ```
  to read the error message.

### Pressing `F9` does nothing
- Check the system tray (bottom-right near the clock, click `^` if hidden) for the green H AutoHotkey icon.
- If a laptop Fn-lock intercepts `F9`, try `Fn + F9` or change `TOGGLE_HOTKEY` in `hotkey.ahk`.
- If you are typing inside an Administrator window (such as an elevated Command Prompt or Task Manager), Windows blocks non-admin scripts from sending `Ctrl+V` to admin windows. Run `hotkey.ahk` as Administrator or dictate into non-elevated apps.

### Wrong microphone or "Failed to open microphone"
- Open Windows Settings, go to System, then Sound, then Input, and confirm your preferred microphone is selected as the Default input device and not muted.
- Open Windows Settings, go to Privacy & security, then Microphone, and confirm "Let desktop apps access your microphone" is enabled.

### AutoHotkey asks to install v1 or complains about `#Requires AutoHotkey v2.0`
- You have AutoHotkey v1 installed instead of v2, or both versions installed. Install AutoHotkey v2.0 from [autohotkey.com](https://www.autohotkey.com/). `start.bat` looks for `C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe`.

### First word gets cut off or nothing is pasted
- Wait for the confirmation beep and `"Listening..."` tooltip before speaking.
- Heavy apps (such as Electron apps or remote desktops) may need longer to read the clipboard before it is restored. Increase `PASTE_DELAY_MS := 450` to `600` or `750` in [hotkey.ahk](hotkey.ahk).
