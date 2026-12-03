import ctypes
import sys
import time
import threading
import webbrowser

from PyQt6.QtWidgets import QApplication, QSystemTrayIcon, QMenu
from PyQt6.QtGui import QAction
from PyQt6.QtCore import QTimer
from PyQt6.QtNetwork import QLocalServer, QLocalSocket
from pynput import keyboard

import config
from app_logger import get_logger, open_logs_folder
from app_settings import load_settings
from themes import get_theme
from audio_recorder import AudioRecorder
from stream_recognizer import StreamRecognizer
from stt_client import transcribe_audio, STTError
import faster_whisper_engine
from text_injector import insert_text
from sound_signals import play_start_sound, play_stop_sound, play_error_sound
from qt_overlay import ModernHUD, AudioSignalBridge
from live_punctuator import format_live_text
from settings_window import SettingsWindow, get_app_icon
from tray_icon import create_app_icon
from font_loader import init_custom_fonts, get_body_font, get_font_families
from updater import check_github_update, open_release_page
from memory_manager import trim_process_memory

logger = get_logger("VoiceTyping.Main")

app_settings = load_settings()
try:
    recorder = AudioRecorder(device=app_settings.get("audio_device", None))
    logger.info("AudioRecorder успешно создан (устройство: %s)", app_settings.get("audio_device", "по умолчанию"))
except Exception as e:
    logger.error("Не удалось инициализировать AudioRecorder на старте: %s", e)
    recorder = None

stream_recognizer = None
bridge = None
hud = None
tray = None
settings_win = None
keyboard_listener = None
act_info = None

is_recording = False
state_lock = threading.Lock()
current_target_key = None
current_target_vk = None
current_session_id = 0
last_press_time = 0.0
last_release_time = 0.0

_VK_MAP = {
    "f1": 0x70, "f2": 0x71, "f3": 0x72, "f4": 0x73,
    "f5": 0x74, "f6": 0x75, "f7": 0x76, "f8": 0x77,
    "f9": 0x78, "f10": 0x79, "f11": 0x7A, "f12": 0x7B,
    "caps_lock": 0x14, "scroll_lock": 0x91, "pause": 0x13,
    "insert": 0x2D, "alt_r": 0xA5, "ctrl_r": 0xA3,
}

def parse_target_key(hotkey_str: str):
    name = hotkey_str.lower().strip()
    special_keys = {
        "f1": keyboard.Key.f1,
        "f2": keyboard.Key.f2,
        "f3": keyboard.Key.f3,
        "f4": keyboard.Key.f4,
        "f5": keyboard.Key.f5,
        "f6": keyboard.Key.f6,
        "f7": keyboard.Key.f7,
        "f8": keyboard.Key.f8,
        "f9": keyboard.Key.f9,
        "f10": keyboard.Key.f10,
        "f11": keyboard.Key.f11,
        "f12": keyboard.Key.f12,
        "caps_lock": keyboard.Key.caps_lock,
        "scroll_lock": keyboard.Key.scroll_lock,
        "pause": keyboard.Key.pause,
        "insert": keyboard.Key.insert,
        "alt_r": keyboard.Key.alt_r,
        "ctrl_r": keyboard.Key.ctrl_r,
    }
    return special_keys.get(name, name)

def parse_target_vk(hotkey_str: str):
    name = hotkey_str.lower().strip()
    if name in _VK_MAP:
        return _VK_MAP[name]
    if len(name) == 1 and name.isascii():
        return ord(name.upper())
    return None

current_target_key = parse_target_key(app_settings.get("hotkey", "f8"))
current_target_vk = parse_target_vk(app_settings.get("hotkey", "f8"))

def is_target_key(key) -> bool:
    if isinstance(current_target_key, keyboard.Key):
        return key == current_target_key
    if hasattr(key, "char") and key.char:
        return key.char.lower() == current_target_key
    if hasattr(key, "vk") and key.vk:
        if isinstance(current_target_key, str) and len(current_target_key) == 1:
            if ord(current_target_key.upper()) == key.vk:
                return True
    return False

def _is_ctrl_shift_down() -> bool:
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        ctrl = bool(user32.GetAsyncKeyState(0x11) & 0x8000)
        shift = bool(user32.GetAsyncKeyState(0x10) & 0x8000)
        return ctrl and shift
    except Exception:
        return False

