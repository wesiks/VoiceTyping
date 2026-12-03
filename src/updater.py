import re
import time
import threading
import webbrowser
from typing import Optional, Dict, Any, Tuple
from urllib.parse import urlparse
import requests

from config import APP_VERSION

GITHUB_REPO = "wesiks/VoiceTyping"
RELEASES_API_URL = f"https://api.github.com/repos/{GITHUB_REPO}/releases/latest"
RAW_VERSION_URL = f"https://raw.githubusercontent.com/{GITHUB_REPO}/main/version.json"
CDN_VERSION_URL = f"https://cdn.jsdelivr.net/gh/{GITHUB_REPO}@main/version.json"
DEFAULT_RELEASES_URL = f"https://github.com/{GITHUB_REPO}/releases"

ALLOWED_RELEASE_HOSTS = {
    "github.com",
    "www.github.com",
    "objects.githubusercontent.com",
    "release-assets.githubusercontent.com",
}

_CACHE_LOCK = threading.Lock()
_CACHE_DATA: Optional[Dict[str, Any]] = None
_CACHE_TIME: float = 0.0
CACHE_TTL_SECONDS = 60.0

def is_safe_release_url(url: Optional[str]) -> bool:
    if not url or not isinstance(url, str):
        return False
    try:
        parsed = urlparse(url.strip())
        if parsed.scheme != "https":
            return False
        host = (parsed.hostname or "").lower()
        return host in ALLOWED_RELEASE_HOSTS
    except Exception:
        return False

def _sanitize_release_url(url: Optional[str], fallback: str = "") -> str:
    if url and is_safe_release_url(url):
        return url.strip()
    return fallback

def parse_version(v_str: str) -> Tuple[int, ...]:
    clean = re.sub(r"^[^\d]*", "", v_str.strip())
    numbers = []
    for part in clean.split("."):
        m = re.match(r"\d+", part)
        if m:
            numbers.append(int(m.group(0)))
        else:
            break
    while len(numbers) < 3:
        numbers.append(0)
    return tuple(numbers)

def check_github_update(
    current_version: str = APP_VERSION,
    timeout: Tuple[float, float] = (1.2, 1.8),
    proxy_url: Optional[str] = None,
    force_refresh: bool = False
) -> Dict[str, Any]:
    global _CACHE_DATA, _CACHE_TIME

    with _CACHE_LOCK:
        if not force_refresh and _CACHE_DATA is not None:
            if time.time() - _CACHE_TIME < CACHE_TTL_SECONDS:
                cached = dict(_CACHE_DATA)
                cached["from_cache"] = True
                return cached

    result: Dict[str, Any] = {
        "checked": False,
        "has_update": False,
        "current_version": current_version,
        "latest_version": current_version,
        "release_name": "",
        "release_url": DEFAULT_RELEASES_URL,
        "download_url": "",
        "release_notes": "",
        "error": None,
        "from_cache": False
    }

    proxies = None
    if proxy_url and proxy_url.strip():
        p_clean = proxy_url.strip()
        proxies = {"http": p_clean, "https": p_clean}

    fast_endpoints = [CDN_VERSION_URL, RAW_VERSION_URL]
    for url in fast_endpoints:
        try:
            r = requests.get(
                url,
                headers={"User-Agent": "VoiceTyping-App"},
                proxies=proxies,
                timeout=(1.0, 1.5)
            )
            if r.status_code == 200:
                v_data = r.json()
                latest_tag = str(v_data.get("version") or v_data.get("tag", "")).strip()
                if latest_tag:
                    result["checked"] = True
                    result["latest_version"] = latest_tag.lstrip("v")
                    result["release_name"] = str(v_data.get("release_name", f"VoiceTyping {latest_tag}"))
                    result["release_url"] = _sanitize_release_url(
                        v_data.get("release_url"), DEFAULT_RELEASES_URL
                    )
                    result["download_url"] = _sanitize_release_url(
                        v_data.get("download_url"), ""
                    )
                    result["release_notes"] = str(v_data.get("release_notes", ""))

                    if parse_version(latest_tag) > parse_version(current_version):
                        result["has_update"] = True

                    with _CACHE_LOCK:
                        _CACHE_DATA = dict(result)
                        _CACHE_TIME = time.time()
                    return result
        except Exception:
            pass

    try:
        headers = {
            "User-Agent": "VoiceTyping-App",
            "Accept": "application/vnd.github.v3+json"
        }
        resp = requests.get(RELEASES_API_URL, headers=headers, proxies=proxies, timeout=timeout)
        result["checked"] = True

        if resp.status_code == 200:
            data = resp.json()
            tag = data.get("tag_name", "").strip()
            result["latest_version"] = tag.lstrip("v")
            result["release_name"] = data.get("name", f"VoiceTyping {tag}")
            result["release_url"] = _sanitize_release_url(
                data.get("html_url"), DEFAULT_RELEASES_URL
            )
            result["release_notes"] = data.get("body", "")

            for asset in data.get("assets", []):
                name = asset.get("name", "").lower()
                if name.endswith(".exe") and "setup" in name:
                    result["download_url"] = _sanitize_release_url(
                        asset.get("browser_download_url"), ""
                    )
                    break
            if not result["download_url"] and data.get("assets"):
                result["download_url"] = _sanitize_release_url(
                    data["assets"][0].get("browser_download_url"), ""
                )

            current_tuple = parse_version(current_version)
            latest_tuple = parse_version(tag)

            if latest_tuple > current_tuple:
                result["has_update"] = True
        elif resp.status_code == 404:
            result["error"] = "Релизы не найдены"
        else:
            result["error"] = f"Сервер вернул статус {resp.status_code}"

    except requests.exceptions.Timeout:
        result["error"] = "Таймаут соединения с GitHub (медленный интернет/VPN)"
    except requests.exceptions.ConnectionError:
        result["error"] = "Нет подключения к GitHub (проверьте интернет/VPN)"
    except requests.exceptions.RequestException:
        result["error"] = "Ошибка сети при проверке обновлений"
    except Exception as e:
        result["error"] = str(e)

    if result["checked"] and not result.get("error"):
        with _CACHE_LOCK:
            _CACHE_DATA = dict(result)
            _CACHE_TIME = time.time()

    return result

def open_release_page(url: Optional[str] = None):
    target = url if is_safe_release_url(url) else f"{DEFAULT_RELEASES_URL}/latest"
    webbrowser.open(target)
