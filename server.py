"""Local push-to-toggle voice dictation HTTP server."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
from datetime import datetime
import gc
import os
import shutil
import signal
import sys
import tempfile
import threading
from typing import Callable
import wave

# Under pythonw.exe (headless background launch), sys.stdout and sys.stderr are None,
# which causes uvicorn's logging formatter (sys.stdout.isatty()) to crash on startup.
if sys.stdout is None or sys.stderr is None:
    _log_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), "server.log")
    try:
        _log_file = open(_log_path, "a", encoding="utf-8", buffering=1)
    except OSError:
        _log_file = open(os.devnull, "w", encoding="utf-8")
    if sys.stdout is None:
        sys.stdout = _log_file
    if sys.stderr is None:
        sys.stderr = _log_file
else:
    for _stream in (sys.stdout, sys.stderr):
        if hasattr(_stream, "reconfigure"):
            try:
                _stream.reconfigure(encoding="utf-8", errors="replace")
            except Exception:
                pass

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse
import numpy as np
import sounddevice as sd
import uvicorn

from transcriber import Transcriber, create_transcriber

try:
    import winsound
except ImportError:
    winsound = None

HOST = "127.0.0.1"
PORT = 8765
SAMPLE_RATE = 16000
CHANNELS = 1
IDLE_TIMEOUT_SECONDS = 120
MAX_RECORDING_SECONDS = 300
MAX_RECORDING_SAMPLES = MAX_RECORDING_SECONDS * SAMPLE_RATE
FAILED_AUDIO_DIR = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "failed_audio"
)
MAX_FAILED_AUDIO_FILES = 10

_uvicorn_server: uvicorn.Server | None = None


def _request_server_exit() -> None:
    """Signal Uvicorn to shut down cleanly and release all resources."""
    if _uvicorn_server is not None:
        _uvicorn_server.should_exit = True
    else:
        try:
            os.kill(os.getpid(), signal.SIGINT)
        except Exception:
            pass


class IdleShutdownManager:
    """Shuts down the server after a period of inactivity in the idle state."""

    def __init__(
        self,
        timeout_seconds: float,
        on_shutdown: Callable[[], None],
    ) -> None:
        self._timeout = timeout_seconds
        self._on_shutdown = on_shutdown
        self._loop: asyncio.AbstractEventLoop | None = None
        self._handle: asyncio.TimerHandle | None = None
        self._shutting_down = False

    def _dispatch_to_loop(self, fn: Callable[[], None]) -> bool:
        """If called off the event loop thread, marshal `fn` onto it and return True."""
        try:
            self._loop = asyncio.get_running_loop()
            return False
        except RuntimeError:
            if self._loop is not None and not self._loop.is_closed():
                try:
                    self._loop.call_soon_threadsafe(fn)
                except RuntimeError:
                    pass
            return True

    def _cancel_timer(self) -> None:
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None

    def pause(self) -> None:
        """Pause the idle timer while recording or transcribing."""
        if self._dispatch_to_loop(self.pause):
            return
        self._cancel_timer()

    def reset(self) -> None:
        """Restart the idle countdown once the server is idle."""
        if self._dispatch_to_loop(self.reset):
            return
        self._cancel_timer()
        if self._shutting_down or self._timeout <= 0 or self._loop is None:
            return
        self._handle = self._loop.call_later(self._timeout, self._on_idle_timeout)

    def _on_idle_timeout(self) -> None:
        self._handle = None
        if self._shutting_down:
            return
        self._shutting_down = True
        print(
            f"Idle for {self._timeout}s. Shutting down server to free GPU VRAM and RAM."
        )
        self._on_shutdown()

    def trigger_now(self, delay: float = 0.05) -> None:
        """Schedule immediate shutdown after flushing the HTTP response."""
        if self._dispatch_to_loop(lambda: self.trigger_now(delay)):
            return
        self._cancel_timer()
        if self._shutting_down:
            return
        self._shutting_down = True
        print("Shutdown requested. Exiting server to free GPU VRAM and RAM.")
        if self._loop is not None and not self._loop.is_closed():
            self._loop.call_later(delay, self._on_shutdown)
        else:
            self._on_shutdown()

    def cancel(self) -> None:
        """Cancel any pending timer during teardown."""
        if self._dispatch_to_loop(self.cancel):
            return
        self._cancel_timer()


def _play_beep(frequency: int, duration_ms: int) -> None:
    """Play a short confirmation tone on Windows without failing on headless setups."""
    if winsound is None:
        return
    try:
        winsound.Beep(frequency, duration_ms)
    except RuntimeError:
        pass


def _write_wav(frames: list[np.ndarray], path: str) -> None:
    """Write recorded int16 PCM frames to a mono 16kHz WAV file."""
    audio = np.concatenate(frames, axis=0)
    with wave.open(path, "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())


def _save_failed_audio(temp_path: str) -> None:
    """Preserve a failed recording in failed_audio/ and keep only the newest 10."""
    try:
        os.makedirs(FAILED_AUDIO_DIR, exist_ok=True)
        stamp = datetime.now().strftime("%Y%m%d_%H%M%S_%f")
        dest_path = os.path.join(FAILED_AUDIO_DIR, f"failed_{stamp}.wav")
        shutil.move(temp_path, dest_path)
        print(f"Transcription failed or timed out; saved audio to {dest_path}")

        entries = [
            os.path.join(FAILED_AUDIO_DIR, name)
            for name in os.listdir(FAILED_AUDIO_DIR)
            if os.path.isfile(os.path.join(FAILED_AUDIO_DIR, name))
        ]
        entries.sort(key=os.path.getmtime, reverse=True)
        for old_path in entries[MAX_FAILED_AUDIO_FILES:]:
            try:
                os.remove(old_path)
            except OSError:
                pass
    except Exception as exc:
        print(f"Warning: Could not preserve failed audio '{temp_path}': {exc}")


def _refresh_audio_devices() -> None:
    """Reinitialize PortAudio so newly plugged-in microphones are detected."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