def _get_sound_volume(base_volume: float = 0.30) -> float:
    if not app_settings.get("sound_enabled", True):
        return 0.0
    vol_setting = float(app_settings.get("sound_volume", 0.5))
    return max(0.0, min(1.0, base_volume * (vol_setting / 0.5)))

def on_live_text(raw_text: str):
    if bridge and raw_text:
        apply_vp = app_settings.get("voice_punctuation", True)
        formatted = format_live_text(raw_text, apply_voice_punct=apply_vp)
        bridge.sig_live_text.emit(formatted)

def _process_final_audio_worker(session_id: int, wav_bytes: bytes, fallback_raw_text: str, settings_snap: dict):
    final_text = ""
    stt_mode = settings_snap.get("stt_mode", "auto")
    api_key = settings_snap.get("groq_api_key", "").strip() or config.GROQ_API_KEY
    proxy_url = settings_snap.get("proxy_url", "").strip()
    api_base_url = settings_snap.get("api_base_url", "").strip()

    logger.info(
        "Обработка аудио (сессия %d): режим='%s', размер WAV=%d байт, локальный поток=%d симв.",
        session_id, stt_mode, len(wav_bytes) if wav_bytes else 0, len(fallback_raw_text or "")
    )

    def _is_stale() -> bool:
        with state_lock:
            return session_id != current_session_id or is_recording

    try:
        if _is_stale():
            logger.info("Сессия %d устарела или идет новая запись, отмена обработки.", session_id)
            return

        if bridge:
            bridge.sig_processing.emit()

        if stt_mode == "vosk":
            final_text = fallback_raw_text
            if not final_text and wav_bytes and stream_recognizer:
                final_text = stream_recognizer.transcribe_wav_bytes(wav_bytes)
            logger.info("Режим Vosk: получен результат (%d симв.)", len(final_text or ""))

        elif stt_mode == "local_fast":
            if wav_bytes:
                fw_model = settings_snap.get("whisper_model_size", "small")
                logger.info("Отправка аудио в Faster-Whisper (модель: %s)...", fw_model)
                final_text = faster_whisper_engine.transcribe_wav_bytes(
                    wav_bytes,
                    language=settings_snap.get("language", "ru"),
                    model_size=fw_model,
                )
                logger.info("Faster-Whisper завершил распознавание (%d симв.)", len(final_text or ""))
            if not final_text:
                final_text = fallback_raw_text

        elif stt_mode == "groq":
            if not api_key and not api_base_url:
                logger.warning("Режим Groq выбран, но API-ключ не задан.")
                if bridge and not _is_stale():
                    bridge.sig_error.emit("Укажите Groq API ключ")
                return
            if wav_bytes:
                user_lang = settings_snap.get("language", "ru")
                try:
                    logger.info("Отправка аудио в Groq Cloud API...")
                    final_text = transcribe_audio(
                        wav_bytes,
                        api_key=api_key,
                        language=user_lang,
                        proxy_url=proxy_url,
                        base_url=api_base_url
                    )
                    logger.info("Groq Cloud успешно вернул текст (%d симв.)", len(final_text or ""))
                except (STTError, Exception) as e:
                    logger.warning("Сбой Groq API: %s", e)
                    if bridge and not _is_stale():
                        bridge.sig_error.emit("Ошибка Groq API")
                    return

        elif stt_mode == "auto":
            if wav_bytes:
                fw_model = settings_snap.get("whisper_model_size", "small")
                try:
                    logger.info("Режим Авто: Faster-Whisper (модель: %s)...", fw_model)
                    final_text = faster_whisper_engine.transcribe_wav_bytes(
                        wav_bytes,
                        language=settings_snap.get("language", "ru"),
                        model_size=fw_model,
                    )
                    logger.info("Faster-Whisper завершил распознавание (%d симв.)", len(final_text or ""))
                except Exception as e:
                    logger.warning("Faster-Whisper сбой: %s. Переход на Vosk...", e)
                    final_text = fallback_raw_text
                    if not final_text and stream_recognizer:
                        final_text = stream_recognizer.transcribe_wav_bytes(wav_bytes)
            if not final_text:
                final_text = fallback_raw_text
                if not final_text and wav_bytes and stream_recognizer:
                    final_text = stream_recognizer.transcribe_wav_bytes(wav_bytes)
            logger.info("Режим Авто итог: %d симв.", len(final_text or ""))
    except Exception as e:
        logger.error("Ошибка обработки аудио: %s", e, exc_info=True)

    if _is_stale():
        return

    apply_vp = settings_snap.get("voice_punctuation", True)
    if final_text:
        final_text = format_live_text(final_text, apply_voice_punct=apply_vp)
    elif fallback_raw_text and stt_mode != "groq":
        final_text = format_live_text(fallback_raw_text, apply_voice_punct=apply_vp)
    elif wav_bytes and stream_recognizer and stt_mode != "groq":
        raw_local = stream_recognizer.transcribe_wav_bytes(wav_bytes)
        if raw_local:
            final_text = format_live_text(raw_local, apply_voice_punct=apply_vp)

    if final_text:
        if settings_snap.get("trailing_space", False):
            final_text += " "
        logger.info("Вставка распознанного текста (%d симв.)", len(final_text))
        insert_text(final_text)
        if bridge and not _is_stale():
            bridge.sig_done.emit(final_text)
    else:
        logger.warning("Аудио не распознано (тишина, микрофон не уловил голос или нет речи).")
        vol = _get_sound_volume(0.28)
        if vol > 0.01:
            play_error_sound(volume=vol)
        if bridge and not _is_stale():
            bridge.sig_error.emit("Речь не распознана")

    threading.Timer(2.0, trim_process_memory).start()

