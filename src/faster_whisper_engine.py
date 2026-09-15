"""
Faster-Whisper локальный STT-движок для VoiceTyping.
Качество на уровне облачного Groq Whisper, но работает полностью офлайн.
Автоматически скачивает модель при первом запуске.
"""
import io
import os
import sys
import wave
import threading
from pathlib import Path
from typing import Optional
from app_logger import get_logger

logger = get_logger("VoiceTyping.FasterWhisper")

_model = None
_model_lock = threading.Lock()
_current_model_size = None
_is_loading = False

AVAILABLE_MODELS = {
    "tiny":   {"label": "Мини (75 МБ — быстрый, низкое качество)",        "size_mb": 75},
    "base":   {"label": "Базовый (145 МБ — быстрый, среднее качество)",    "size_mb": 145},
    "small":  {"label": "Стандарт (480 МБ — баланс скорости и качества)",  "size_mb": 480},
    "medium": {"label": "Продвинутый (1.5 ГБ — высокое качество)",         "size_mb": 1500},
    "large-v3-turbo": {"label": "Максимум (1.6 ГБ — лучшее качество)",     "size_mb": 1600},
}

DEFAULT_MODEL_SIZE = "small"


def get_models_dir() -> Path:
    """Returns the directory where Faster-Whisper models are stored."""
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        d = Path(local_appdata) / "VoiceTyping" / "whisper-models"
    else:
        d = Path.home() / ".cache" / "voicetyping" / "whisper-models"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d


def is_model_downloaded(size: str = DEFAULT_MODEL_SIZE) -> bool:
    """Checks if a Faster-Whisper model is already cached locally."""
    models_dir = get_models_dir()
    # faster-whisper stores models in a subdirectory named after the model
    for p in models_dir.iterdir():
        if size in p.name and p.is_dir():
            return True
    return False


def is_loaded() -> bool:
    """Returns True if a model is currently loaded in memory."""
    return _model is not None


def is_loading() -> bool:
    """Returns True if a model is currently being loaded."""
    return _is_loading


def _detect_device() -> tuple:
    """Detects the best available compute device (CUDA GPU or CPU)."""
    try:
        import torch
        if torch.cuda.is_available():
            logger.info("NVIDIA GPU обнаружен — используем CUDA для ускорения.")
            return "cuda", "float16"
    except ImportError:
        pass
    logger.info("GPU не обнаружен — используем CPU (int8 квантизация).")
    return "cpu", "int8"


def load_model(size: str = DEFAULT_MODEL_SIZE, device: str = "auto"):
    """
    Loads a Faster-Whisper model. Downloads automatically on first use.

    Args:
        size: Model size ('tiny', 'base', 'small', 'medium', 'large-v3-turbo')
        device: 'auto' (GPU if available, else CPU), 'cpu', or 'cuda'
    """
    global _model, _current_model_size, _is_loading

    with _model_lock:
        if _model is not None and _current_model_size == size:
            return _model

        _is_loading = True
        try:
            from faster_whisper import WhisperModel

            if device == "auto":
                dev, compute_type = _detect_device()
            elif device == "cuda":
                dev, compute_type = "cuda", "float16"
            else:
                dev, compute_type = "cpu", "int8"

            logger.info(
                "Загрузка Faster-Whisper модели '%s' (устройство: %s, точность: %s)...",
                size, dev, compute_type
            )

            _model = WhisperModel(
                size,
                device=dev,
                compute_type=compute_type,
                download_root=str(get_models_dir()),
            )
            _current_model_size = size
            logger.info("Модель Faster-Whisper '%s' успешно загружена и готова к работе.", size)
            return _model

        except Exception as e:
            logger.error("Ошибка загрузки модели Faster-Whisper '%s': %s", size, e)
            _model = None
            _current_model_size = None
            raise
        finally:
            _is_loading = False


def preload_async(size: str = DEFAULT_MODEL_SIZE, on_done: "Optional[callable]" = None):
    """Loads model in a background thread without freezing UI."""
    global _is_loading
    if _model is not None and _current_model_size == size:
        if on_done:
            on_done(True)
        return
    if _is_loading:
        return

    def _loader():
        try:
            load_model(size)
            if on_done:
                on_done(True)
        except Exception:
            if on_done:
                on_done(False)

    threading.Thread(target=_loader, daemon=True).start()


def transcribe_wav_bytes(
    wav_bytes: bytes,
    language: str = "ru",
    model_size: str = DEFAULT_MODEL_SIZE,
) -> str:
    """
    Transcribes WAV audio bytes locally using Faster-Whisper.
    Returns recognized text with punctuation.
    """
    if not wav_bytes:
        logger.warning("Faster-Whisper: получены пустые байты WAV.")
        return ""

    try:
        model = load_model(model_size)
    except Exception as e:
        logger.error("Faster-Whisper: модель не загружена, распознавание невозможно: %s", e)
        return ""

    try:
        import numpy as np

        with io.BytesIO(wav_bytes) as bio:
            with wave.open(bio, "rb") as wf:
                n_channels = wf.getnchannels()
                sampwidth = wf.getsampwidth()
                frames = wf.readframes(wf.getnframes())

        # Convert to mono float32 [-1.0, 1.0]
        if sampwidth == 2:
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0
        elif sampwidth == 4:
            audio = np.frombuffer(frames, dtype=np.int32).astype(np.float32) / 2147483648.0
        else:
            audio = np.frombuffer(frames, dtype=np.int16).astype(np.float32) / 32768.0

        # If stereo, take first channel
        if n_channels > 1:
            audio = audio[::n_channels]

        # Determine language
        lang = language if language not in ("auto", "None", "") else None

        segments, info = model.transcribe(
            audio,
            language=lang,
            beam_size=5,
            vad_filter=True,
            vad_parameters=dict(min_silence_duration_ms=500),
        )

        text_parts = [seg.text.strip() for seg in segments if seg.text.strip()]
        result = " ".join(text_parts)

        if result:
            logger.info(
                "Faster-Whisper распознал: '%s' (язык: %s, вероятность: %.2f)",
                result, info.language, info.language_probability
            )
        else:
            logger.info("Faster-Whisper: речь не обнаружена в аудио.")

        return result

    except Exception as e:
        logger.error("Ошибка распознавания через Faster-Whisper: %s", e, exc_info=True)
        return ""


def unload_model():
    """Unloads the model from memory to free RAM."""
    global _model, _current_model_size
    with _model_lock:
        if _model is not None:
            logger.info("Выгрузка модели Faster-Whisper из памяти.")
        _model = None
        _current_model_size = None


def check_idle_unload(idle_seconds: int = 300):
    """
    Placeholder for idle-based unloading.
    Faster-Whisper models are heavier, so we keep them longer.
    """
    pass