def _has_input_device() -> bool:
    """Return True if PortAudio sees a valid default input device."""
    try:
        default_in = sd.default.device[0]
        return default_in is not None and int(default_in) >= 0
    except Exception:
        return False


class DictationRecorder:
    """Thread-safe state machine for microphone capture and transcription."""

    def __init__(
        self,
        transcriber: Transcriber,
        on_busy: Callable[[], None] | None = None,
        on_idle: Callable[[], None] | None = None,
    ) -> None:
        self._transcriber = transcriber
        self._on_busy = on_busy
        self._on_idle = on_idle
        self._lock = threading.Lock()
        self._state = "idle"  # idle | recording | transcribing
        self._stream: sd.InputStream | None = None
        self._frames: list[np.ndarray] = []
        self._samples = 0
        self._recording_timer: threading.Timer | None = None

    def _cancel_recording_timer_locked(self) -> None:
        if self._recording_timer is not None:
            self._recording_timer.cancel()
            self._recording_timer = None

    def _on_recording_timeout(self) -> None:
        with self._lock:
            if self._state != "recording":
                return
            stream = self._stream
            self._stream = None
            self._frames = []
            self._samples = 0
            self._state = "idle"
            self._recording_timer = None
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass
        print(
            f"Recording exceeded {MAX_RECORDING_SECONDS}s limit; "
            "stopped and released microphone."
        )
        if self._on_idle is not None:
            self._on_idle()

    def close(self) -> None:
        """Stop and close any active audio input stream."""
        with self._lock:
            self._cancel_recording_timer_locked()
            stream = self._stream
            self._stream = None
            self._frames = []
            self._samples = 0
            self._state = "idle"
        if stream is not None:
            try:
                stream.stop()
            except Exception:
                pass
            try:
                stream.close()
            except Exception:
                pass

    @property
    def state(self) -> str:
        with self._lock:
            return self._state

    def _open_input_stream(self) -> sd.InputStream:
        stream = sd.InputStream(
            samplerate=SAMPLE_RATE,
            channels=CHANNELS,
            dtype="int16",
            callback=self._audio_callback,
        )
        stream.start()
        return stream

    def _audio_callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        with self._lock:
            if self._state == "recording":
                remaining = MAX_RECORDING_SAMPLES - self._samples
                if remaining > 0:
                    chunk = indata[:remaining].copy()
                    self._frames.append(chunk)
                    self._samples += len(chunk)

    async def toggle(self) -> JSONResponse:
        """Toggle between recording and transcribing."""
        with self._lock:
            if self._state == "transcribing":
                return JSONResponse(
                    status_code=409,
                    content={"status": "busy", "detail": "Transcription in progress"},
                )

            if self._state == "idle":
                if not _has_input_device():
                    _refresh_audio_devices()
                if not _has_input_device():
                    raise HTTPException(
                        status_code=503,
                        detail="No microphone detected. Connect a microphone and try again.",
                    )

                if self._on_busy is not None:
                    self._on_busy()

                # Play confirmation beep before opening the stream so it isn't recorded.
                _play_beep(880, 90)
                self._frames = []
                self._samples = 0
                try:
                    stream = self._open_input_stream()
                except Exception:
                    _refresh_audio_devices()
                    try:
                        stream = self._open_input_stream()
                    except Exception as exc:
                        self._stream = None
                        self._state = "idle"
                        if self._on_idle is not None:
                            self._on_idle()
                        raise HTTPException(
                            status_code=500,
                            detail=f"Failed to open microphone: {exc}",
                        ) from exc

                self._stream = stream
                self._state = "recording"
                timer = threading.Timer(
                    MAX_RECORDING_SECONDS, self._on_recording_timeout
                )
                timer.daemon = True
                timer.start()
                self._recording_timer = timer
                return JSONResponse(content={"status": "recording"})

            self._cancel_recording_timer_locked()
            stream = self._stream
            self._stream = None
            frames = self._frames
            self._frames = []
            self._samples = 0
            self._state = "transcribing"

        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

        _play_beep(523, 80)

        temp_path: str | None = None
        succeeded = False
        try:
            if not frames:
                succeeded = True
                return JSONResponse(
                    content={"status": "done", "language": "", "text": ""},
                    media_type="application/json; charset=utf-8",
                )

            with tempfile.NamedTemporaryFile(suffix=".wav", delete=False) as tmp:
                temp_path = tmp.name

            _write_wav(frames, temp_path)
            if hasattr(self._transcriber, "transcribe_detailed"):
                result = await asyncio.to_thread(
                    self._transcriber.transcribe_detailed, temp_path
                )
                text = result.text
                language = result.language or ""
            else:
                text = await asyncio.to_thread(self._transcriber.transcribe, temp_path)
                language = ""
            succeeded = True
            return JSONResponse(
                content={"status": "done", "language": language, "text": text},
                media_type="application/json; charset=utf-8",
            )
        finally:
            if temp_path:
                if succeeded:
                    try:
                        os.remove(temp_path)
                    except OSError:
                        pass
                else:
                    _save_failed_audio(temp_path)
            with self._lock:
                self._state = "idle"
            if self._on_idle is not None:
                self._on_idle()


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Preload the speech-to-text model once on startup and release it on exit."""
    print("Loading Faster-Whisper model... Please wait.")
    transcriber = create_transcriber()
    idle_manager = IdleShutdownManager(
        timeout_seconds=IDLE_TIMEOUT_SECONDS,
        on_shutdown=_request_server_exit,
    )
    recorder = DictationRecorder(
        transcriber,
        on_busy=idle_manager.pause,
        on_idle=idle_manager.reset,
    )
    application.state.idle_manager = idle_manager
    application.state.recorder = recorder
    idle_manager.reset()

    model_info = getattr(transcriber, "model_size", "custom")
    bn_model_info = getattr(transcriber, "bangla_model_size", None)
    device_info = getattr(transcriber, "device", "unknown")
    compute_info = getattr(transcriber, "compute_type", "unknown")
    langs = getattr(transcriber, "language", None) or getattr(
        transcriber, "allowed_languages", None
    )
    print(
        f"Ready! Model={model_info} bangla_model={bn_model_info} "
        f"device={device_info} ({compute_info}) "
        f"languages={langs} idle_timeout={IDLE_TIMEOUT_SECONDS}s on http://{HOST}:{PORT}"
    )
    try:
        yield
    finally:
        idle_manager.cancel()
        recorder.close()
        application.state.recorder = None
        application.state.idle_manager = None
        del recorder
        del transcriber
        gc.collect()


app = FastAPI(title="Local Voice Dictation Server", lifespan=lifespan)


@app.middleware("http")
async def local_only(request: Request, call_next):
    """Block browser/CSRF requests and require X-Dictation header on POSTs."""
    if request.headers.get("host") != f"{HOST}:{PORT}":
        return JSONResponse(status_code=403, content={"detail": "Forbidden"})
    if "origin" in request.headers:
        return JSONResponse(status_code=403, content={"detail": "Forbidden"})
    if request.method == "POST" and request.headers.get("x-dictation") != "1":
        return JSONResponse(status_code=403, content={"detail": "Forbidden"})
    return await call_next(request)


@app.get("/health")
def health() -> dict[str, str]:
    """Readiness probe for startup scripts and troubleshooting."""
    recorder: DictationRecorder = app.state.recorder
    return {"status": "ok", "state": recorder.state}


@app.post("/toggle")
async def toggle() -> JSONResponse:
    """Start recording on first POST; stop and transcribe on second POST."""
    recorder: DictationRecorder = app.state.recorder
    return await recorder.toggle()


@app.post("/shutdown")
async def shutdown() -> JSONResponse:
    """Shut down the server immediately to release GPU VRAM and RAM."""
    idle_manager: IdleShutdownManager = app.state.idle_manager
    idle_manager.trigger_now(delay=0.05)
    return JSONResponse(
        content={"status": "shutting_down"},
        media_type="application/json; charset=utf-8",
    )


if __name__ == "__main__":
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="info")
    _uvicorn_server = uvicorn.Server(config)
    _uvicorn_server.run()
