"""Local push-to-toggle voice dictation HTTP server."""

from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import gc
import os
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

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
import numpy as np
import sounddevice as sd
import uvicorn

from transcriber import Transcriber, create_transcriber

try:
    import winsound
except ImportError:  # Non-Windows fallback
    winsound = None

HOST = "127.0.0.1"
PORT = 8765
SAMPLE_RATE = 16000
CHANNELS = 1
IDLE_TIMEOUT_SECONDS = 120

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
        self._handle: asyncio.TimerHandle | None = None
        self._shutting_down = False

    def _cancel_timer(self) -> None:
        if self._handle is not None:
            self._handle.cancel()
            self._handle = None

    def pause(self) -> None:
        """Pause the idle timer while recording or transcribing."""
        self._cancel_timer()

    def reset(self) -> None:
        """Restart the idle countdown once the server is idle."""
        self._cancel_timer()
        if self._shutting_down or self._timeout <= 0:
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._handle = loop.call_later(self._timeout, self._on_idle_timeout)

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
        self._cancel_timer()
        if self._shutting_down:
            return
        self._shutting_down = True
        print("Shutdown requested. Exiting server to free GPU VRAM and RAM.")
        try:
            loop = asyncio.get_running_loop()
            loop.call_later(delay, self._on_shutdown)
        except RuntimeError:
            self._on_shutdown()

    def cancel(self) -> None:
        """Cancel any pending timer during teardown."""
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
        wf.setsampwidth(2)  # 16-bit PCM = 2 bytes per sample
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(audio.tobytes())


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

    def close(self) -> None:
        """Stop and close any active audio input stream."""
        with self._lock:
            stream = self._stream
            self._stream = None
            self._frames = []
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

    def _audio_callback(
        self,
        indata: np.ndarray,
        frames: int,
        time_info: object,
        status: sd.CallbackFlags,
    ) -> None:
        del frames, time_info, status
        with self._lock:
            if self._state == "recording":
                self._frames.append(indata.copy())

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
                try:
                    stream = sd.InputStream(
                        samplerate=SAMPLE_RATE,
                        channels=CHANNELS,
                        dtype="int16",
                        callback=self._audio_callback,
                    )
                    stream.start()
                except Exception:
                    _refresh_audio_devices()
                    try:
                        stream = sd.InputStream(
                            samplerate=SAMPLE_RATE,
                            channels=CHANNELS,
                            dtype="int16",
                            callback=self._audio_callback,
                        )
                        stream.start()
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
                return JSONResponse(content={"status": "recording"})

            # Currently recording -> stop capture and transition to transcribing.
            stream = self._stream
            self._stream = None
            frames = self._frames
            self._frames = []
            self._state = "transcribing"

        if stream is not None:
            try:
                stream.stop()
            finally:
                stream.close()

        _play_beep(523, 80)

        temp_path: str | None = None
        try:
            if not frames:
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
            return JSONResponse(
                content={"status": "done", "language": language, "text": text},
                media_type="application/json; charset=utf-8",
            )
        finally:
            if temp_path and os.path.exists(temp_path):
                try:
                    os.remove(temp_path)
                except OSError:
                    pass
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
    idle_manager: IdleShutdownManager | None = getattr(
        app.state, "idle_manager", None
    )
    if idle_manager is not None:
        idle_manager.trigger_now(delay=0.05)
    else:
        _request_server_exit()
    return JSONResponse(
        content={"status": "shutting_down"},
        media_type="application/json; charset=utf-8",
    )


if __name__ == "__main__":
    config = uvicorn.Config(app, host=HOST, port=PORT, log_level="info")
    _uvicorn_server = uvicorn.Server(config)
    _uvicorn_server.run()
