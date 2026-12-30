"""Isolated speech-to-text transcription module.

Replace or subclass `Transcriber` (and update `create_transcriber`) to swap
local Faster-Whisper for a cloud transcription API without modifying server.py.
"""

from __future__ import annotations

import ctypes
from dataclasses import dataclass
import glob
import os
import sys
from typing import Protocol
import wave

# Avoid noisy Windows symlink warnings from huggingface_hub on first run.
os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")


def _register_nvidia_dll_dirs() -> None:
    """Expose pip-installed NVIDIA CUDA DLL directories (e.g. nvidia-cublas-cu12) on Windows."""
    if sys.platform != "win32":
        return

    prefixes = {sys.prefix, os.path.dirname(os.path.dirname(os.__file__))}
    for site_pkg in sys.path:
        if site_pkg and os.path.isdir(os.path.join(site_pkg, "nvidia")):
            prefixes.add(site_pkg)

    patterns = []
    for root in prefixes:
        patterns.append(os.path.join(root, "Lib", "site-packages", "nvidia", "*", "bin"))
        patterns.append(os.path.join(root, "nvidia", "*", "bin"))

    seen: set[str] = set()
    for pattern in patterns:
        for dll_dir in glob.glob(pattern):
            norm = os.path.normcase(os.path.abspath(dll_dir))
            if norm in seen or not os.path.isdir(dll_dir):
                continue
            seen.add(norm)
            try:
                os.add_dll_directory(dll_dir)
            except OSError:
                pass
            os.environ["PATH"] = dll_dir + os.pathsep + os.environ.get("PATH", "")


_register_nvidia_dll_dirs()

import ctranslate2
from faster_whisper import WhisperModel
from faster_whisper.vad import VadOptions, collect_chunks, get_speech_timestamps
import numpy as np

TARGET_SAMPLE_RATE = 16000
DEFAULT_MODEL_SIZE = "large-v3-turbo"
DEFAULT_BANGLA_MODEL = "OmiKhan/bangla-asr-whisper-medium-ct2"
# Pin the third-party Bangla model to a specific Hugging Face commit hash.
DEFAULT_BANGLA_MODEL_REVISION: str = "4dec732bf32206b26fa72f13600e1c11e1ec2ad0"
DEFAULT_ALLOWED_LANGUAGES = ("en", "bn")
SOUTH_ASIAN_INDIC_CODES = (
    "bn",
    "hi",
    "as",
    "ur",
    "ne",
    "or",
    "pa",
    "mr",
    "gu",
    "si",
    "ta",
    "te",
    "kn",
    "ml",
)
MAX_CHUNK_SECONDS = 25.0
VAD_OPTIONS = VadOptions(
    threshold=0.35,
    min_silence_duration_ms=500,
    speech_pad_ms=400,
    max_speech_duration_s=MAX_CHUNK_SECONDS,
)


@dataclass(frozen=True)
class TranscriptionResult:
    """Transcribed text together with detected language metadata."""

    text: str
    language: str | None = None
    language_probability: float | None = None


def _cuda_runtime_available() -> bool:
    """Return True only if a CUDA device and required cuBLAS runtime library are usable."""
    try:
        if ctranslate2.get_cuda_device_count() <= 0:
            return False
    except Exception:
        return False

    lib_name = "cublas64_12.dll" if sys.platform == "win32" else "libcublas.so.12"
    try:
        ctypes.CDLL(lib_name)
        return True
    except OSError:
        return False


def _cuda_compute_type_fallback() -> str:
    """Choose the lowest-VRAM supported CUDA compute type, preferring int8_float16."""
    try:
        supported = ctranslate2.get_supported_compute_types("cuda")
    except Exception:
        return "int8_float16"
    for candidate in ("int8_float16", "int8", "float16", "float32"):
        if candidate in supported:
            return candidate
    return "int8_float16"


def _resolve_device_and_compute_type(device: str, compute_type: str) -> tuple[str, str]:
    """Resolve 'auto' device/compute_type with safe CPU fallback."""
    resolved_device = device.strip().lower()
    resolved_compute = compute_type.strip().lower()

    if resolved_device == "auto":
        resolved_device = "cuda" if _cuda_runtime_available() else "cpu"

    if resolved_compute == "auto":
        resolved_compute = (
            _cuda_compute_type_fallback() if resolved_device == "cuda" else "int8"
        )

    return resolved_device, resolved_compute


def _parse_allowed_languages(raw: str | None) -> tuple[str, ...] | None:
    """Parse WHISPER_LANGUAGES env value into a tuple of language codes or None (all)."""
    if raw is None:
        return DEFAULT_ALLOWED_LANGUAGES
    cleaned = raw.strip().lower()
    if cleaned in ("", "auto", "all", "*"):
        return None
    langs: list[str] = []
    for part in cleaned.split(","):
        code = part.strip().lower()
        if code and code not in langs:
            langs.append(code)
    return tuple(langs) if langs else DEFAULT_ALLOWED_LANGUAGES


