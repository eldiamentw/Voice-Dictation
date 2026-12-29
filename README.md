# Push-to-Toggle Local Voice Dictation

A lightweight, private Windows voice-to-text dictation tool powered by **Python (`FastAPI`, `sounddevice`, `faster-whisper`)** and **AutoHotkey v2**, supporting **English and Bangla** with automatic language detection.

Press `F9` in any app to start speaking (in English or Bangla), press `F9` again to stop, and your speech is transcribed locally and pasted into the active window—without losing whatever was already on your clipboard. The server runs **on demand** and automatically shuts down after **2 minutes (`120` seconds)** of inactivity so your GPU VRAM and RAM stay completely free when you are not dictating.

---

## Project Files

- [server.py](server.py) — Local HTTP server on `127.0.0.1:8765` with `/toggle`, `/health`, and `/shutdown` endpoints. Preloads the Whisper model on demand, captures 16kHz mono microphone audio, returns UTF-8 JSON with detected language, and auto-exits after `IDLE_TIMEOUT_SECONDS` (default: `120`s) in the idle state.
- [transcriber.py](transcriber.py) — Isolated transcription module using `faster-whisper` (`large-v3-turbo` for English + language detection, and `OmiKhan/bangla-asr-whisper-medium-ct2` as a dedicated Bangla ASR model on CUDA 12 `int8_float16` with automatic CPU `int8` fallback). Designed so you can swap in a cloud API (OpenAI, Gemini, Deepgram, etc.) in one place.
- [hotkey.ahk](hotkey.ahk) — AutoHotkey v2 script binding `F9`, checking for a connected microphone, auto-starting the background server silently on demand (`"Starting voice engine..."`), displaying `"Listening..."` / `"Transcribing..."` / detected language ToolTips, decoding UTF-8 Bangla responses cleanly, pasting while preserving your existing clipboard, and providing **"Stop Voice Server Now (Free GPU)"** in the system tray menu.
- [requirements.txt](requirements.txt) — Core Python package dependencies.
- [start.bat](start.bat) — One-click Windows launcher that sets up `.venv` (if needed), starts the server, waits until the model is ready, and launches `hotkey.ahk`.
- [install_startup.bat](install_startup.bat) / [uninstall_startup.bat](uninstall_startup.bat) — Adds or removes `hotkey.ahk` from Windows Startup so `F9` works automatically after signing in without opening `cmd`.

---

## Prerequisites

