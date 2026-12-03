import sys
import time
import ctypes
import threading
from ctypes import wintypes
import pyperclip
from app_logger import get_logger

logger = get_logger("VoiceTyping.Injector")

VK_SHIFT = 0x10
VK_CONTROL = 0x11
VK_MENU = 0x12
VK_V = 0x56
KEYEVENTF_KEYUP = 0x0002
CF_UNICODETEXT = 13
GMEM_MOVEABLE = 0x0002

_clipboard_lock = threading.Lock()
_clipboard_gen = 0

def _set_clipboard_private_text(text: str) -> bool:
    if sys.platform != "win32":
        pyperclip.copy(text)
        return True

    user32 = ctypes.windll.user32
    kernel32 = ctypes.windll.kernel32

    user32.OpenClipboard.argtypes = [wintypes.HWND]
    user32.OpenClipboard.restype = wintypes.BOOL
    user32.CloseClipboard.argtypes = []
    user32.CloseClipboard.restype = wintypes.BOOL
    user32.EmptyClipboard.argtypes = []
    user32.EmptyClipboard.restype = wintypes.BOOL
    user32.SetClipboardData.argtypes = [wintypes.UINT, wintypes.HANDLE]
    user32.SetClipboardData.restype = wintypes.HANDLE
    user32.RegisterClipboardFormatW.argtypes = [wintypes.LPCWSTR]
    user32.RegisterClipboardFormatW.restype = wintypes.UINT

    kernel32.GlobalAlloc.argtypes = [wintypes.UINT, ctypes.c_size_t]
    kernel32.GlobalAlloc.restype = wintypes.HGLOBAL
    kernel32.GlobalLock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalLock.restype = ctypes.c_void_p
    kernel32.GlobalUnlock.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalUnlock.restype = wintypes.BOOL
    kernel32.GlobalFree.argtypes = [wintypes.HGLOBAL]
    kernel32.GlobalFree.restype = wintypes.HGLOBAL

    opened = False
    for _ in range(5):
        if user32.OpenClipboard(None):
            opened = True
            break
        time.sleep(0.015)

    if not opened:
        return False

    try:
        user32.EmptyClipboard()

        encoded = (text + "\0").encode("utf-16-le")
        h_mem = kernel32.GlobalAlloc(GMEM_MOVEABLE, len(encoded))
        if not h_mem:
            return False
        ptr = kernel32.GlobalLock(h_mem)
        if not ptr:
            kernel32.GlobalFree(h_mem)
            return False
        ctypes.memmove(ptr, encoded, len(encoded))
        kernel32.GlobalUnlock(h_mem)
        if not user32.SetClipboardData(CF_UNICODETEXT, h_mem):
            kernel32.GlobalFree(h_mem)
            return False

        for fmt_name in (
            "ExcludeClipboardContentFromMonitorProcessing",
            "CanIncludeInClipboardHistory",
            "CanUploadClipboardContent",
        ):
            fmt_id = user32.RegisterClipboardFormatW(fmt_name)
            if fmt_id:
                h_flag = kernel32.GlobalAlloc(GMEM_MOVEABLE, 4)
                if h_flag:
                    p_flag = kernel32.GlobalLock(h_flag)
                    if p_flag:
                        ctypes.memset(p_flag, 0, 4)
                        kernel32.GlobalUnlock(h_flag)
                        if not user32.SetClipboardData(fmt_id, h_flag):
                            kernel32.GlobalFree(h_flag)
                    else:
                        kernel32.GlobalFree(h_flag)
        return True
    finally:
        user32.CloseClipboard()

def _has_clipboard_unicode_text() -> bool:
    if sys.platform != "win32":
        return True
    try:
        return bool(ctypes.windll.user32.IsClipboardFormatAvailable(CF_UNICODETEXT))
    except Exception:
        return False

def insert_text(text: str, restore_clipboard: bool = True):
    global _clipboard_gen
    if not text:
        return

    with _clipboard_lock:
        _clipboard_gen += 1
        my_gen = _clipboard_gen

        prev_clipboard = None
        if restore_clipboard and _has_clipboard_unicode_text():
            try:
                prev_clipboard = pyperclip.paste()
            except Exception:
                prev_clipboard = None

        try:
            if not _set_clipboard_private_text(text):
                pyperclip.copy(text)
        except Exception as e:
            logger.error("Не удалось скопировать распознанный текст в буфер обмена: %s", e)
            return

    try:
        ctypes.windll.user32.keybd_event(VK_SHIFT, 0, KEYEVENTF_KEYUP, 0)
        ctypes.windll.user32.keybd_event(VK_MENU, 0, KEYEVENTF_KEYUP, 0)
    except Exception:
        pass

    time.sleep(0.06)

    try:
        ctypes.windll.user32.keybd_event(VK_CONTROL, 0, 0, 0)
        ctypes.windll.user32.keybd_event(VK_V, 0, 0, 0)
        time.sleep(0.03)
    finally:
        ctypes.windll.user32.keybd_event(VK_V, 0, KEYEVENTF_KEYUP, 0)
        ctypes.windll.user32.keybd_event(VK_CONTROL, 0, KEYEVENTF_KEYUP, 0)

    logger.info("Вставлен распознанный текст в активное окно (длина: %d символов)", len(text))

    if restore_clipboard and prev_clipboard is not None:
        def _restore_worker(expected_gen: int, old_text: str, inserted_text: str):
            time.sleep(1.5)
            with _clipboard_lock:
                if _clipboard_gen != expected_gen:
                    return
                try:
                    current = pyperclip.paste()
                    if current == inserted_text:
                        pyperclip.copy(old_text)
                except Exception:
                    pass

        threading.Thread(
            target=_restore_worker,
            args=(my_gen, prev_clipboard, text),
            daemon=True,
        ).start()
