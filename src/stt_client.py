import re
from typing import Optional, Tuple
from urllib.parse import urlparse
import requests
import config

GROQ_ENDPOINT = "https://api.groq.com/openai/v1/audio/transcriptions"
MAX_GROQ_WAV_BYTES = 24 * 1024 * 1024
_URL_CREDS_RE = re.compile(r"(https?|socks5h?)://[^:@/\s]+:[^@/\s]+@")

class STTError(Exception):
    pass

def sanitize_url_for_log(text: str) -> str:
    return _URL_CREDS_RE.sub(r"\1://***:***@", text)

def validate_base_url(base_url: str) -> str:
    clean_base = base_url.strip().rstrip("/")
    parsed = urlparse(clean_base)
    if parsed.scheme not in ("https", "http"):
        raise STTError("Некорректный Base URL: требуется протокол https:// (или http://localhost).")
    if parsed.scheme == "http":
        host = (parsed.hostname or "").lower()
        if host not in ("localhost", "127.0.0.1", "::1"):
            raise STTError("Небезопасный Base URL: для удалённых серверов разрешён только HTTPS.")
    if not parsed.netloc:
        raise STTError("Некорректный Base URL.")
    if not clean_base.endswith("/audio/transcriptions"):
        return f"{clean_base}/audio/transcriptions"
    return clean_base

def transcribe_audio(
    wav_bytes: bytes,
    api_key: Optional[str] = None,
    model: Optional[str] = None,
    language: Optional[str] = None,
    prompt: Optional[str] = None,
    proxy_url: Optional[str] = None,
    base_url: Optional[str] = None,
    timeout: Tuple[float, float] = (3.0, 15.0)
) -> str:
    if not wav_bytes:
        return ""
    if len(wav_bytes) > MAX_GROQ_WAV_BYTES:
        raise STTError("Аудиофайл слишком большой для облачной отправки (превышен лимит 24 МБ).")

    key = (api_key or "").strip() or config.GROQ_API_KEY
    if not key:
        raise STTError("GROQ_API_KEY не установлен! Укажите его в настройках программы.")

    headers = {
        "Authorization": f"Bearer {key}",
        "User-Agent": f"VoiceTyping/{config.APP_VERSION}"
    }

    files = {
        "file": ("audio.wav", wav_bytes, "audio/wav")
    }

    active_model = model or config.GROQ_MODEL or "whisper-large-v3-turbo"
    active_lang = language if language is not None else config.LANGUAGE
    if active_lang in ("auto", "None", ""):
        active_lang = None

    if prompt is not None:
        active_prompt = prompt
    elif active_lang == "en":
        active_prompt = "Natural English speech, punctuation: commas, periods, question marks, exclamation marks."
    else:
        active_prompt = config.SYSTEM_PROMPT or "Грамотная русская речь, знаки препинания: запятые, точки, вопросительные знаки."

    data = {
        "model": active_model,
        "temperature": 0.0,
        "response_format": "json"
    }

    if active_lang:
        data["language"] = active_lang
    if active_prompt:
        data["prompt"] = active_prompt

    proxies = None
    if proxy_url and proxy_url.strip():
        p_clean = proxy_url.strip()
        proxies = {"http": p_clean, "https": p_clean}

    if base_url and base_url.strip():
        endpoint = validate_base_url(base_url)
    else:
        endpoint = GROQ_ENDPOINT

    try:
        response = requests.post(
            endpoint,
            headers=headers,
            files=files,
            data=data,
            proxies=proxies,
            timeout=timeout
        )
    except requests.exceptions.Timeout:
        raise STTError("Таймаут запроса к Groq API (сервер не ответил вовремя).")
    except requests.exceptions.RequestException as e:
        raise STTError(f"Ошибка соединения с Groq API: {sanitize_url_for_log(str(e))}")

    if response.status_code == 403:
        raise STTError("Доступ к Groq заблокирован для вашего региона (код 403). Включите VPN, укажите прокси или переключитесь на локальный режим Vosk / Faster-Whisper.")
    elif response.status_code == 401:
        raise STTError("Неверный GROQ_API_KEY. Проверьте ключ в параметрах программы.")
    elif response.status_code != 200:
        raise STTError(f"Ошибка Groq API ({response.status_code}): {response.text[:300]}")

    result = response.json()
    text = result.get("text", "").strip()
    return text