def _start_recording(now: float):
    global is_recording, current_session_id, last_press_time
    if recorder is None:
        logger.error("Запись невозможна: AudioRecorder не инициализирован.")
        if bridge:
            bridge.sig_error.emit("Микрофон недоступен")
        return

    with state_lock:
        if is_recording:
            return
        is_recording = True
        current_session_id += 1
        session_id = current_session_id
        last_press_time = now
        settings_snap = dict(app_settings)

    mode = settings_snap.get("activation_mode", "hold")
    hk_str = str(settings_snap.get("hotkey", "f8")).upper()
    logger.info("Старт записи (сессия %d, режим: %s, хоткей: %s)", session_id, mode, hk_str)

    vol = _get_sound_volume(0.30)
    if vol > 0.01:
        play_start_sound(volume=vol)

    if bridge:
        bridge.sig_recording_started.emit()

    use_stream = settings_snap.get("stream_preview", True) and stream_recognizer is not None
    if use_stream:
        stream_recognizer.start(on_partial_text_callback=on_live_text)

    recorder.start(
        chunk_callback=stream_recognizer.feed_audio if use_stream else None,
        level_callback=bridge.sig_audio_level.emit if bridge else None,
        device=settings_snap.get("audio_device", None)
    )

def _cancel_recording():
    global is_recording
    with state_lock:
        if not is_recording:
            return
        is_recording = False
        session_id = current_session_id
        settings_snap = dict(app_settings)

    if recorder is not None:
        recorder.stop()
    use_stream = settings_snap.get("stream_preview", True) and stream_recognizer is not None
    if use_stream:
        stream_recognizer.stop()

    vol = _get_sound_volume(0.24)
    if vol > 0.01:
        play_error_sound(volume=vol)

    with state_lock:
        same_session = (session_id == current_session_id)
    if bridge and same_session:
        bridge.sig_hide.emit()

    logger.info("Запись отменена пользователем (Esc).")
    threading.Timer(1.0, trim_process_memory).start()

def _stop_recording(now: float):
    global is_recording, last_release_time
    with state_lock:
        if not is_recording:
            return
        is_recording = False
        last_release_time = now
        session_id = current_session_id
        duration = now - last_press_time
        settings_snap = dict(app_settings)

    use_stream = settings_snap.get("stream_preview", True) and stream_recognizer is not None
    wav_bytes = recorder.stop() if recorder is not None else None
    fallback_raw_text = stream_recognizer.stop() if use_stream else ""

    logger.info("Остановка записи (сессия %d, длительность: %.2fs, аудио: %d байт)",
                session_id, duration, len(wav_bytes) if wav_bytes else 0)

    if duration < 0.22 or (not wav_bytes and not fallback_raw_text):
        logger.info("Слишком короткое нажатие (%.2fs) или нет звука — отмена.", duration)
        with state_lock:
            same_session = (session_id == current_session_id)
        if bridge and same_session:
            bridge.sig_hide.emit()
        return

    vol = _get_sound_volume(0.25)
    if vol > 0.01:
        play_stop_sound(volume=vol)

    threading.Thread(
        target=_process_final_audio_worker,
        args=(session_id, wav_bytes, fallback_raw_text, settings_snap),
        daemon=True
    ).start()