def _load_audio_input(audio_path: str) -> np.ndarray | str:
    """Load 16kHz 16-bit PCM WAV directly to float32, avoiding PyAV version issues."""
    try:
        with wave.open(audio_path, "rb") as wf:
            if wf.getframerate() != TARGET_SAMPLE_RATE or wf.getsampwidth() != 2:
                return audio_path
            channels = wf.getnchannels()
            if channels < 1:
                return audio_path
            raw = wf.readframes(wf.getnframes())
    except wave.Error:
        return audio_path

    samples = np.frombuffer(raw, dtype=np.int16)
    if channels > 1:
        samples = samples.reshape(-1, channels).mean(axis=1)
    return samples.astype(np.float32) / 32768.0


def _extract_speech_chunks(
    audio: np.ndarray, max_chunk_seconds: float = MAX_CHUNK_SECONDS
) -> list[np.ndarray]:
    """Return VAD-filtered speech chunks bounded by `max_chunk_seconds`."""
    speech_timestamps = get_speech_timestamps(audio, VAD_OPTIONS)
    if not speech_timestamps:
        return []
    audio_chunks, _ = collect_chunks(
        audio, speech_timestamps, max_duration=max_chunk_seconds
    )
    return [chunk for chunk in audio_chunks if chunk.size > 0]


def _transcribe_chunks(
    model: WhisperModel,
    chunks: list[np.ndarray] | str,
    language: str | None,
    *,
    is_bangla_specialist: bool = False,
) -> tuple[str, float]:
    """Transcribe audio chunks with `model` and return `(text, weighted_avg_logprob)`."""
    inputs: list[np.ndarray | str] = (
        chunks if isinstance(chunks, list) else [chunks]
    )
    parts: list[str] = []
    weighted_logprob_sum = 0.0
    total_tokens = 0

    for item in inputs:
        if is_bangla_specialist:
            segments, _ = model.transcribe(
                item,
                language="bn",
                task="transcribe",
                beam_size=3,
                temperature=0.0,
                without_timestamps=True,
                condition_on_previous_text=False,
                vad_filter=False,
            )
        else:
            segments, _ = model.transcribe(
                item,
                language=language,
                beam_size=5,
                vad_filter=isinstance(item, str),
            )
        for seg in segments:
            text = seg.text.strip()
            if text:
                parts.append(text)
                token_weight = max(1, len(getattr(seg, "tokens", ()) or ()))
                weighted_logprob_sum += float(getattr(seg, "avg_logprob", -1.0)) * token_weight
                total_tokens += token_weight

    avg_logprob = weighted_logprob_sum / total_tokens if total_tokens > 0 else -10.0
    return " ".join(parts), avg_logprob


class Transcriber(Protocol):
    """Interface that any local or cloud transcriber must implement."""

    def transcribe(self, audio_path: str) -> str:
        """Transcribe a WAV audio file on disk and return plain text."""
        ...


