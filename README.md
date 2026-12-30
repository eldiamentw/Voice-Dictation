# Push-to-toggle local voice dictation

This Windows tool turns your speech into text and pastes it into the app you are using. It is for people who would rather talk than type in English or Bangla. Your speech is transcribed on your own computer.

## What you get

- Press `F9`, speak, then press `F9` again. Your words appear where the cursor is.
- It works out whether you spoke English or Bangla.
- Your clipboard (the last thing you copied) is put back after pasting.
- After 120 seconds without use, it closes its background program to free memory. Pressing `F9` starts it again.

## Requirements

- Windows 10 or Windows 11.
- Python 3.10+. Download it from [python.org](https://www.python.org/downloads/) and check "Add Python to PATH" during installation.
- AutoHotkey v2.0, a program that runs keyboard shortcuts. Download v2.0 from [autohotkey.com](https://www.autohotkey.com/).
- A working microphone set as your Windows default recording device.
- Disk space: about 5.5 GB with the NVIDIA packages and both speech models.

An NVIDIA graphics card (GPU) is optional and makes transcription faster.

## Installation

1. Get the project. With Git installed, run:
   ```bat
   git clone https://github.com/eldiamentw/Voice-Dictation.git
   cd Voice-Dictation
   ```
   You can also download the ZIP from GitHub and extract it.
2. Double-click `start.bat`, or run it from Command Prompt or PowerShell. The first run creates `.venv` (a private folder for Python packages) and installs what it needs. It also downloads two speech models, about 3.15 GB in total: `large-v3-turbo` and `OmiKhan/bangla-asr-whisper-medium-ct2`.
3. Wait for `"Ready! Model=large-v3-turbo ..."` in the server window. The server is the program that does the transcribing. A green H icon also appears in the system tray (the icons near the clock).
4. Optional: double-click `install_startup.bat` if you want `F9` to work every time you sign in. You won't need to open `cmd`. To undo this, double-click `uninstall_startup.bat`.

### NVIDIA graphics card (optional)

To use your NVIDIA card, install these CUDA 12 packages (NVIDIA's software for running models on the card):

```bat
.venv\Scripts\python.exe -m pip install nvidia-cublas-cu12 nvidia-cudnn-cu12
```

If the server is already running, stop it so it can restart using the card. Without these packages, or without a supported card, the tool uses your main processor (CPU).

## Usage

1. Click into a text field, for example in Notepad or a browser.
2. Press `F9`. If the server had closed, you first see `"Starting voice engine..."`. This takes about 2 to 3 seconds with a GPU.
3. Wait for the high beep and `"Listening..."`, then speak.
4. Press `F9` again. You hear a lower beep and see `"Transcribing..."`. The text is pasted and a small pop-up names the language.

If no microphone is connected, you see `"No microphone detected"`.

**Recordings are limited to 5 minutes.** If you go past that, the audio is deleted and cannot be recovered. There is no beep or message, and `"Listening..."` stays on screen.

### Stopping it

- **Free memory but keep `F9` ready:** right-click the green H icon and select **Stop Voice Server Now (Free GPU)**. You can also run:
  ```bat
  curl.exe -X POST -H "X-Dictation: 1" http://127.0.0.1:8765/shutdown
  ```
- **Turn off the `F9` shortcut:** right-click the green H icon and select **Exit**.
- **If you used `start.bat`:** you can also close the Voice Dictation Server window, or press `Ctrl+C` inside it.

## Configuration

### Auto-exit time

Edit this line near the top of [server.py](server.py):

```python
IDLE_TIMEOUT_SECONDS = 120  # Seconds in idle state before exiting (set to 0 to disable)
```

The countdown pauses while you are recording or transcribing.

### Hotkey

Edit this line near the top of [hotkey.ahk](hotkey.ahk):

```ahk
TOGGLE_HOTKEY := "F9"
```

For example, `"F8"` is the F8 key and `"^!v"` is `Ctrl + Alt + V`. `"#h"` is `Win + H`, but check that it does not clash with Windows' own dictation shortcut. Save the file and double-click `hotkey.ahk` to apply the change.

### Speech model and languages

These are set with environment variables (settings a program reads when it starts).

| Variable | Values |
|---|---|
| `WHISPER_MODEL` | `small`, `medium`, `large-v3-turbo` (default) or `large-v3` |
| `WHISPER_BANGLA_MODEL` | Default is `OmiKhan/bangla-asr-whisper-medium-ct2`. `none` uses `WHISPER_MODEL` for Bangla. |
| `WHISPER_DEVICE` | `auto` (default), `cuda` (NVIDIA card) or `cpu` |
| `WHISPER_COMPUTE_TYPE` | Number format used by the model: `auto` (default), `float16` or `int8` |
| `WHISPER_LANGUAGES` | Languages to detect. Default is `en,bn`. `auto` allows all Whisper languages. |
| `WHISPER_LANGUAGE` | One language code, such as `en` or `bn`. Skips detection. |

`auto` compute type means `int8_float16` on an NVIDIA card and `int8` on a CPU.

If you only dictate in English, set `WHISPER_LANGUAGES` to `en`. The Bangla model is then not downloaded or loaded.

**For one session,** type these in Command Prompt before running `start.bat`:

```bat
set WHISPER_MODEL=large-v3
set WHISPER_LANGUAGES=en,bn
start.bat
```

Settings made with `set` do not reach the copy that Windows starts when you sign in.

**To keep a setting,** use `setx`:

```bat
setx WHISPER_MODEL "large-v3"
```

Then stop the server, exit the green H icon and double-click `hotkey.ahk`. To undo it, search Windows for "Edit environment variables for your account" and delete the entry.

### Using a cloud service instead

You can replace the local model with an online service such as OpenAI, Gemini or Deepgram:

1. Create a new class in [transcriber.py](transcriber.py) with a `transcribe(self, audio_path: str) -> str` method.
2. Return an instance of your class from `create_transcriber()`.

`server.py` and `hotkey.ahk` do not need changes.

## Updating

`start.bat` does not install new packages once setup has finished. Stop the server, then run:

```bat
git pull
.venv\Scripts\python.exe -m pip install -r requirements.txt
```

## Troubleshooting

### The server is not responding

- If the server window shows `"Loading Faster-Whisper model..."`, wait. The first launch takes longer because the models are downloading.
- If the server was started by `F9`, it has no window. Open `server.log` in the project folder to see errors. Your dictated text is not written there.
- If the server window closed, open Command Prompt in the project folder and run this to see the error:
  ```bat
  .venv\Scripts\python.exe server.py
  ```

### `F9` does nothing

- Look for the green H icon in the system tray. Click `^` if it is hidden.
- Some laptops use `F9` for something else. Try `Fn + F9` or change the hotkey.

### Nothing is pasted, or the first word is cut off

- Wait for the beep and `"Listening..."` before speaking.
- Some apps are slow to read the clipboard, such as remote desktops. In [hotkey.ahk](hotkey.ahk), raise `PASTE_DELAY_MS := 450` to `600` or `750`.
- Windows blocks pasting into Administrator windows, such as an elevated Command Prompt. Dictate into a normal app.

### Microphone problems

- Open Windows Settings, then System, Sound and Input. Check that your microphone is the default and not muted.
- In Windows Settings, open Privacy & security, then Microphone. Turn on "Let desktop apps access your microphone".

### AutoHotkey version errors

If you are asked to install v1, or see a complaint about `#Requires AutoHotkey v2.0`, install AutoHotkey v2.0 from [autohotkey.com](https://www.autohotkey.com/). `start.bat` looks for `C:\Program Files\AutoHotkey\v2\AutoHotkey64.exe`.

## Project files

- [server.py](server.py): local server on `127.0.0.1:8765` (reachable only from your computer). It records audio and has `/toggle`, `/health` and `/shutdown` addresses.
- [transcriber.py](transcriber.py): turns audio into text.
- [hotkey.ahk](hotkey.ahk): handles `F9`, pasting and the tray icon.
- [requirements.txt](requirements.txt): Python packages needed.
- [start.bat](start.bat): sets up and launches everything.
- [install_startup.bat](install_startup.bat) and [uninstall_startup.bat](uninstall_startup.bat): add or remove the Windows Startup entry.