def _handle_target_press():
    now = time.time()
    with state_lock:
        mode = app_settings.get("activation_mode", "hold")
        rec = is_recording
        last_p = last_press_time
        last_r = last_release_time

    if mode == "toggle":
        if now - last_p < 0.25:
            return
        if rec:
            threading.Thread(target=_stop_recording, args=(now,), daemon=True).start()
        else:
            threading.Thread(target=_start_recording, args=(now,), daemon=True).start()
        return

    if rec or (now - last_r < 0.10):
        return

    threading.Thread(target=_start_recording, args=(now,), daemon=True).start()

def _handle_target_release():
    with state_lock:
        mode = app_settings.get("activation_mode", "hold")
        rec = is_recording
    if mode == "toggle" or not rec:
        return

    now = time.time()
    threading.Thread(target=_stop_recording, args=(now,), daemon=True).start()

def _win32_event_filter(msg, data):
    with state_lock:
        should_block = app_settings.get("block_hotkey", True)
        vk = current_target_vk
    if not should_block or vk is None:
        return True

    if msg in (0x0100, 0x0101, 0x0104, 0x0105):

        if getattr(data, "flags", 0) & 0x10:
            return True
        if getattr(data, "vkCode", None) == vk:
            if msg in (0x0100, 0x0104):
                _handle_target_press()
            else:
                _handle_target_release()
            if keyboard_listener is not None:
                keyboard_listener.suppress_event()
    return True

def on_press(key):
    if _is_ctrl_shift_down():
        is_v = False
        if hasattr(key, "char") and key.char and key.char.lower() == "v":
            is_v = True
        elif getattr(key, "vk", None) == 86:
            is_v = True
        if is_v:
            if bridge:
                bridge.sig_open_settings.emit()
            return

    if key == keyboard.Key.esc:
        with state_lock:
            rec = is_recording
        if rec:
            threading.Thread(target=_cancel_recording, daemon=True).start()
            return

    if not is_target_key(key):
        return

    _handle_target_press()

def on_release(key):
    if not is_target_key(key):
        return

    _handle_target_release()

def open_settings_dialog():
    global settings_win
    if settings_win is None:
        settings_win = SettingsWindow()
        settings_win.theme_changed.connect(on_theme_changed)
        settings_win.settings_saved.connect(on_settings_saved)
        settings_win.finished.connect(_on_settings_closed)
    settings_win.show()
    settings_win.raise_()
    settings_win.activateWindow()

def _on_settings_closed(_result=0):
    if not app_settings.get("minimize_to_tray", True):
        QApplication.instance().quit()

def on_theme_changed(theme_id: str):
    if hud:
        hud.set_theme(theme_id)
    if tray:
        theme = get_theme(theme_id)
        tray.setIcon(create_app_icon(theme["accent"]))

def on_settings_saved(new_settings: dict):
    global app_settings, current_target_key, current_target_vk, stream_recognizer
    new_stream = new_settings.get("stream_preview", True)
    new_lang = new_settings.get("language", "ru")

    with state_lock:
        app_settings = dict(new_settings)
        current_target_key = parse_target_key(app_settings.get("hotkey", "f8"))
        current_target_vk = parse_target_vk(app_settings.get("hotkey", "f8"))

    config.GROQ_API_KEY = new_settings.get("groq_api_key", "").strip()
    config.LANGUAGE = new_lang
    if recorder is not None:
        recorder.set_device(new_settings.get("audio_device", None))

    on_theme_changed(new_settings.get("theme", "dark"))
    hk_upper = new_settings.get("hotkey", "f8").upper()
    if hud:
        hud.set_hotkey(hk_upper)
    if tray:
        tray.setToolTip(f"VoiceTyping [{hk_upper}]")
    if act_info:
        act_info.setText(f"Горячая клавиша: {hk_upper}")

    new_mode = new_settings.get("stt_mode", "auto")
    need_vosk = (new_stream or new_mode in ("auto", "vosk"))
    if not need_vosk:
        if stream_recognizer:
            stream_recognizer.unload()
            stream_recognizer = None
        trim_process_memory()
    else:
        if stream_recognizer is None or stream_recognizer.lang != new_lang:
            if stream_recognizer:
                stream_recognizer.unload()
            stream_recognizer = StreamRecognizer(sample_rate=config.SAMPLE_RATE, lang=new_lang, auto_load=False)
            stream_recognizer.preload_async()

    if new_mode in ("auto", "local_fast"):
        fw_size = new_settings.get("whisper_model_size", "small")
        faster_whisper_engine.preload_async(fw_size)
    else:
        faster_whisper_engine.unload_model()