class FasterWhisperTranscriber:
    """Local speech-to-text with automatic English/Bangla detection and Bangla specialist ASR."""

    def __init__(
        self,
        model_size: str = DEFAULT_MODEL_SIZE,
        bangla_model_size: str | None = DEFAULT_BANGLA_MODEL,
        device: str = "auto",
        compute_type: str = "auto",
        language: str | None = None,
        allowed_languages: tuple[str, ...] | None = DEFAULT_ALLOWED_LANGUAGES,
    ) -> None:
        self.model_size = model_size
        self.device, self.compute_type = _resolve_device_and_compute_type(
            device, compute_type
        )
        self.language = language.strip().lower() if language else None
        self.allowed_languages = allowed_languages
        try:
            self.model = WhisperModel(
                model_size,
                device=self.device,
                compute_type=self.compute_type,
            )
        except Exception as exc:
            if self.device != "cuda":
                raise
            print(
                f"Warning: Could not load Whisper model '{model_size}' on CUDA ({exc}); "
                "falling back to CPU (int8)."
            )
            self.device = "cpu"
            self.compute_type = "int8"
            self.model = WhisperModel(
                model_size,
                device=self.device,
                compute_type=self.compute_type,
            )

        self.bangla_model_size: str | None = None
        self.bangla_model: WhisperModel | None = None
        wants_bangla = (
            self.language == "bn"
            or (
                self.language is None
                and (self.allowed_languages is None or "bn" in self.allowed_languages)
            )
        )
        cleaned_bn = (bangla_model_size or "").strip()
        if wants_bangla and cleaned_bn and cleaned_bn.lower() not in ("none", "off", "false"):
            try:
                bn_model = WhisperModel(
                    cleaned_bn,
                    device=self.device,
                    compute_type=self.compute_type,
                    revision=DEFAULT_BANGLA_MODEL_REVISION,
                )
                bn_model.max_length = 880
                self.bangla_model = bn_model
                self.bangla_model_size = cleaned_bn
            except Exception as exc:
                print(
                    f"Warning: Could not load Bangla model '{cleaned_bn}' ({exc}); "
                    f"falling back to '{model_size}' for Bangla."
                )

    def _detect_language(
        self, speech_audio: np.ndarray
    ) -> tuple[str | None, float | None, bool]:
        """Detect language among `allowed_languages`, returning `(lang, prob, is_borderline)`."""
        if self.language:
            return self.language, 1.0, False

        if self.allowed_languages and len(self.allowed_languages) == 1:
            return self.allowed_languages[0], 1.0, False

        detected_lang, detected_prob, all_probs = self.model.detect_language(
            speech_audio,
            vad_filter=False,
            language_detection_segments=1,
        )
        if not self.allowed_languages:
            return detected_lang, float(detected_prob), False

        prob_map = {code: float(prob) for code, prob in all_probs}
        allowed_set = set(self.allowed_languages)

        if "en" in allowed_set and "bn" in allowed_set:
            en_prob = prob_map.get("en", 0.0)
            bn_prob = prob_map.get("bn", 0.0)
            indic_prob = sum(prob_map.get(code, 0.0) for code in SOUTH_ASIAN_INDIC_CODES)
            # Whisper splits Bangla probability across related South Asian languages
            # (hi, as, ur, ne) while maintaining a strong English prior.
            bn_effective = bn_prob + 0.70 * max(0.0, indic_prob - bn_prob)
            if bn_effective >= en_prob:
                return "bn", max(bn_prob, bn_effective), False
            is_borderline = en_prob < 0.75 or indic_prob >= 0.15
            return "en", en_prob, is_borderline

        candidates = [
            (code, prob_map[code]) for code in self.allowed_languages if code in prob_map
        ]
        if not candidates:
            return detected_lang, float(detected_prob), False

        best_lang, best_prob = max(candidates, key=lambda item: item[1])
        return best_lang, best_prob, False

    def transcribe_detailed(self, audio_path: str) -> TranscriptionResult:
        """Transcribe the given WAV file and return text plus detected language info."""
        audio_input = _load_audio_input(audio_path)
        if isinstance(audio_input, np.ndarray):
            if audio_input.size == 0:
                return TranscriptionResult(text="")
            speech_chunks = _extract_speech_chunks(audio_input)
            if not speech_chunks:
                return TranscriptionResult(text="")
            speech_audio = np.concatenate(speech_chunks, axis=0)
            detected_lang, detected_prob, is_borderline = self._detect_language(
                speech_audio
            )
            chunks_or_path: list[np.ndarray] | str = speech_chunks
        else:
            detected_lang = self.language
            detected_prob = 1.0 if self.language else None
            is_borderline = False
            chunks_or_path = audio_input

        # If English was selected with low/borderline confidence, verify against Bangla
        # on the shared multilingual model so Bangla audio never outputs English gibberish.
        if (
            detected_lang == "en"
            and self.language is None
            and (self.allowed_languages is None or "bn" in self.allowed_languages)
        ):
            en_text, en_logprob = _transcribe_chunks(
                self.model, chunks_or_path, "en", is_bangla_specialist=False
            )
            if is_borderline or en_logprob < -0.58 or not en_text:
                bn_text_check, bn_logprob = _transcribe_chunks(
                    self.model, chunks_or_path, "bn", is_bangla_specialist=False
                )
                if bn_text_check and (
                    not en_text or bn_logprob > en_logprob + 0.05
                ):
                    detected_lang = "bn"
            if detected_lang == "en":
                return TranscriptionResult(
                    text=en_text,
                    language="en",
                    language_probability=detected_prob,
                )

        if detected_lang == "bn" and self.bangla_model is not None:
            text, _ = _transcribe_chunks(
                self.bangla_model,
                chunks_or_path,
                "bn",
                is_bangla_specialist=True,
            )
            return TranscriptionResult(
                text=text,
                language="bn",
                language_probability=detected_prob,
            )

        text, _ = _transcribe_chunks(
            self.model,
            chunks_or_path,
            detected_lang,
            is_bangla_specialist=False,
        )
        return TranscriptionResult(
            text=text,
            language=detected_lang,
            language_probability=detected_prob,
        )

    def transcribe(self, audio_path: str) -> str:
        """Transcribe the given WAV file and return joined, trimmed text."""
        return self.transcribe_detailed(audio_path).text


def create_transcriber() -> Transcriber:
    """Factory used by server.py at startup.

    To switch to a cloud API later (e.g. OpenAI Whisper, Gemini, Deepgram),
    implement a class with a `transcribe(self, audio_path: str) -> str` method
    and return an instance of it here.
    """
    model_size = os.getenv("WHISPER_MODEL", DEFAULT_MODEL_SIZE)
    bangla_model_size = os.getenv("WHISPER_BANGLA_MODEL", DEFAULT_BANGLA_MODEL)
    device = os.getenv("WHISPER_DEVICE", "auto")
    compute_type = os.getenv("WHISPER_COMPUTE_TYPE", "auto")
    language = os.getenv("WHISPER_LANGUAGE") or None
    allowed_languages = _parse_allowed_languages(os.getenv("WHISPER_LANGUAGES"))

    return FasterWhisperTranscriber(
        model_size=model_size,
        bangla_model_size=bangla_model_size,
        device=device,
        compute_type=compute_type,
        language=language,
        allowed_languages=allowed_languages,
    )
