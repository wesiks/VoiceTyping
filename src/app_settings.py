import base64
import ctypes
import json
import os
import sys
import winreg
from pathlib import Path

from app_logger import get_logger

logger = get_logger("VoiceTyping.Settings")

def get_app_data_dir() -> Path:
    app_data = os.environ.get("APPDATA")
    if app_data:
        d = Path(app_data) / "VoiceTyping"
    else:
        d = Path.home() / ".voicetyping"
    try:
        d.mkdir(parents=True, exist_ok=True)
    except Exception:
        pass
    return d

def _get_base_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent

SETTINGS_FILE = get_app_data_dir() / "settings.json"
LOCAL_SETTINGS_FILE = _get_base_dir() / "settings.json"
ENV_FILE = _get_base_dir() / ".env"

DEFAULT_SETTINGS = {
    "groq_api_key": "",
    "hotkey": "f8",
    "activation_mode": "hold",
    "block_hotkey": True,
    "theme": "dark",
    "sound_enabled": True,
    "sound_volume": 0.5,
    "language": "ru",
    "autostart": False,
    "minimize_to_tray": True,
    "stream_preview": True,
    "voice_punctuation": True,
    "trailing_space": False,
    "check_updates": True,
    "stt_mode": "auto",
    "whisper_model_size": "small",
    "audio_device": None,
    "proxy_url": "",
    "api_base_url": "",
}

def _dpapi_protect(plaintext: str) -> str:
    if not plaintext or sys.platform != "win32":
        return ""
    try:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        raw = plaintext.encode("utf-8")
        buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        in_blob = DATA_BLOB(len(raw), buf)
        out_blob = DATA_BLOB()

        if ctypes.windll.crypt32.CryptProtectData(
            ctypes.byref(in_blob), "VoiceTyping", None, None, None, 0, ctypes.byref(out_blob)
        ):
            try:
                encrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return base64.b64encode(encrypted).decode("ascii")
            finally:
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception as e:
        logger.debug("DPAPI protect fallback: %s", e)
    return ""

def _dpapi_unprotect(encoded: str) -> str:
    if not encoded or sys.platform != "win32":
        return ""
    try:
        from ctypes import wintypes

        class DATA_BLOB(ctypes.Structure):
            _fields_ = [
                ("cbData", wintypes.DWORD),
                ("pbData", ctypes.POINTER(ctypes.c_ubyte)),
            ]

        raw = base64.b64decode(encoded.encode("ascii"))
        buf = (ctypes.c_ubyte * len(raw)).from_buffer_copy(raw)
        in_blob = DATA_BLOB(len(raw), buf)
        out_blob = DATA_BLOB()

        if ctypes.windll.crypt32.CryptUnprotectData(
            ctypes.byref(in_blob), None, None, None, None, 0, ctypes.byref(out_blob)
        ):
            try:
                decrypted = ctypes.string_at(out_blob.pbData, out_blob.cbData)
                return decrypted.decode("utf-8")
            finally:
                ctypes.windll.kernel32.LocalFree(out_blob.pbData)
    except Exception as e:
        logger.warning("Не удалось расшифровать API-ключ через DPAPI: %s", e)
    return ""

def load_settings() -> dict:
    settings = DEFAULT_SETTINGS.copy()

    if not SETTINGS_FILE.exists() and LOCAL_SETTINGS_FILE.exists():
        try:
            with open(LOCAL_SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict):
                    settings.update(saved)
            save_settings(settings)
        except Exception as e:
            logger.warning("Не удалось мигрировать локальные настройки: %s", e)

    if SETTINGS_FILE.exists():
        try:
            with open(SETTINGS_FILE, "r", encoding="utf-8") as f:
                saved = json.load(f)
                if isinstance(saved, dict):
                    settings.update(saved)
        except Exception as e:
            logger.warning("Не удалось прочитать settings.json: %s", e)

    enc_key = settings.pop("groq_api_key_enc", "")
    if enc_key and not settings.get("groq_api_key"):
        settings["groq_api_key"] = _dpapi_unprotect(enc_key)

    if not settings.get("groq_api_key") and ENV_FILE.exists():
        try:
            with open(ENV_FILE, "r", encoding="utf-8") as f:
                for line in f:
                    line = line.strip()
                    if line.startswith("GROQ_API_KEY="):
                        key = line.split("=", 1)[1].strip().strip('"').strip("'")
                        if key:
                            settings["groq_api_key"] = key
                            break
        except Exception:
            pass

    return settings

def save_settings(settings: dict):
    to_write = dict(settings)
    raw_key = str(to_write.get("groq_api_key", "") or "").strip()

    if raw_key and sys.platform == "win32":
        enc = _dpapi_protect(raw_key)
        if enc:
            to_write["groq_api_key_enc"] = enc
            to_write["groq_api_key"] = ""
    else:
        to_write.pop("groq_api_key_enc", None)

    try:
        SETTINGS_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp_file = SETTINGS_FILE.with_suffix(".tmp")
        with open(tmp_file, "w", encoding="utf-8") as f:
            json.dump(to_write, f, indent=2, ensure_ascii=False)
        os.replace(tmp_file, SETTINGS_FILE)
    except Exception as e:
        logger.error("Ошибка сохранения настроек: %s", e)

def set_windows_autostart(enable: bool, app_name: str = "VoiceTyping"):
    if sys.platform != "win32":
        return False
    key_path = r"Software\Microsoft\Windows\CurrentVersion\Run"
    try:
        key = winreg.OpenKey(
            winreg.HKEY_CURRENT_USER,
            key_path,
            0,
            winreg.KEY_SET_VALUE | winreg.KEY_QUERY_VALUE,
        )
        try:
            if enable:
                if getattr(sys, "frozen", False):
                    exe_path = f'"{sys.executable}"'
                else:
                    script_path = Path(__file__).resolve().parent.parent / "main.py"
                    python_exe = sys.executable
                    pythonw = Path(python_exe).with_name("pythonw.exe")
                    if pythonw.exists():
                        python_exe = str(pythonw)
                    exe_path = f'"{python_exe}" "{script_path}"'
                winreg.SetValueEx(key, app_name, 0, winreg.REG_SZ, exe_path)
            else:
                try:
                    winreg.DeleteValue(key, app_name)
                except FileNotFoundError:
                    pass
        finally:
            winreg.CloseKey(key)
        return True
    except Exception as e:
        logger.error("Ошибка настройки автозапуска: %s", e)
        return False
