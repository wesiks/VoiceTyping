import io
import wave
import threading
import sounddevice as sd
import numpy as np
from config import SAMPLE_RATE, CHANNELS
from app_logger import get_logger

logger = get_logger("VoiceTyping.Audio")

MAX_RECORDING_SECONDS = 300

class AudioRecorder:
    def __init__(self, sample_rate: int = SAMPLE_RATE, channels: int = CHANNELS, device=None):
        self.sample_rate = sample_rate
        self.channels = channels
        self.device = device
        self.is_recording = False
        self._frames = []
        self._total_samples = 0
        self._max_samples = int(sample_rate * MAX_RECORDING_SECONDS)
        self._lock = threading.Lock()
        self._stream = None
        self._chunk_callback = None
        self._level_callback = None

    def set_device(self, device):
        with self._lock:
            self.device = device

    def _close_stream_safe(self, stream):
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def _audio_callback(self, indata, frames, time_info, status):
        chunk = indata.copy()
        with self._lock:
            if not self.is_recording:
                return
            if self._total_samples < self._max_samples:
                self._frames.append(chunk)
                self._total_samples += len(chunk)
            level_cb = self._level_callback
            chunk_cb = self._chunk_callback

        if level_cb:
            try:
                float_data = chunk.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(float_data ** 2)))
                scaled = min(1.0, rms * 14.0)
                level = float(np.power(scaled, 0.75))
                level_cb(level)
            except Exception:
                pass

        if chunk_cb:
            try:
                chunk_cb(chunk.tobytes())
            except Exception:
                pass

    def start(self, chunk_callback=None, level_callback=None, device=None):
        with self._lock:
            old_stream = self._stream
            self._stream = None
            self.is_recording = False

        self._close_stream_safe(old_stream)

        with self._lock:
            self._frames = []
            self._total_samples = 0
            self._chunk_callback = chunk_callback
            self._level_callback = level_callback
            self.is_recording = True
            dev_to_use = device if device is not None else self.device

        new_stream = None
        try:
            new_stream = sd.InputStream(
                samplerate=self.sample_rate,
                channels=self.channels,
                dtype="int16",
                blocksize=1200,
                device=dev_to_use,
                callback=self._audio_callback,
            )
            new_stream.start()
        except Exception as e:
            logger.warning("Ошибка старта аудиопотока с устройством %s: %s", dev_to_use, e)
            self._close_stream_safe(new_stream)
            new_stream = None
            if dev_to_use is not None:
                try:
                    logger.info("Попытка переключения на микрофон по умолчанию...")
                    new_stream = sd.InputStream(
                        samplerate=self.sample_rate,
                        channels=self.channels,
                        dtype="int16",
                        blocksize=1200,
                        device=None,
                        callback=self._audio_callback,
                    )
                    new_stream.start()
                except Exception as e2:
                    logger.error("Ошибка старта аудиопотока по умолчанию: %s", e2)
                    self._close_stream_safe(new_stream)
                    new_stream = None

        with self._lock:
            if new_stream is not None and self.is_recording:
                self._stream = new_stream
            else:
                self.is_recording = False
                self._stream = None
                if new_stream is not None:
                    self._close_stream_safe(new_stream)

    def stop(self) -> bytes | None:
        with self._lock:
            if not self.is_recording and self._stream is None:
                return None

            self.is_recording = False
            stream = self._stream
            self._stream = None
            self._chunk_callback = None
            self._level_callback = None

        self._close_stream_safe(stream)

        with self._lock:
            frames = self._frames
            self._frames = []
            self._total_samples = 0

        if not frames:
            return None

        try:
            audio_data = np.concatenate(frames, axis=0)
        except Exception:
            return None

        min_samples = int(self.sample_rate * 0.25)
        if len(audio_data) < min_samples:
            return None

        wav_buffer = io.BytesIO()
        with wave.open(wav_buffer, "wb") as wf:
            wf.setnchannels(self.channels)
            wf.setsampwidth(2)
            wf.setframerate(self.sample_rate)
            wf.writeframes(audio_data.tobytes())

        wav_buffer.seek(0)
        return wav_buffer.read()