1. **Windows 10 or Windows 11**
2. **Python 3.10+** — Download from [python.org](https://www.python.org/downloads/). During installation, check **"Add Python to PATH"**.
3. **AutoHotkey v2.0** — Download from [autohotkey.com](https://www.autohotkey.com/) (choose **v2.0**).
4. **A working microphone** set as your Windows default recording device.

---

## Quick Start

### Option A: Automatic on Windows Login (Recommended — No `cmd` Needed)
1. Run **`start.bat`** once if you haven't already (to create `.venv` and download the Whisper model).
2. Double-click **`install_startup.bat`** once.
   - This adds `hotkey.ahk` to your Windows Startup folder and launches it immediately.
   - From now on, whenever a microphone is connected, pressing **`F9`** anywhere will automatically start the hidden background server (if it isn't already running) and begin dictating—no `cmd` window required.
   - If no microphone is connected, pressing `F9` will show a `"No microphone detected"` tooltip instead of failing.
   - To remove it from Windows Startup later, double-click **`uninstall_startup.bat`**.

### Option B: Manual Launch
1. Double-click **`start.bat`** (or run `start.bat` from Command Prompt / PowerShell).
   - On the **first run**, `start.bat` creates a `.venv` folder, installs Python packages, and downloads the Faster-Whisper `large-v3-turbo` model (~1.6 GB). This can take a few minutes depending on your connection.
   - For NVIDIA GPU acceleration (CUDA 12 with `int8_float16`), install the CUDA runtime wheels inside `.venv`:
     ```bat
     .venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
     ```
     If these are not installed or no CUDA GPU is available, `transcriber.py` automatically falls back to CPU (`int8`).
   - Once ready, you will see `"Ready! Model=large-v3-turbo ..."` in the server window and the green **H** AutoHotkey icon in your Windows system tray.
2. Click into any text field (Notepad, browser, VS Code, Slack, etc.).
3. Press **`F9`**:
   - If the server is asleep (after an idle auto-exit), you will briefly see **`Starting voice engine...`** while it wakes up (~2–3 seconds on GPU).
   - You will hear a short high beep and see a **`Listening...`** tooltip.
   - Speak normally in **English** or **Bangla**—the model automatically detects which language you spoke.
4. Press **`F9`** again:
   - You will hear a short lower beep and see **`Transcribing...`**.
   - After a moment, the transcribed text (English or Bangla Unicode) is pasted at your cursor, a brief **`English`** or **`Bangla`** tooltip confirms the detected language, and your previous clipboard contents are restored.

To stop using it:
- To stop only the voice server immediately and free GPU VRAM/RAM (while keeping `F9` ready to wake it up later), right-click the green **H** AutoHotkey icon in the system tray → **Stop Voice Server Now (Free GPU)** (or `POST http://127.0.0.1:8765/shutdown`).
- To exit the hotkey listener completely, right-click the green **H** AutoHotkey icon in the system tray → **Exit**.
- If you launched via `start.bat`, close the **Voice Dictation Server** console window (or press `Ctrl+C` inside it).

---

## On-Demand GPU & Auto-Exit Behavior

To avoid holding GPU VRAM and system RAM while you are not dictating:
1. **Idle auto-exit (`IDLE_TIMEOUT_SECONDS = 120`)**: Once `server.py` has been in the `"idle"` state for **2 minutes (120 seconds)** with no requests, it cleanly shuts down Uvicorn and exits (`pythonw.exe` terminates), releasing 100% of GPU VRAM and RAM.
2. **Paused while active**: While recording or transcribing, the idle timer is paused and resets only after transcription finishes and the server returns to `"idle"`.
3. **Instant wake-up on `F9`**: Pressing `F9` after an auto-exit automatically restarts `server.py` silently in the background (`"Starting voice engine..."` tooltip) and begins recording right away.
4. **Manual stop**: Right-click the green **H** tray icon → **Stop Voice Server Now (Free GPU)** to invoke `POST /shutdown` immediately.

### How to Change the Auto-Exit Timeout
Open [server.py](server.py) and edit `IDLE_TIMEOUT_SECONDS` near the top of the file:
```python
IDLE_TIMEOUT_SECONDS = 120  # Seconds in idle state before exiting (set to 0 to disable)
```
Set it to a shorter duration (e.g. `60`), a longer duration (e.g. `300`), or `0` to keep the server running indefinitely.

---

## Customization

### Change the Hotkey
Open [hotkey.ahk](hotkey.ahk) in any text editor and change the top line:
```ahk
TOGGLE_HOTKEY := "F9"
```
Examples:
- `"F8"` — F8 key
- `"^!v"` — `Ctrl + Alt + V`
- `"#h"` — `Win + H` (make sure it doesn't conflict with Windows' built-in dictation shortcut)

Save the file and double-click `hotkey.ahk` (it will automatically replace the running instance).

### Change Whisper Model Size, Device, or Languages
By default, `transcriber.py` uses `large-v3-turbo` for English and language detection plus `OmiKhan/bangla-asr-whisper-medium-ct2` for accurate Bangla spelling and punctuation, with `device="auto"` (`int8_float16` on CUDA 12 GPU, or `int8` fallback on CPU) and automatic detection between **English (`en`)** and **Bangla (`bn`)**. You can override this with environment variables before starting `server.py`:
- `WHISPER_MODEL`: `small`, `medium`, `large-v3-turbo` (default), or `large-v3`
- `WHISPER_BANGLA_MODEL`: dedicated Bangla CTranslate2 model (default: `OmiKhan/bangla-asr-whisper-medium-ct2`; set to `none` to use `WHISPER_MODEL` for Bangla as well)
- `WHISPER_DEVICE`: `auto` (default), `cuda`, or `cpu`
- `WHISPER_COMPUTE_TYPE`: `auto` (default: `int8_float16` on CUDA, `int8` on CPU), `float16`, or `int8`
- `WHISPER_LANGUAGES`: comma-separated languages for auto-detection, defaulting to `en,bn` (use `auto` to allow all Whisper languages)
- `WHISPER_LANGUAGE`: set to a single language code (e.g. `en` or `bn`) to skip auto-detection and force that language

Example in Command Prompt before running `start.bat`:
```bat
set WHISPER_MODEL=large-v3
set WHISPER_LANGUAGES=en,bn
start.bat
```

### Swap Faster-Whisper for a Cloud API
All speech-to-text logic lives in [transcriber.py](transcriber.py). To use a cloud API instead:
1. Create a new class in `transcriber.py` with a `transcribe(self, audio_path: str) -> str` method.
2. Return an instance of your new class from `create_transcriber()`.

`server.py` and `hotkey.ahk` do not need any changes.

---

## Troubleshooting

### "Dictation server unreachable. Is start.bat running?"
- Check the **Voice Dictation Server** terminal window. If it is still saying `"Loading Faster-Whisper model..."`, wait a few more seconds (especially on first launch while downloading the model).
- If the server window closed immediately, open Command Prompt in the project folder and run:
  ```bat
  .venv\Scripts\python.exe server.py
  ```
  to read the exact error message.

### Pressing `F9` does nothing
- Check the system tray (bottom-right near the clock, click `^` if hidden) for the green **H** AutoHotkey icon.
- If `F9` is intercepted by a laptop's Fn-lock, try `Fn + F9` or change `TOGGLE_HOTKEY` in `hotkey.ahk`.
- If you are typing inside an **Administrator** window (like an elevated Command Prompt or Task Manager), Windows blocks non-admin scripts from sending `Ctrl+V` to admin windows. Either run `hotkey.ahk` as Administrator or dictate into non-elevated apps.

### Wrong microphone or "Failed to open microphone"
- Open **Windows Settings → System → Sound → Input** and make sure your preferred microphone is selected as the **Default** input device and not muted.
- Check **Windows Settings → Privacy & security → Microphone** and confirm **"Let desktop apps access your microphone"** is enabled.

### AutoHotkey asks to install v1 or complains about `#Requires AutoHotkey v2.0`
- You have AutoHotkey v1 installed instead of v2 (or both). Install **AutoHotkey v2.0** from [autohotkey.com](https://www.autohotkey.com/). `start.bat` automatically looks for `C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe`.

### First word gets cut off or nothing is pasted
- Wait for the confirmation beep and **`Listening...`** tooltip before speaking.
- Some heavy apps (like Electron apps or remote desktops) need slightly longer to read the clipboard before it is restored. Increase `PASTE_DELAY_MS := 150` to `250` or `300` in [hotkey.ahk](hotkey.ahk).