def run_app():
    global hud, bridge, stream_recognizer, tray, keyboard_listener, act_info

    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("wesiks.voicetyping.app.3.0")
        except Exception:
            pass

    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setWindowIcon(get_app_icon())

    ipc_name = "VoiceTyping_SingleInstance_IPC"
    client_socket = QLocalSocket()
    client_socket.connectToServer(ipc_name)
    if client_socket.waitForConnected(400):
        client_socket.write(b"SHOW_SETTINGS")
        client_socket.waitForBytesWritten(400)
        client_socket.disconnectFromServer()
        sys.exit(0)

    ipc_server = QLocalServer()
    QLocalServer.removeServer(ipc_name)
    ipc_server.listen(ipc_name)

    def _handle_ipc_connection():
        conn = ipc_server.nextPendingConnection()
        if not conn:
            return

        def _on_ready_read():
            msg = conn.readAll().data().decode("utf-8", errors="ignore")
            if "SHOW_SETTINGS" in msg:
                open_settings_dialog()
            conn.disconnectFromServer()

        conn.readyRead.connect(_on_ready_read)
        conn.disconnected.connect(conn.deleteLater)

    ipc_server.newConnection.connect(_handle_ipc_connection)

    init_custom_fonts()
    app.setFont(get_body_font(10))

    bridge = AudioSignalBridge()
    hud = ModernHUD(theme_id=app_settings.get("theme", "dark"), hotkey=app_settings.get("hotkey", "f8"))

    bridge.sig_recording_started.connect(hud.show_recording)
    bridge.sig_live_text.connect(hud.update_live_text)
    bridge.sig_audio_level.connect(hud.set_audio_level)
    bridge.sig_processing.connect(hud.show_processing)
    bridge.sig_done.connect(hud.show_done)
    bridge.sig_error.connect(hud.show_error)
    bridge.sig_hide.connect(hud.hide_hud)
    bridge.sig_open_settings.connect(open_settings_dialog)

    theme = get_theme(app_settings.get("theme", "dark"))
    tray = QSystemTrayIcon(create_app_icon(theme["accent"]), app)
    tray.setToolTip(f"VoiceTyping [{app_settings.get('hotkey', 'f8').upper()}]")

    pending_update_url = None

    def _on_tray_message_signal(title: str, msg: str, icon_int: int, duration_ms: int):
        icon = QSystemTrayIcon.MessageIcon(icon_int)
        tray.showMessage(title, msg, icon, duration_ms)

    def _on_update_available_signal(latest_ver: str, target_url: str):
        nonlocal pending_update_url
        pending_update_url = target_url
        tray.showMessage(
            "Доступно обновление VoiceTyping",
            f"Вышла новая версия v{latest_ver}. Нажмите, чтобы открыть страницу загрузки.",
            QSystemTrayIcon.MessageIcon.Information,
            10000
        )

    bridge.sig_tray_message.connect(_on_tray_message_signal)
    bridge.sig_update_available.connect(_on_update_available_signal)

    fams = get_font_families()
    tray_menu = QMenu()
    tray_menu.setStyleSheet(f"""
        QMenu {{
            background-color: #FFFFFF;
            color: #1A1A1A;
            border: 1px solid #E0E0E0;
            border-radius: 8px;
            padding: 5px;
            font-family: '{fams["body"]}', 'Segoe UI', sans-serif;
            font-size: 12px;
        }}
        QMenu::item {{
            padding: 7px 18px;
            border-radius: 5px;
        }}
        QMenu::item:selected {{
            background-color: #EFF4F9;
            color: #0067C0;
        }}
        QMenu::separator {{
            height: 1px;
            background: #EAEAEA;
            margin: 4px 8px;
        }}
    """)

    act_settings = QAction("Параметры...", app)
    act_settings.triggered.connect(open_settings_dialog)
    tray_menu.addAction(act_settings)

    act_info = QAction(f"Горячая клавиша: {app_settings.get('hotkey', 'f8').upper()}", app)
    act_info.setEnabled(False)
    tray_menu.addAction(act_info)

    tray_menu.addSeparator()

    act_update = QAction("Проверить обновления...", app)

    def _manual_update_check():
        def _worker():
            p_url = app_settings.get("proxy_url", "")
            res = check_github_update(current_version=config.APP_VERSION, proxy_url=p_url, force_refresh=True)
            if res.get("has_update"):
                url = res.get("download_url") or res.get("release_url")
                bridge.sig_update_available.emit(str(res.get("latest_version")), str(url))
            elif res.get("error"):
                bridge.sig_tray_message.emit(
                    "VoiceTyping",
                    f"Ошибка проверки: {res.get('error')}",
                    int(QSystemTrayIcon.MessageIcon.Warning.value),
                    4000
                )
            else:
                bridge.sig_tray_message.emit(
                    "VoiceTyping",
                    f"У вас установлена последняя версия (v{config.APP_VERSION}).",
                    int(QSystemTrayIcon.MessageIcon.Information.value),
                    4000
                )

        threading.Thread(target=_worker, daemon=True).start()

    act_update.triggered.connect(_manual_update_check)
    tray_menu.addAction(act_update)

    act_logs = QAction("Журнал работы (логи)...", app)
    act_logs.triggered.connect(open_logs_folder)
    tray_menu.addAction(act_logs)

    act_github = QAction("Репозиторий GitHub", app)
    act_github.triggered.connect(lambda: webbrowser.open("https://github.com/wesiks/VoiceTyping"))
    tray_menu.addAction(act_github)

    act_quit = QAction("Выход", app)
    act_quit.triggered.connect(app.quit)
    tray_menu.addAction(act_quit)

    tray.setContextMenu(tray_menu)
    tray.activated.connect(lambda reason: open_settings_dialog() if reason == QSystemTrayIcon.ActivationReason.DoubleClick else None)
    tray.show()

    def _on_tray_message_clicked():
        nonlocal pending_update_url
        if pending_update_url:
            open_release_page(pending_update_url)
            pending_update_url = None

    tray.messageClicked.connect(_on_tray_message_clicked)

    current_hk = app_settings.get("hotkey", "f8").upper()
    tray.showMessage(
        "VoiceTyping готов к работе",
        f"Зажмите клавишу {current_hk} в любой программе для ввода текста.",
        QSystemTrayIcon.MessageIcon.Information,
        3500
    )

    stt_mode = app_settings.get("stt_mode", "auto")
    need_vosk = (app_settings.get("stream_preview", True) or stt_mode in ("auto", "vosk"))
    if need_vosk:
        stream_recognizer = StreamRecognizer(sample_rate=config.SAMPLE_RATE, lang=app_settings.get("language", "ru"), auto_load=False)
        QTimer.singleShot(1500, stream_recognizer.preload_async)

    if stt_mode in ("auto", "local_fast"):
        fw_size = app_settings.get("whisper_model_size", "small")
        logger.info("Предзагрузка модели Faster-Whisper '%s' в фоне...", fw_size)
        QTimer.singleShot(3000, lambda: faster_whisper_engine.preload_async(fw_size))

    idle_timer = QTimer()
    idle_timer.setInterval(35000)

    def _on_idle_tick():
        trim_process_memory()
        if stream_recognizer and app_settings.get("stream_preview", True):
            stream_recognizer.check_idle_unload(idle_seconds=300)

    idle_timer.timeout.connect(_on_idle_tick)
    idle_timer.start()

    def _check_startup_updates():
        if not app_settings.get("check_updates", True):
            return
        p_url = app_settings.get("proxy_url", "")
        res = check_github_update(current_version=config.APP_VERSION, proxy_url=p_url)
        if res.get("has_update"):
            url = res.get("download_url") or res.get("release_url")
            bridge.sig_update_available.emit(str(res.get("latest_version")), str(url))

    QTimer.singleShot(4500, lambda: threading.Thread(target=_check_startup_updates, daemon=True).start())

    try:
        listener_kwargs = {"on_press": on_press, "on_release": on_release}
        if sys.platform == "win32":
            listener_kwargs["win32_event_filter"] = _win32_event_filter
        keyboard_listener = keyboard.Listener(**listener_kwargs)
        keyboard_listener.daemon = True
        keyboard_listener.start()
        logger.info("Служба перехвата клавиатуры (pynput) успешно запущена.")
    except Exception as e:
        logger.error("Ошибка запуска перехвата клавиатуры: %s", e)

    if not app_settings.get("minimize_to_tray", True):
        open_settings_dialog()
    elif not app_settings.get("groq_api_key", "").strip() and not config.GROQ_API_KEY:
        if stt_mode == "groq":
            open_settings_dialog()

    sys.exit(app.exec())
