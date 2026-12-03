import os
import sys
import shutil
import threading
from pathlib import Path
from urllib.parse import urlparse
import requests
import webbrowser
import sounddevice as sd
import numpy as np

from PyQt6.QtWidgets import (
    QDialog, QWidget, QVBoxLayout, QHBoxLayout, QGridLayout, QLabel, QLineEdit,
    QPushButton, QComboBox, QCheckBox, QFrame, QStackedWidget,
    QSlider, QApplication, QScrollArea, QSizePolicy, QGraphicsOpacityEffect
)
from PyQt6.QtCore import (
    Qt, QObject, pyqtSignal, pyqtProperty, QTimer, QPoint, QRectF,
    QPropertyAnimation, QParallelAnimationGroup, QEasingCurve
)
from PyQt6.QtGui import (
    QPainter, QColor, QBrush, QPen, QPainterPath,
    QIcon, QLinearGradient
)

from app_settings import load_settings, save_settings, set_windows_autostart
from config import APP_VERSION
from updater import check_github_update, open_release_page
from font_loader import get_title_font, get_subtitle_font, get_body_font, get_mono_font
from legal_dialog import LegalDocsDialog
from app_logger import open_logs_folder, get_logger
import faster_whisper_engine

logger = get_logger("VoiceTyping.SettingsUI")

def get_app_icon_path() -> "Path | None":
    candidates = [
        Path(__file__).resolve().parent / "app.ico",
        Path(__file__).resolve().parent.parent / "app.ico",
        Path(sys.executable).resolve().parent / "app.ico",
        Path(sys.executable).resolve().parent / "_internal" / "app.ico",
    ]
    if hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / "app.ico")
    for p in candidates:
        if p.exists():
            return p
    return None

def get_app_icon() -> QIcon:
    p = get_app_icon_path()
    if p and p.exists():
        ico = QIcon(str(p))
        if not ico.isNull():
            return ico
    from tray_icon import create_app_icon
    return create_app_icon("#0067C0")

class MicLevelMonitor(QObject):
    level_changed = pyqtSignal(float)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._stream = None
        self._is_running = False
        self._lock = threading.Lock()

    def _close_stream_safe(self, stream):
        if stream is not None:
            try:
                stream.stop()
                stream.close()
            except Exception:
                pass

    def start(self, device_idx=None):
        self.stop()
        with self._lock:
            self._is_running = True

        def _audio_cb(indata, frames, time_info, status):
            if not self._is_running:
                return
            try:
                float_data = indata.astype(np.float32) / 32768.0
                rms = float(np.sqrt(np.mean(float_data ** 2)))
                scaled = min(1.0, rms * 14.0)
                level = float(np.power(scaled, 0.75))
                self.level_changed.emit(level)
            except Exception:
                pass

        new_stream = None
        try:
            new_stream = sd.InputStream(
                samplerate=16000,
                channels=1,
                dtype="int16",
                blocksize=1200,
                device=device_idx,
                callback=_audio_cb,
            )
            new_stream.start()
        except Exception:
            self._close_stream_safe(new_stream)
            new_stream = None

        with self._lock:
            if new_stream is not None and self._is_running:
                self._stream = new_stream
            else:
                self._is_running = False
                self._stream = None
                self._close_stream_safe(new_stream)

    def stop(self):
        with self._lock:
            self._is_running = False
            stream = self._stream
            self._stream = None
        self._close_stream_safe(stream)
        self.level_changed.emit(0.0)

def get_audio_input_devices():
    inputs = []
    try:
        devices = sd.query_devices()
        for idx, dev in enumerate(devices):
            if dev.get("max_input_channels", 0) > 0:
                name = dev.get("name", f"Микрофон {idx}")
                inputs.append((idx, name))
    except Exception:
        pass
    return inputs

def _get_model_cache_dirs() -> list[Path]:
    dirs = [faster_whisper_engine.get_models_dir()]
    local_appdata = os.environ.get("LOCALAPPDATA", "")
    if local_appdata:
        dirs.append(Path(local_appdata) / "vosk")
    dirs.append(Path.home() / ".cache" / "vosk")
    return dirs

def get_cache_size_mb() -> float:
    total = 0
    seen = set()
    for d in _get_model_cache_dirs():
        try:
            resolved = d.resolve()
            if resolved in seen or not d.exists():
                continue
            seen.add(resolved)
            for p in d.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        except Exception:
            pass
    return round(total / (1024 * 1024), 1)

def clear_cache_dir() -> bool:
    try:
        faster_whisper_engine.unload_model()
        for d in _get_model_cache_dirs():
            if not d.exists():
                continue
            for p in d.iterdir():
                try:
                    if p.is_dir():
                        shutil.rmtree(p, ignore_errors=True)
                    else:
                        p.unlink(missing_ok=True)
                except Exception:
                    pass
        return True
    except Exception:
        return False

def _draw_fluent_icon(painter: QPainter, icon_type: str, cx: float, cy: float, color: QColor):
    painter.save()
    painter.setPen(QPen(color, 1.45, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
    painter.setBrush(Qt.BrushStyle.NoBrush)

    if icon_type == "mic":
        mw, mh = 5.4, 8.6
        painter.drawRoundedRect(QRectF(cx - mw / 2, cy - 7.0, mw, mh), mw / 2, mw / 2)
        p = QPainterPath()
        p.arcMoveTo(QRectF(cx - 5.0, cy - 4.4, 10.0, 8.6), 180)
        p.arcTo(QRectF(cx - 5.0, cy - 4.4, 10.0, 8.6), 180, -180)
        painter.drawPath(p)
        painter.drawLine(QPoint(int(cx), int(cy + 4.4)), QPoint(int(cx), int(cy + 7.2)))
        painter.drawLine(QPoint(int(cx - 3.2), int(cy + 7.2)), QPoint(int(cx + 3.2), int(cy + 7.2)))

    elif icon_type == "keyboard":
        kw, kh = 16.0, 10.5
        painter.drawRoundedRect(QRectF(cx - kw / 2, cy - kh / 2, kw, kh), 2.2, 2.2)
        for kx in (-4.5, -1.5, 1.5, 4.5):
            painter.drawPoint(QPoint(int(cx + kx), int(cy - 1.8)))
        painter.drawLine(QPoint(int(cx - 4.0), int(cy + 2.2)), QPoint(int(cx + 4.0), int(cy + 2.2)))

    elif icon_type == "sliders":
        for dy, kx in ((-4.0, -3.0), (0.0, 3.0), (4.0, -1.0)):
            painter.drawLine(QPoint(int(cx - 7.5), int(cy + dy)), QPoint(int(cx + 7.5), int(cy + dy)))
            painter.setBrush(QBrush(color))
            painter.drawEllipse(QRectF(cx + kx - 1.7, cy + dy - 1.7, 3.4, 3.4))
            painter.setBrush(Qt.BrushStyle.NoBrush)

    elif icon_type == "system":
        r_out = 6.5
        r_in = 2.6
        painter.drawEllipse(QRectF(cx - r_out, cy - r_out, r_out * 2, r_out * 2))
        painter.drawEllipse(QRectF(cx - r_in, cy - r_in, r_in * 2, r_in * 2))

    elif icon_type == "shield":
        p = QPainterPath()
        p.moveTo(cx, cy - 7.5)
        p.lineTo(cx + 6.5, cy - 4.8)
        p.lineTo(cx + 5.8, cy + 1.5)
        p.quadTo(cx + 4.0, cy + 6.2, cx, cy + 8.0)
        p.quadTo(cx - 4.0, cy + 6.2, cx - 5.8, cy + 1.5)
        p.lineTo(cx - 6.5, cy - 4.8)
        p.closeSubpath()
        painter.drawPath(p)

    elif icon_type == "globe":
        r = 7.0
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        painter.drawEllipse(QRectF(cx - 3.2, cy - r, 6.4, r * 2))
        painter.drawLine(QPoint(int(cx - r), int(cy)), QPoint(int(cx + r), int(cy)))

    elif icon_type == "palette":
        painter.drawEllipse(QRectF(cx - 7.0, cy - 7.0, 14.0, 14.0))
        painter.setBrush(QBrush(color))
        for dx, dy in ((-2.5, -2.5), (2.5, -2.0), (-2.5, 2.5), (2.2, 2.2)):
            painter.drawEllipse(QRectF(cx + dx - 1.1, cy + dy - 1.1, 2.2, 2.2))

    elif icon_type == "bell":
        p = QPainterPath()
        p.moveTo(cx - 5.5, cy + 3.0)
        p.lineTo(cx - 4.5, cy - 2.5)
        p.quadTo(cx, cy - 8.0, cx + 4.5, cy - 2.5)
        p.lineTo(cx + 5.5, cy + 3.0)
        p.closeSubpath()
        painter.drawPath(p)
        painter.drawLine(QPoint(int(cx - 1.5), int(cy + 5.5)), QPoint(int(cx + 1.5), int(cy + 5.5)))

    elif icon_type == "database":
        painter.drawEllipse(QRectF(cx - 6.0, cy - 6.8, 12.0, 4.2))
        painter.drawLine(QPoint(int(cx - 6.0), int(cy - 4.7)), QPoint(int(cx - 6.0), int(cy + 4.5)))
        painter.drawLine(QPoint(int(cx + 6.0), int(cy - 4.7)), QPoint(int(cx + 6.0), int(cy + 4.5)))
        p = QPainterPath()
        p.arcMoveTo(QRectF(cx - 6.0, cy + 2.4, 12.0, 4.2), 180)
        p.arcTo(QRectF(cx - 6.0, cy + 2.4, 12.0, 4.2), 180, 180)
        painter.drawPath(p)

    elif icon_type == "log":
        painter.drawRoundedRect(QRectF(cx - 5.5, cy - 7.0, 11.0, 14.0), 1.8, 1.8)
        painter.drawLine(QPoint(int(cx - 3.0), int(cy - 2.5)), QPoint(int(cx + 3.0), int(cy - 2.5)))
        painter.drawLine(QPoint(int(cx - 3.0), int(cy + 0.5)), QPoint(int(cx + 3.0), int(cy + 0.5)))
        painter.drawLine(QPoint(int(cx - 3.0), int(cy + 3.5)), QPoint(int(cx + 1.5), int(cy + 3.5)))

    elif icon_type == "info":
        r = 7.0
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))
        painter.drawPoint(QPoint(int(cx), int(cy - 3.0)))
        painter.drawLine(QPoint(int(cx), int(cy - 0.5)), QPoint(int(cx), int(cy + 3.8)))

    elif icon_type == "sparkles":
        painter.drawLine(QPoint(int(cx), int(cy - 7)), QPoint(int(cx), int(cy + 7)))
        painter.drawLine(QPoint(int(cx - 7), int(cy)), QPoint(int(cx + 7), int(cy)))
        painter.drawLine(QPoint(int(cx - 4), int(cy - 4)), QPoint(int(cx + 4), int(cy + 4)))
        painter.drawLine(QPoint(int(cx + 4), int(cy - 4)), QPoint(int(cx - 4), int(cy + 4)))

    painter.restore()

class FluentToggleSwitch(QCheckBox):

    def __init__(self, default_checked: bool = False, parent=None):
        super().__init__(parent)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedSize(44, 22)
        self._knob_pos = 1.0 if default_checked else 0.0
        self._anim = QPropertyAnimation(self, b"knob_pos", self)
        self._anim.setDuration(150)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self.setChecked(default_checked)
        self.toggled.connect(self._animate_toggle)

    @pyqtProperty(float)
    def knob_pos(self) -> float:
        return self._knob_pos

    @knob_pos.setter
    def knob_pos(self, val: float):
        self._knob_pos = val
        self.update()

    def setChecked(self, checked: bool):
        super().setChecked(checked)
        if not self.isVisible():
            self._anim.stop()
            self._knob_pos = 1.0 if checked else 0.0
            self.update()

    def _animate_toggle(self, checked: bool):
        self._anim.stop()
        self._anim.setStartValue(self._knob_pos)
        self._anim.setEndValue(1.0 if checked else 0.0)
        self._anim.start()

    def hitButton(self, pos):
        return self.rect().contains(pos)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        rect = QRectF(1, 1, self.width() - 2, self.height() - 2)
        radius = rect.height() / 2.0
        t = max(0.0, min(1.0, self._knob_pos))

        off_bg = QColor("#EAEAEA") if self.underMouse() else QColor("#F5F5F5")
        on_bg = QColor("#005FB8") if self.underMouse() else QColor("#0067C0")
        bg = QColor(
            int(off_bg.red() + (on_bg.red() - off_bg.red()) * t),
            int(off_bg.green() + (on_bg.green() - off_bg.green()) * t),
            int(off_bg.blue() + (on_bg.blue() - off_bg.blue()) * t),
        )

        if t > 0.5:
            painter.setPen(Qt.PenStyle.NoPen)
        else:
            painter.setPen(QPen(QColor("#757575"), 1.2))
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(rect, radius, radius)

        knob_d = 12.0 + (1.0 if self.underMouse() else 0.0)
        min_x = rect.left() + 4.0
        max_x = rect.right() - knob_d - 4.0
        knob_x = min_x + (max_x - min_x) * t
        knob_y = rect.center().y() - knob_d / 2.0

        knob_c = QColor(
            int(92 + (255 - 92) * t),
            int(92 + (255 - 92) * t),
            int(92 + (255 - 92) * t),
        )
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(knob_c))
        painter.drawEllipse(QRectF(knob_x, knob_y, knob_d, knob_d))

class FluentNavButton(QPushButton):

    def __init__(self, icon_type: str, text: str, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.button_text = text
        self.is_active = False
        self._compact = False
        self.setFixedHeight(38)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFont(get_body_font(10, demi_bold=False))
        self.setToolTip(text)

    def set_active(self, active: bool):
        self.is_active = active
        self.update()

    def set_compact(self, compact: bool):
        self._compact = compact
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = self.rect()
        pill = QRectF(4, 2, rect.width() - 8, rect.height() - 4)

        if self.is_active:
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#EAEAEA") if not self.underMouse() else QColor("#E4E4E4")))
            painter.drawRoundedRect(pill, 6.0, 6.0)

            ind_rect = QRectF(5, (rect.height() - 16) / 2.0, 3.2, 16.0)
            painter.setBrush(QBrush(QColor("#0067C0")))
            painter.drawRoundedRect(ind_rect, 1.6, 1.6)
        elif self.underMouse():
            painter.setPen(Qt.PenStyle.NoPen)
            painter.setBrush(QBrush(QColor("#E9E9E9")))
            painter.drawRoundedRect(pill, 6.0, 6.0)

        icon_color = QColor("#1A1A1A")
        icon_cx = rect.width() / 2.0 if self._compact else 24.0
        _draw_fluent_icon(painter, self.icon_type, icon_cx, rect.height() / 2.0, icon_color)

        if not self._compact:
            font = get_body_font(10, demi_bold=self.is_active)
            painter.setFont(font)
            painter.setPen(QColor("#1A1A1A"))
            text_rect = QRectF(42.0, 0, rect.width() - 48.0, rect.height())
            painter.drawText(
                text_rect,
                Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft,
                self.button_text,
            )

class FluentSettingCard(QFrame):

    def __init__(self, icon_type: str, title: str, subtitle: str, right_widget: QWidget = None, parent=None):
        super().__init__(parent)
        self.setObjectName("fluent_card")
        self.setStyleSheet("""
            QFrame#fluent_card {
                background-color: #FFFFFF;
                border: 1px solid #E5E5E5;
                border-radius: 6px;
            }
            QFrame#fluent_card:hover {
                border-color: #D8D8D8;
            }
        """)
        self.setMinimumHeight(64)

        lay = QHBoxLayout(self)
        lay.setContentsMargins(16, 12, 16, 12)
        lay.setSpacing(14)

        icon_lbl = _VectorIconBox(icon_type, self)
        lay.addWidget(icon_lbl)

        text_col = QVBoxLayout()
        text_col.setContentsMargins(0, 0, 0, 0)
        text_col.setSpacing(2)

        self.lbl_title = QLabel(title, self)
        self.lbl_title.setFont(get_body_font(10, demi_bold=True))
        self.lbl_title.setStyleSheet("color: #1A1A1A; border: none; background: transparent;")

        self.lbl_sub = QLabel(subtitle, self)
        self.lbl_sub.setFont(get_body_font(9))
        self.lbl_sub.setWordWrap(True)
        self.lbl_sub.setStyleSheet("color: #616161; border: none; background: transparent;")

        text_col.addWidget(self.lbl_title)
        text_col.addWidget(self.lbl_sub)
        lay.addLayout(text_col, stretch=1)

        if right_widget is not None:
            lay.addWidget(right_widget, alignment=Qt.AlignmentFlag.AlignVCenter)

class _VectorIconBox(QWidget):
    def __init__(self, icon_type: str, parent=None):
        super().__init__(parent)
        self.icon_type = icon_type
        self.setFixedSize(24, 24)
        self.setStyleSheet("background: transparent; border: none;")

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        _draw_fluent_icon(painter, self.icon_type, 12.0, 12.0, QColor("#222222"))

class FluentExpanderCard(QFrame):

    def __init__(self, icon_type: str, title: str, subtitle: str, expanded: bool = True, parent=None):
        super().__init__(parent)
        self.setObjectName("fluent_expander")
        self.setStyleSheet("""
            QFrame#fluent_expander {
                background-color: #FFFFFF;
                border: 1px solid #E5E5E5;
                border-radius: 6px;
            }
        """)
        self._expanded = expanded

        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(0)

        self.header_btn = QPushButton(self)
        self.header_btn.setCursor(Qt.CursorShape.PointingHandCursor)
        self.header_btn.setMinimumHeight(64)
        self.header_btn.setStyleSheet("""
            QPushButton {
                background: transparent;
                border: none;
                border-radius: 6px;
                text-align: left;
            }
            QPushButton:hover {
                background: #FAFAFA;
            }
        """)
        self.header_btn.clicked.connect(self.toggle)

        h_lay = QHBoxLayout(self.header_btn)
        h_lay.setContentsMargins(16, 12, 16, 12)
        h_lay.setSpacing(14)

        h_lay.addWidget(_VectorIconBox(icon_type, self.header_btn))

        t_col = QVBoxLayout()
        t_col.setContentsMargins(0, 0, 0, 0)
        t_col.setSpacing(2)

        lbl_t = QLabel(title, self.header_btn)
        lbl_t.setFont(get_body_font(10, demi_bold=True))
        lbl_t.setStyleSheet("color: #1A1A1A; border: none; background: transparent;")
        lbl_t.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        lbl_s = QLabel(subtitle, self.header_btn)
        lbl_s.setFont(get_body_font(9))
        lbl_s.setWordWrap(True)
        lbl_s.setStyleSheet("color: #616161; border: none; background: transparent;")
        lbl_s.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)

        t_col.addWidget(lbl_t)
        t_col.addWidget(lbl_s)
        h_lay.addLayout(t_col, stretch=1)

        self.lbl_chevron = QLabel("⌃" if expanded else "⌄", self.header_btn)
        self.lbl_chevron.setFont(get_body_font(11))
        self.lbl_chevron.setStyleSheet("color: #555555; border: none; background: transparent;")
        self.lbl_chevron.setAttribute(Qt.WidgetAttribute.WA_TransparentForMouseEvents, True)
        h_lay.addWidget(self.lbl_chevron)

        root.addWidget(self.header_btn)

        self.body_frame = QFrame(self)
        self.body_frame.setStyleSheet(
            "background-color: #FBFBFB; border-top: 1px solid #EFEFEF; "
            "border-bottom-left-radius: 6px; border-bottom-right-radius: 6px;"
        )
        self.body_layout = QVBoxLayout(self.body_frame)
        self.body_layout.setContentsMargins(18, 12, 18, 14)
        self.body_layout.setSpacing(10)
        self.body_frame.setVisible(expanded)
        if not expanded:
            self.body_frame.setMaximumHeight(0)

        self._height_anim = QPropertyAnimation(self.body_frame, b"maximumHeight", self)
        self._height_anim.setDuration(220)
        self._height_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._height_anim.finished.connect(self._on_expand_finished)

        root.addWidget(self.body_frame)

    def _on_expand_finished(self):
        if self._expanded:
            self.body_frame.setMaximumHeight(16777215)
        else:
            self.body_frame.setVisible(False)

    def toggle(self):
        self._expanded = not self._expanded
        self.lbl_chevron.setText("⌃" if self._expanded else "⌄")
        self._height_anim.stop()
        if self._expanded:
            self.body_frame.setVisible(True)
            self.body_frame.setMaximumHeight(16777215)
            target_h = max(1, self.body_frame.sizeHint().height())
            self.body_frame.setMaximumHeight(0)
            self._height_anim.setStartValue(0)
            self._height_anim.setEndValue(target_h)
        else:
            start_h = self.body_frame.height()
            self.body_frame.setMaximumHeight(start_h)
            self._height_anim.setStartValue(start_h)
            self._height_anim.setEndValue(0)
        self._height_anim.start()

    def add_row_widget(self, widget: QWidget):
        self.body_layout.addWidget(widget)

    def add_labeled_row(self, title: str, control: QWidget, subtitle: str = ""):
        row = QFrame(self.body_frame)
        row.setStyleSheet("background: transparent; border: none;")
        r_lay = QHBoxLayout(row)
        r_lay.setContentsMargins(0, 4, 0, 4)
        r_lay.setSpacing(12)

        col = QVBoxLayout()
        col.setContentsMargins(0, 0, 0, 0)
        col.setSpacing(1)
        lbl = QLabel(title, row)
        lbl.setFont(get_body_font(10))
        lbl.setStyleSheet("color: #1F1F1F; border: none;")
        col.addWidget(lbl)
        if subtitle:
            sub = QLabel(subtitle, row)
            sub.setFont(get_body_font(8))
            sub.setWordWrap(True)
            sub.setStyleSheet("color: #6B6B6B; border: none;")
            col.addWidget(sub)
        r_lay.addLayout(col, stretch=1)
        r_lay.addWidget(control, alignment=Qt.AlignmentFlag.AlignVCenter)
        self.body_layout.addWidget(row)

class FluentThemeCard(QPushButton):

    def __init__(self, theme_id: str, title: str, dot_color: str, is_active=False, parent=None):
        super().__init__(parent)
        self.theme_id = theme_id
        self.card_title = title
        self.dot_color = QColor(dot_color)
        self.is_active = is_active
        self.setFixedHeight(64)
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def set_active(self, active: bool):
        self.is_active = active
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = QRectF(self.rect()).adjusted(1, 1, -1, -1)
        if self.is_active:
            bg = QColor("#EFF6FC")
            border = QPen(QColor("#0067C0"), 1.8)
            text_c = QColor("#005FB8")
        else:
            bg = QColor("#FFFFFF") if not self.underMouse() else QColor("#F5F5F5")
            border = QPen(QColor("#E0E0E0") if not self.underMouse() else QColor("#C8C8C8"), 1.0)
            text_c = QColor("#2B2B2B")

        painter.setPen(border)
        painter.setBrush(QBrush(bg))
        painter.drawRoundedRect(rect, 6.0, 6.0)

        cx = rect.center().x()
        cy = rect.top() + 21.0
        r = 7.0
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(self.dot_color))
        painter.drawEllipse(QRectF(cx - r, cy - r, r * 2, r * 2))

        painter.setFont(get_body_font(9, demi_bold=self.is_active))
        painter.setPen(text_c)
        text_rect = QRectF(rect.left(), rect.top() + 34.0, rect.width(), 22.0)
        painter.drawText(text_rect, Qt.AlignmentFlag.AlignCenter, self.card_title)

class FluentComboBox(QComboBox):

    def paintEvent(self, event):
        super().paintEvent(event)
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.width() - 16.0
        cy = self.height() / 2.0
        painter.setPen(QPen(QColor("#5C5C5C"), 1.4, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        p = QPainterPath()
        p.moveTo(cx - 4.0, cy - 1.8)
        p.lineTo(cx, cy + 2.2)
        p.lineTo(cx + 4.0, cy - 1.8)
        painter.drawPath(p)

class SmoothMicMeter(QWidget):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(22)
        self._target_level = 0.0
        self._current_level = 0.0

        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._physics_step)

    def set_target_level(self, level: float):
        val = float(level)
        if val > 1.0:
            val = val / 100.0
        self._target_level = max(0.0, min(1.0, val))

    def _physics_step(self):
        if self._target_level > self._current_level:
            self._current_level += (self._target_level - self._current_level) * 0.25
        else:
            self._current_level += (self._target_level - self._current_level) * 0.08

        if abs(self._target_level - self._current_level) < 0.002 and self._target_level == 0.0:
            self._current_level = 0.0

        self.update()

    def showEvent(self, event):
        super().showEvent(event)
        self._timer.start()

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

        w = float(self.width())
        h = float(self.height())
        cy = h / 2.0

        active_ratio = min(1.0, self._current_level * 1.8)
        icon_c = QColor("#0067C0") if active_ratio > 0.08 else QColor("#6B6B6B")
        _draw_fluent_icon(painter, "mic", 10.0, cy, icon_c)

        bar_x = 26.0
        bar_w = max(20.0, w - bar_x - 4.0)
        bar_h = 6.0
        bar_y = cy - (bar_h / 2.0)
        bar_rect = QRectF(bar_x, bar_y, bar_w, bar_h)

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(QColor("#E6E6E6")))
        painter.drawRoundedRect(bar_rect, 3.0, 3.0)

        fill_w = max(0.0, min(bar_w, bar_w * self._current_level))
        if fill_w > 1.0:
            fill_rect = QRectF(bar_x, bar_y, fill_w, bar_h)
            grad = QLinearGradient(bar_rect.topLeft(), bar_rect.topRight())
            grad.setColorAt(0.0, QColor("#0067C0"))
            grad.setColorAt(1.0, QColor("#10B981"))
            painter.setBrush(QBrush(grad))
            painter.drawRoundedRect(fill_rect, 3.0, 3.0)

class VectorEyeButton(QPushButton):

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedSize(28, 28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setStyleSheet("background: transparent; border: none;")
        self.is_open = False

    def set_open(self, open_state: bool):
        self.is_open = open_state
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        cx = self.rect().center().x()
        cy = self.rect().center().y()
        c = QColor("#1A1A1A") if self.underMouse() else QColor("#666666")

        painter.setPen(QPen(c, 1.4, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        p = QPainterPath()
        p.moveTo(cx - 7.0, cy)
        p.quadTo(cx, cy - 4.8, cx + 7.0, cy)
        p.quadTo(cx, cy + 4.8, cx - 7.0, cy)
        painter.drawPath(p)

        painter.setBrush(QBrush(c))
        painter.drawEllipse(QRectF(cx - 1.8, cy - 1.8, 3.6, 3.6))

        if not self.is_open:
            painter.setBrush(Qt.BrushStyle.NoBrush)
            painter.drawLine(QPoint(int(cx - 5.5), int(cy + 4.5)), QPoint(int(cx + 5.5), int(cy - 4.5)))

class AppLogoWidget(QWidget):

    def __init__(self, size: int = 56, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        rect = QRectF(self.rect()).adjusted(2, 2, -2, -2)

        grad = QLinearGradient(rect.topLeft(), rect.bottomRight())
        grad.setColorAt(0.0, QColor("#0078D4"))
        grad.setColorAt(1.0, QColor("#005A9E"))
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QBrush(grad))
        painter.drawRoundedRect(rect, rect.width() * 0.24, rect.height() * 0.24)

        cx = rect.center().x()
        cy = rect.center().y()
        scale = rect.width() / 52.0
        painter.setPen(QPen(QColor("#FFFFFF"), 2.1 * scale, cap=Qt.PenCapStyle.RoundCap, join=Qt.PenJoinStyle.RoundJoin))
        painter.setBrush(Qt.BrushStyle.NoBrush)

        mw, mh = 8.0 * scale, 13.0 * scale
        painter.drawRoundedRect(QRectF(cx - mw / 2, cy - 9.5 * scale, mw, mh), mw / 2, mw / 2)
        p = QPainterPath()
        p.arcMoveTo(QRectF(cx - 7.5 * scale, cy - 5.5 * scale, 15.0 * scale, 13.0 * scale), 180)
        p.arcTo(QRectF(cx - 7.5 * scale, cy - 5.5 * scale, 15.0 * scale, 13.0 * scale), 180, -180)
        painter.drawPath(p)
        painter.drawLine(QPoint(int(cx), int(cy + 7.5 * scale)), QPoint(int(cx), int(cy + 11.5 * scale)))
        painter.drawLine(QPoint(int(cx - 4.5 * scale), int(cy + 11.5 * scale)), QPoint(int(cx + 4.5 * scale), int(cy + 11.5 * scale)))

class SettingsWindow(QDialog):
    theme_changed = pyqtSignal(str)
    settings_saved = pyqtSignal(dict)

    _COMBO_STYLE = """
        QComboBox {
            background-color: #FFFFFF;
            color: #1A1A1A;
            border: 1px solid #D1D1D1;
            border-bottom: 1.5px solid #8A8A8A;
            border-radius: 5px;
            padding: 0 28px 0 12px;
        }
        QComboBox:hover {
            background-color: #FAFAFA;
        }
        QComboBox::drop-down {
            border: none;
            width: 24px;
        }
        QComboBox QAbstractItemView {
            background-color: #FFFFFF;
            color: #1A1A1A;
            selection-background-color: #EFF4F9;
            selection-color: #0067C0;
            border: 1px solid #D6D6D6;
            border-radius: 6px;
            padding: 4px;
        }
    """

    _INPUT_STYLE = """
        QLineEdit {
            background-color: #FFFFFF;
            color: #1A1A1A;
            border: 1px solid #D1D1D1;
            border-bottom: 1.5px solid #8A8A8A;
            border-radius: 5px;
            padding: 0 10px;
        }
        QLineEdit:focus {
            border-color: #D1D1D1;
            border-bottom: 2px solid #0067C0;
        }
    """

    _SECONDARY_BTN_STYLE = """
        QPushButton {
            background-color: #FFFFFF;
            color: #1A1A1A;
            border: 1px solid #D1D1D1;
            border-bottom: 1.5px solid #BDBDBD;
            border-radius: 5px;
            padding: 0 28px 0 12px;
        }
        QPushButton:hover {
            background-color: #F6F6F6;
        }
        QPushButton:pressed {
            background-color: #EDEDED;
        }
    """

    _SCROLL_STYLE = """
        QScrollArea { background: transparent; border: none; }
        QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 2px; }
        QScrollBar::handle:vertical { background: #C8C8C8; border-radius: 3px; }
        QScrollBar::handle:vertical:hover { background: #A0A0A0; }
        QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
    """

    def __init__(self, parent=None):
        super().__init__(parent)

        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(880, 650)
        self.setWindowIcon(get_app_icon())

        self.settings = load_settings()
        self._pending_hotkey = self.settings.get("hotkey", "f8")
        self._pending_theme = self.settings.get("theme", "dark")
        self._pending_activation_mode = self.settings.get("activation_mode", "hold")
        self._drag_pos = None
        self._is_listening_hotkey = False
        self._nav_compact = False
        self.mic_monitor = MicLevelMonitor(self)

        self._init_ui()
        self._load_values()

        self.mic_monitor.level_changed.connect(self.mic_meter.set_target_level)
        self.cmb_mic.currentIndexChanged.connect(self._on_mic_device_changed)

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() <= 52:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()
            event.accept()

    def mouseMoveEvent(self, event):
        if self._drag_pos is not None and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)
            event.accept()

    def mouseReleaseEvent(self, event):
        self._drag_pos = None

    def showEvent(self, event):
        super().showEvent(event)
        self.setWindowOpacity(0.0)
        self._win_fade = QPropertyAnimation(self, b"windowOpacity", self)
        self._win_fade.setDuration(180)
        self._win_fade.setStartValue(0.0)
        self._win_fade.setEndValue(1.0)
        self._win_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._win_fade.start()
        if self.stack.currentIndex() == 0:
            self.mic_monitor.start(self.cmb_mic.currentData())
        if hasattr(self, "lbl_cache_info"):
            self.lbl_cache_info.setText(f"Локальные модели — {get_cache_size_mb()} МБ")

    def hideEvent(self, event):
        self.mic_monitor.stop()
        super().hideEvent(event)

    def closeEvent(self, event):
        self.mic_monitor.stop()
        super().closeEvent(event)

    def _on_mic_device_changed(self):
        if self.stack.currentIndex() == 0 and self.isVisible():
            self.mic_monitor.start(self.cmb_mic.currentData())

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        self.container = QFrame(self)
        self.container.setObjectName("fluent_shell")
        self.container.setStyleSheet(f"""
            QFrame#fluent_shell {{
                background-color: #F3F3F3;
                border: 1px solid #D4D4D4;
                border-radius: 10px;
                font-family: "{get_body_font().family()}";
            }}
        """)
        root_layout.addWidget(self.container)

        shell_layout = QVBoxLayout(self.container)
        shell_layout.setContentsMargins(0, 0, 0, 0)
        shell_layout.setSpacing(0)

        title_bar = QFrame(self.container)
        title_bar.setFixedHeight(44)
        title_bar.setStyleSheet("background: transparent; border: none;")
        tb_layout = QHBoxLayout(title_bar)
        tb_layout.setContentsMargins(16, 0, 10, 0)
        tb_layout.setSpacing(10)

        mini_logo = AppLogoWidget(20, title_bar)
        tb_layout.addWidget(mini_logo)

        title_lbl = QLabel("VoiceTyping", title_bar)
        title_lbl.setFont(get_body_font(10, demi_bold=True))
        title_lbl.setStyleSheet("color: #1A1A1A;")
        tb_layout.addWidget(title_lbl)

        ver_lbl = QLabel(f"v{APP_VERSION}", title_bar)
        ver_lbl.setFont(get_body_font(9))
        ver_lbl.setStyleSheet("color: #6B6B6B;")
        tb_layout.addWidget(ver_lbl)
        tb_layout.addStretch()

        btn_min = QPushButton("—", title_bar)
        btn_min.setFixedSize(38, 30)
        btn_min.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_min.setStyleSheet("""
            QPushButton {
                background: transparent; color: #333333; border: none;
                border-radius: 5px; font-size: 12px;
            }
            QPushButton:hover { background: #E5E5E5; }
        """)
        btn_min.clicked.connect(self.showMinimized)
        tb_layout.addWidget(btn_min)

        btn_close = QPushButton("✕", title_bar)
        btn_close.setFixedSize(38, 30)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("""
            QPushButton {
                background: transparent; color: #333333; border: none;
                border-radius: 5px; font-size: 12px;
            }
            QPushButton:hover { background: #C42B1C; color: #FFFFFF; }
        """)
        btn_close.clicked.connect(self.close)
        tb_layout.addWidget(btn_close)

        shell_layout.addWidget(title_bar)

        body = QFrame(self.container)
        body.setStyleSheet("background: transparent; border: none;")
        body_layout = QHBoxLayout(body)
        body_layout.setContentsMargins(0, 0, 0, 0)
        body_layout.setSpacing(0)

        self.sidebar = QFrame(body)
        self.sidebar.setFixedWidth(214)
        self.sidebar.setStyleSheet("background: transparent; border: none;")
        sb_layout = QVBoxLayout(self.sidebar)
        sb_layout.setContentsMargins(8, 2, 8, 12)
        sb_layout.setSpacing(3)

        self.btn_burger = QPushButton("≡", self.sidebar)
        self.btn_burger.setFixedSize(38, 34)
        self.btn_burger.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_burger.setStyleSheet("""
            QPushButton {
                background: transparent; color: #222222; border: none;
                border-radius: 6px; font-size: 18px;
            }
            QPushButton:hover { background: #E7E7E7; }
        """)
        self.btn_burger.clicked.connect(self._toggle_sidebar)
        sb_layout.addWidget(self.btn_burger, alignment=Qt.AlignmentFlag.AlignLeft)
        sb_layout.addSpacing(4)

        self.btn_tab_rec = FluentNavButton("mic", "Распознавание", self.sidebar)
        self.btn_tab_keys = FluentNavButton("keyboard", "Горячие клавиши", self.sidebar)
        self.btn_tab_text = FluentNavButton("sliders", "Текст и виджет", self.sidebar)
        self.btn_tab_sys = FluentNavButton("system", "Система", self.sidebar)
        self.btn_tab_about = FluentNavButton("info", "О приложении", self.sidebar)

        self.nav_buttons = [
            self.btn_tab_rec,
            self.btn_tab_keys,
            self.btn_tab_text,
            self.btn_tab_sys,
            self.btn_tab_about,
        ]

        for idx, btn in enumerate(self.nav_buttons[:4]):
            btn.clicked.connect(lambda checked=False, i=idx: self._switch_tab(i))
            sb_layout.addWidget(btn)

        sb_layout.addStretch()

        self.btn_nav_logs = FluentNavButton("log", "Журнал работы", self.sidebar)
        self.btn_nav_logs.clicked.connect(lambda checked=False: open_logs_folder())
        sb_layout.addWidget(self.btn_nav_logs)

        self.btn_tab_about.clicked.connect(lambda checked=False: self._switch_tab(4))
        sb_layout.addWidget(self.btn_tab_about)

        body_layout.addWidget(self.sidebar)

        content_pane = QFrame(body)
        content_pane.setObjectName("content_pane")
        content_pane.setStyleSheet("""
            QFrame#content_pane {
                background-color: #F9F9F9;
                border-top: 1px solid #E2E2E2;
                border-left: 1px solid #E2E2E2;
                border-top-left-radius: 8px;
                border-bottom-right-radius: 10px;
            }
        """)
        cp_layout = QVBoxLayout(content_pane)
        cp_layout.setContentsMargins(0, 0, 0, 0)
        cp_layout.setSpacing(0)

        self.stack = QStackedWidget(content_pane)
        self.stack.setStyleSheet("background: transparent; border: none;")
        self.stack.addWidget(self._create_recording_page())
        self.stack.addWidget(self._create_hotkeys_page())
        self.stack.addWidget(self._create_text_hud_page())
        self.stack.addWidget(self._create_system_page())
        self.stack.addWidget(self._create_about_page())
        cp_layout.addWidget(self.stack, stretch=1)

        footer = QFrame(content_pane)
        footer.setFixedHeight(54)
        footer.setStyleSheet(
            "background-color: #F4F4F4; border-top: 1px solid #E6E6E6; "
            "border-bottom-right-radius: 10px;"
        )
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(24, 0, 24, 0)

        self.lbl_status = QLabel("✓  Готово к настройке", footer)
        self.lbl_status.setFont(get_body_font(9))
        self.lbl_status.setStyleSheet("color: #0F7B0F; border: none;")
        f_layout.addWidget(self.lbl_status)
        f_layout.addStretch()

        self.btn_save = QPushButton("Сохранить", footer)
        self.btn_save.setFixedSize(128, 32)
        self.btn_save.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_save.setFont(get_body_font(10, demi_bold=True))
        self._btn_save_default_style = """
            QPushButton {
                background-color: #0067C0;
                color: #FFFFFF;
                border: none;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #1074CA;
            }
            QPushButton:pressed {
                background-color: #00549E;
            }
        """
        self.btn_save.setStyleSheet(self._btn_save_default_style)
        self.btn_save.clicked.connect(self._save_settings)
        f_layout.addWidget(self.btn_save)

        cp_layout.addWidget(footer)
        body_layout.addWidget(content_pane, stretch=1)

        shell_layout.addWidget(body, stretch=1)
        self._switch_tab(0)

    def _toggle_sidebar(self):
        self._nav_compact = not self._nav_compact
        start_w = self.sidebar.width()
        end_w = 56 if self._nav_compact else 214
        for btn in self.nav_buttons + [self.btn_nav_logs]:
            btn.set_compact(self._nav_compact)
        self._sb_anim_group = QParallelAnimationGroup(self)
        for prop in (b"minimumWidth", b"maximumWidth"):
            anim = QPropertyAnimation(self.sidebar, prop, self._sb_anim_group)
            anim.setDuration(200)
            anim.setStartValue(start_w)
            anim.setEndValue(end_w)
            anim.setEasingCurve(QEasingCurve.Type.OutCubic)
            self._sb_anim_group.addAnimation(anim)
        self._sb_anim_group.start()

    def _wrap_page(self, title: str, subtitle: str) -> tuple[QScrollArea, QVBoxLayout]:
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        scroll.setStyleSheet(self._SCROLL_STYLE)

        page = QWidget()
        page.setStyleSheet("background: transparent;")
        layout = QVBoxLayout(page)
        layout.setContentsMargins(24, 18, 24, 18)
        layout.setSpacing(8)

        lbl_h = QLabel(title, page)
        lbl_h.setFont(get_title_font(16, bold=True))
        lbl_h.setStyleSheet("color: #1A1A1A;")
        layout.addWidget(lbl_h)

        lbl_sub = QLabel(subtitle, page)
        lbl_sub.setFont(get_body_font(9))
        lbl_sub.setStyleSheet("color: #616161; margin-bottom: 6px;")
        layout.addWidget(lbl_sub)

        scroll.setWidget(page)
        return scroll, layout

    def _create_recording_page(self) -> QWidget:
        scroll, layout = self._wrap_page(
            "Распознавание речи",
            "Настройка локального и облачного STT-движка, микрофона и языка"
        )

        exp_engine = FluentExpanderCard(
            "sparkles",
            "Движок распознавания",
            "Выберите локальный Faster-Whisper, потоковый Vosk или облачный Groq API",
            expanded=True,
        )

        self.cmb_engine = FluentComboBox()
        self.cmb_engine.setFixedSize(320, 34)
        self.cmb_engine.setFont(get_body_font(9))
        self.cmb_engine.setStyleSheet(self._COMBO_STYLE)
        self.cmb_engine.addItem("Умный гибрид (Faster-Whisper + Vosk)", "auto")
        self.cmb_engine.addItem("Локальный Faster-Whisper (офлайн)", "local_fast")
        self.cmb_engine.addItem("Только Vosk (лёгкий стриминг)", "vosk")
        self.cmb_engine.addItem("Облачный Groq API (нужен ключ)", "groq")
        self.cmb_engine.currentIndexChanged.connect(self._on_engine_changed)
        exp_engine.add_labeled_row("Режим обработки", self.cmb_engine)

        self.whisper_widget = QFrame()
        self.whisper_widget.setStyleSheet("background: transparent; border: none;")
        ww_lay = QHBoxLayout(self.whisper_widget)
        ww_lay.setContentsMargins(0, 4, 0, 4)
        lbl_wm = QLabel("Размер модели Whisper", self.whisper_widget)
        lbl_wm.setFont(get_body_font(10))
        lbl_wm.setStyleSheet("color: #1F1F1F;")
        self.cmb_whisper_model = FluentComboBox(self.whisper_widget)
        self.cmb_whisper_model.setFixedSize(320, 34)
        self.cmb_whisper_model.setFont(get_body_font(9))
        self.cmb_whisper_model.setStyleSheet(self._COMBO_STYLE)
        self.cmb_whisper_model.addItem("Стандарт (480 МБ — баланс)", "small")
        self.cmb_whisper_model.addItem("Мини (75 МБ — быстрый)", "tiny")
        self.cmb_whisper_model.addItem("Базовый (145 МБ — средний)", "base")
        self.cmb_whisper_model.addItem("Продвинутый (1.5 ГБ — высокое качество)", "medium")
        self.cmb_whisper_model.addItem("Максимум (1.6 ГБ — лучшее качество)", "large-v3-turbo")
        ww_lay.addWidget(lbl_wm)
        ww_lay.addStretch()
        ww_lay.addWidget(self.cmb_whisper_model)
        exp_engine.add_row_widget(self.whisper_widget)

        self.groq_widget = QFrame()
        self.groq_widget.setStyleSheet("background: transparent; border: none;")
        gw_lay = QVBoxLayout(self.groq_widget)
        gw_lay.setContentsMargins(0, 4, 0, 4)
        gw_lay.setSpacing(8)

        api_row = QHBoxLayout()
        api_row.setSpacing(8)

        inp_frame = QFrame(self.groq_widget)
        inp_frame.setFixedHeight(34)
        inp_frame.setStyleSheet(
            "QFrame { background: #FFFFFF; border: 1px solid #D1D1D1; "
            "border-bottom: 1.5px solid #8A8A8A; border-radius: 5px; }"
        )
        if_lay = QHBoxLayout(inp_frame)
        if_lay.setContentsMargins(8, 0, 4, 0)
        if_lay.setSpacing(4)

        self.inp_api = QLineEdit(inp_frame)
        self.inp_api.setPlaceholderText("gsk_...")
        self.inp_api.setEchoMode(QLineEdit.EchoMode.Password)
        self.inp_api.setFont(get_body_font(9))
        self.inp_api.setStyleSheet("QLineEdit { background: transparent; color: #1A1A1A; border: none; }")
        if_lay.addWidget(self.inp_api)

        self.btn_eye = VectorEyeButton(inp_frame)
        self.btn_eye.clicked.connect(self._toggle_api_visibility)
        if_lay.addWidget(self.btn_eye)
        api_row.addWidget(inp_frame, stretch=1)

        self.btn_check_api = QPushButton("Проверить ключ", self.groq_widget)
        self.btn_check_api.setFixedSize(124, 34)
        self.btn_check_api.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_check_api.setFont(get_body_font(9, demi_bold=True))
        self.btn_check_api.setStyleSheet(self._SECONDARY_BTN_STYLE)
        self.btn_check_api.clicked.connect(self._check_api_key_async)
        api_row.addWidget(self.btn_check_api)
        gw_lay.addLayout(api_row)

        links_row = QHBoxLayout()
        lbl_api_link = QLabel(
            '<a href="https://console.groq.com/keys" style="color: #0067C0;">Получить ключ на console.groq.com ↗</a>',
            self.groq_widget,
        )
        lbl_api_link.setFont(get_body_font(9))
        lbl_api_link.setOpenExternalLinks(True)
        links_row.addWidget(lbl_api_link)
        links_row.addStretch()

        self.btn_toggle_network = QPushButton("Настройки прокси и сети ▾", self.groq_widget)
        self.btn_toggle_network.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_toggle_network.setFont(get_body_font(9))
        self.btn_toggle_network.setStyleSheet(
            "QPushButton { background: transparent; color: #5C5C5C; border: none; }"
            "QPushButton:hover { color: #0067C0; }"
        )
        self.btn_toggle_network.clicked.connect(self._toggle_network_frame)
        links_row.addWidget(self.btn_toggle_network)
        gw_lay.addLayout(links_row)

        self.frame_network = QFrame(self.groq_widget)
        self.frame_network.setStyleSheet(
            "background: #FFFFFF; border: 1px solid #E5E5E5; border-radius: 6px;"
        )
        fn_lay = QVBoxLayout(self.frame_network)
        fn_lay.setContentsMargins(12, 10, 12, 10)
        fn_lay.setSpacing(6)

        lbl_p = QLabel("Прокси (HTTP / SOCKS5):", self.frame_network)
        lbl_p.setFont(get_body_font(9))
        lbl_p.setStyleSheet("color: #555555; border: none;")
        fn_lay.addWidget(lbl_p)

        self.inp_proxy = QLineEdit(self.frame_network)
        self.inp_proxy.setPlaceholderText("http://127.0.0.1:10808 или socks5://...")
        self.inp_proxy.setFixedHeight(32)
        self.inp_proxy.setFont(get_body_font(9))
        self.inp_proxy.setStyleSheet(self._INPUT_STYLE)
        fn_lay.addWidget(self.inp_proxy)

        lbl_b = QLabel("Кастомный HTTPS Base URL (зеркало):", self.frame_network)
        lbl_b.setFont(get_body_font(9))
        lbl_b.setStyleSheet("color: #555555; border: none;")
        fn_lay.addWidget(lbl_b)

        self.inp_base_url = QLineEdit(self.frame_network)
        self.inp_base_url.setPlaceholderText("https://api.groq.com/openai/v1")
        self.inp_base_url.setFixedHeight(32)
        self.inp_base_url.setFont(get_body_font(9))
        self.inp_base_url.setStyleSheet(self._INPUT_STYLE)
        fn_lay.addWidget(self.inp_base_url)

        self.frame_network.hide()
        gw_lay.addWidget(self.frame_network)
        exp_engine.add_row_widget(self.groq_widget)

        self.lbl_api_hint = QLabel()
        self.lbl_api_hint.setFont(get_body_font(9))
        self.lbl_api_hint.setWordWrap(True)
        self.lbl_api_hint.hide()
        exp_engine.add_row_widget(self.lbl_api_hint)

        layout.addWidget(exp_engine)

        exp_mic = FluentExpanderCard(
            "mic",
            "Микрофон и уровень сигнала",
            "Выберите устройство записи и проверьте чувствительность",
            expanded=True,
        )
        self.cmb_mic = FluentComboBox()
        self.cmb_mic.setFixedSize(320, 34)
        self.cmb_mic.setFont(get_body_font(9))
        self.cmb_mic.setStyleSheet(self._COMBO_STYLE)
        self.cmb_mic.addItem("По умолчанию", None)
        for idx, dev_name in get_audio_input_devices():
            self.cmb_mic.addItem(dev_name, idx)
        exp_mic.add_labeled_row("Устройство ввода", self.cmb_mic)

        self.mic_meter = SmoothMicMeter()
        exp_mic.add_row_widget(self.mic_meter)
        layout.addWidget(exp_mic)

        self.cmb_lang = FluentComboBox()
        self.cmb_lang.setFixedSize(200, 34)
        self.cmb_lang.setFont(get_body_font(9))
        self.cmb_lang.setStyleSheet(self._COMBO_STYLE)
        self.cmb_lang.addItem("Авто", "auto")
        self.cmb_lang.addItem("Русский (ru)", "ru")
        self.cmb_lang.addItem("English (en)", "en")
        layout.addWidget(FluentSettingCard(
            "globe",
            "Язык распознавания",
            "Фиксированный язык повышает точность и скорость локальных моделей",
            self.cmb_lang,
        ))

        layout.addStretch()
        return scroll

    def _create_hotkeys_page(self) -> QWidget:
        scroll, layout = self._wrap_page(
            "Горячие клавиши",
            "Управление клавишей диктовки, режимом нажатия и перехватом ввода"
        )

        exp_hk = FluentExpanderCard(
            "keyboard",
            "Клавиша записи (Push-to-Talk)",
            "Назначьте удобную клавишу и выберите способ активации микрофона",
            expanded=True,
        )

        hk_controls = QWidget()
        hk_lay = QHBoxLayout(hk_controls)
        hk_lay.setContentsMargins(0, 0, 0, 0)
        hk_lay.setSpacing(8)

        self.lbl_current_key = QLabel("F8")
        self.lbl_current_key.setFixedSize(96, 32)
        self.lbl_current_key.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.lbl_current_key.setFont(get_mono_font(10, bold=True))
        self.lbl_current_key.setStyleSheet(
            "background: #FFFFFF; color: #1A1A1A; border: 1px solid #D1D1D1; border-radius: 5px;"
        )
        hk_lay.addWidget(self.lbl_current_key)

        self.btn_rebind = QPushButton("Переназначить")
        self.btn_rebind.setFixedHeight(32)
        self.btn_rebind.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_rebind.setFont(get_body_font(9, demi_bold=True))
        self.btn_rebind.setStyleSheet(self._SECONDARY_BTN_STYLE)
        self.btn_rebind.clicked.connect(self._start_listening_key)
        hk_lay.addWidget(self.btn_rebind)

        exp_hk.add_labeled_row(
            "Основная клавиша",
            hk_controls,
            "Поддерживаются F1–F12, Caps Lock, Scroll Lock, Pause, Insert, Alt_R, Ctrl_R и буквы"
        )

        seg_box = QFrame()
        seg_box.setFixedSize(260, 34)
        seg_box.setStyleSheet("background: #EFEFEF; border: 1px solid #DCDCDC; border-radius: 6px;")
        seg_lay = QHBoxLayout(seg_box)
        seg_lay.setContentsMargins(3, 3, 3, 3)
        seg_lay.setSpacing(3)

        self.btn_mode_hold = QPushButton("Удерживать", seg_box)
        self.btn_mode_toggle = QPushButton("Одно нажатие", seg_box)
        for b in (self.btn_mode_hold, self.btn_mode_toggle):
            b.setFixedHeight(26)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(get_body_font(9, demi_bold=True))
        self.btn_mode_hold.clicked.connect(lambda: self._set_activation_mode("hold"))
        self.btn_mode_toggle.clicked.connect(lambda: self._set_activation_mode("toggle"))
        seg_lay.addWidget(self.btn_mode_hold)
        seg_lay.addWidget(self.btn_mode_toggle)

        exp_hk.add_labeled_row(
            "Режим активации",
            seg_box,
            "Удерживание — пока клавиша нажата; одно нажатие — старт и стоп по клику"
        )
        layout.addWidget(exp_hk)

        self.cb_block_hotkey = FluentToggleSwitch(True)
        layout.addWidget(FluentSettingCard(
            "shield",
            "Блокировать клавишу в других приложениях",
            "Подавляет передачу нажатия выбранной клавиши в активное окно (например, Caps Lock или F8)",
            self.cb_block_hotkey,
        ))

        exp_extra = FluentExpanderCard(
            "info",
            "Дополнительные сочетания",
            "Системные комбинации управления VoiceTyping",
            expanded=False,
        )
        exp_extra.add_row_widget(self._create_hotkey_badge_row("Отменить текущую запись", "Esc"))
        exp_extra.add_row_widget(self._create_hotkey_badge_row("Открыть параметры", "Ctrl + Shift + V"))
        layout.addWidget(exp_extra)

        layout.addStretch()
        return scroll

    def _create_text_hud_page(self) -> QWidget:
        scroll, layout = self._wrap_page(
            "Текст и виджет",
            "Форматирование распознанной речи, потоковый предпросмотр и оформление HUD"
        )

        exp_txt = FluentExpanderCard(
            "sliders",
            "Обработка текста",
            "Автоматическая расстановка знаков препинания и форматирование",
            expanded=True,
        )
        self.cb_voice_punct = FluentToggleSwitch(True)
        exp_txt.add_labeled_row(
            "Голосовая пунктуация",
            self.cb_voice_punct,
            "Преобразует слова «точка», «запятая», «вопросительный знак», «с новой строки» и расставляет запятые перед союзами",
        )
        self.cb_trailing_space = FluentToggleSwitch(False)
        exp_txt.add_labeled_row(
            "Завершающий пробел",
            self.cb_trailing_space,
            "Добавляет пробел после вставленного текста для непрерывной диктовки",
        )
        layout.addWidget(exp_txt)

        self.cb_stream = FluentToggleSwitch(True)
        layout.addWidget(FluentSettingCard(
            "mic",
            "Потоковый предпросмотр (Vosk)",
            "Показывает живую расшифровку в HUD во время речи. Отключение снижает расход ОЗУ",
            self.cb_stream,
        ))

        exp_theme = FluentExpanderCard(
            "palette",
            "Оформление виджета (HUD)",
            "Цветовая палитра плавающего виджета и значка в системном трее",
            expanded=True,
        )
        theme_grid_w = QWidget()
        grid = QGridLayout(theme_grid_w)
        grid.setContentsMargins(0, 2, 0, 2)
        grid.setSpacing(8)

        theme_defs = [
            ("terracotta", "Terracotta", "#E2555F"),
            ("cyan", "Cyan", "#06B6D4"),
            ("emerald", "Emerald", "#10B981"),
            ("purple", "Violet", "#8B5CF6"),
            ("crimson", "Crimson", "#EF4444"),
            ("amber", "Amber", "#F59E0B"),
        ]
        self.theme_cards = []
        for idx, (tid, tname, tcolor) in enumerate(theme_defs):
            card = FluentThemeCard(tid, tname, tcolor, parent=theme_grid_w)
            card.clicked.connect(lambda checked=False, c_id=tid: self._select_theme_card(c_id))
            self.theme_cards.append(card)
            grid.addWidget(card, idx // 3, idx % 3)

        exp_theme.add_row_widget(theme_grid_w)
        layout.addWidget(exp_theme)

        layout.addStretch()
        return scroll

    def _create_system_page(self) -> QWidget:
        scroll, layout = self._wrap_page(
            "Система и память",
            "Звуковые сигналы, автозагрузка Windows, поведение окна и кэш моделей"
        )

        self.cb_sound = FluentToggleSwitch(True)
        layout.addWidget(FluentSettingCard(
            "bell",
            "Звуковые сигналы",
            "Мягкие гармонические сигналы начала, завершения и ошибки распознавания",
            self.cb_sound,
        ))

        self.cb_autostart = FluentToggleSwitch(False)
        layout.addWidget(FluentSettingCard(
            "system",
            "Автозапуск с Windows",
            "Автоматический запуск VoiceTyping при входе в систему",
            self.cb_autostart,
        ))

        self.cb_tray_close = FluentToggleSwitch(True)
        layout.addWidget(FluentSettingCard(
            "shield",
            "Сворачивать в трей при закрытии",
            "Оставлять программу работать в фоне после закрытия окна настроек",
            self.cb_tray_close,
        ))

        self.cb_updates = FluentToggleSwitch(True)
        layout.addWidget(FluentSettingCard(
            "globe",
            "Автоматическая проверка обновлений",
            "Проверять выход новых версий на GitHub при старте программы",
            self.cb_updates,
        ))

        cache_right = QWidget()
        cr_lay = QHBoxLayout(cache_right)
        cr_lay.setContentsMargins(0, 0, 0, 0)
        cr_lay.setSpacing(10)

        self.lbl_cache_info = QLabel(f"Локальные модели — {get_cache_size_mb()} МБ", cache_right)
        self.lbl_cache_info.setFont(get_body_font(9))
        self.lbl_cache_info.setStyleSheet("color: #5C5C5C;")
        cr_lay.addWidget(self.lbl_cache_info)

        btn_clear = QPushButton("Очистить", cache_right)
        btn_clear.setFixedSize(90, 30)
        btn_clear.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_clear.setFont(get_body_font(9, demi_bold=True))
        btn_clear.setStyleSheet(self._SECONDARY_BTN_STYLE)
        btn_clear.clicked.connect(self._clear_cache_clicked)
        cr_lay.addWidget(btn_clear)

        layout.addWidget(FluentSettingCard(
            "database",
            "Кэш распознавания (модели)",
            "Удаляет скачанные веса Faster-Whisper и Vosk, не затрагивая настройки и логи",
            cache_right,
        ))

        self.slider_vol = QSlider(Qt.Orientation.Horizontal)
        self.slider_vol.setRange(0, 100)
        self.slider_vol.setValue(50)
        self.slider_vol.hide()

        layout.addStretch()
        return scroll

    def _create_about_page(self) -> QWidget:
        scroll, layout = self._wrap_page(
            "О приложении",
            "Информация о версии, обновления и правовые документы"
        )

        hero = QFrame()
        hero.setObjectName("hero_card")
        hero.setStyleSheet(
            "QFrame#hero_card { background: #FFFFFF; border: 1px solid #E5E5E5; border-radius: 6px; }"
        )
        h_lay = QHBoxLayout(hero)
        h_lay.setContentsMargins(18, 16, 18, 16)
        h_lay.setSpacing(16)

        h_lay.addWidget(AppLogoWidget(52, hero))

        info_col = QVBoxLayout()
        info_col.setSpacing(2)
        t_lbl = QLabel(f"VoiceTyping v{APP_VERSION}", hero)
        t_lbl.setFont(get_title_font(13, bold=True))
        t_lbl.setStyleSheet("color: #1A1A1A; border: none;")
        s_lbl = QLabel("Голосовой ввод текста для Windows • Открытая лицензия MIT", hero)
        s_lbl.setFont(get_body_font(9))
        s_lbl.setStyleSheet("color: #616161; border: none;")
        info_col.addWidget(t_lbl)
        info_col.addWidget(s_lbl)
        h_lay.addLayout(info_col, stretch=1)
        layout.addWidget(hero)

        upd_right = QWidget()
        ur_lay = QHBoxLayout(upd_right)
        ur_lay.setContentsMargins(0, 0, 0, 0)
        ur_lay.setSpacing(10)

        self.lbl_card_upd_status = QLabel("", upd_right)
        self.lbl_card_upd_status.setFont(get_body_font(9))
        self.lbl_card_upd_status.setStyleSheet("color: #616161;")
        ur_lay.addWidget(self.lbl_card_upd_status)

        self.btn_chk_updates = QPushButton("Проверить", upd_right)
        self.btn_chk_updates.setFixedSize(96, 30)
        self.btn_chk_updates.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_chk_updates.setFont(get_body_font(9, demi_bold=True))
        self.btn_chk_updates.setStyleSheet(self._SECONDARY_BTN_STYLE)
        self.btn_chk_updates.clicked.connect(self._manual_check_updates)
        ur_lay.addWidget(self.btn_chk_updates)

        layout.addWidget(FluentSettingCard(
            "globe",
            "Проверка обновлений",
            "Сравнить установленную версию с последним релизом на GitHub",
            upd_right,
        ))

        exp_links = FluentExpanderCard(
            "info",
            "Правовая информация и ссылки",
            "Политика конфиденциальности, условия использования и обратная связь",
            expanded=True,
        )
        link_style = """
            QPushButton {
                background: transparent; color: #0067C0; border: none;
                text-align: left; padding: 3px 0;
            }
            QPushButton:hover { text-decoration: underline; color: #004E98; }
        """
        links = [
            ("Политика конфиденциальности", lambda: self._open_legal_docs(0)),
            ("Условия использования", lambda: self._open_legal_docs(1)),
            ("Журнал изменений (GitHub Releases)", lambda: webbrowser.open("https://github.com/wesiks/VoiceTyping/releases")),
            ("Сообщить о проблеме (GitHub Issues)", lambda: webbrowser.open("https://github.com/wesiks/VoiceTyping/issues")),
        ]
        for label, handler in links:
            btn = QPushButton(label)
            btn.setCursor(Qt.CursorShape.PointingHandCursor)
            btn.setFont(get_body_font(9))
            btn.setStyleSheet(link_style)
            btn.clicked.connect(lambda checked=False, h=handler: h())
            exp_links.add_row_widget(btn)

        layout.addWidget(exp_links)
        layout.addStretch()
        return scroll

    def _create_hotkey_badge_row(self, title: str, key_badge: str) -> QFrame:
        row = QFrame()
        row.setStyleSheet("background: transparent; border: none;")
        r_lay = QHBoxLayout(row)
        r_lay.setContentsMargins(0, 3, 0, 3)

        lbl_t = QLabel(title, row)
        lbl_t.setFont(get_body_font(10))
        lbl_t.setStyleSheet("color: #1F1F1F; border: none;")
        r_lay.addWidget(lbl_t)
        r_lay.addStretch()

        lbl_b = QLabel(key_badge, row)
        lbl_b.setFont(get_mono_font(9, bold=True))
        lbl_b.setStyleSheet(
            "background: #FFFFFF; color: #333333; border: 1px solid #D1D1D1; "
            "border-radius: 4px; padding: 3px 9px;"
        )
        r_lay.addWidget(lbl_b)
        return row

    def _switch_tab(self, index: int):
        changed = (self.stack.currentIndex() != index)
        for idx, btn in enumerate(self.nav_buttons):
            btn.set_active(idx == index)
        self.stack.setCurrentIndex(index)
        if changed and self.isVisible():
            page = self.stack.currentWidget()
            if page is not None:
                eff = QGraphicsOpacityEffect(page)
                page.setGraphicsEffect(eff)
                self._tab_fade = QPropertyAnimation(eff, b"opacity", self)
                self._tab_fade.setDuration(170)
                self._tab_fade.setStartValue(0.0)
                self._tab_fade.setEndValue(1.0)
                self._tab_fade.setEasingCurve(QEasingCurve.Type.OutCubic)
                self._tab_fade.finished.connect(lambda p=page: p.setGraphicsEffect(None))
                self._tab_fade.start()
        if index == 0 and self.isVisible():
            self.mic_monitor.start(self.cmb_mic.currentData())
        else:
            self.mic_monitor.stop()

    def _select_theme_card(self, theme_id: str):
        self._pending_theme = theme_id
        for c in self.theme_cards:
            c.set_active(c.theme_id == theme_id)
        self.theme_changed.emit(theme_id)

    def _set_activation_mode(self, mode: str):
        self._pending_activation_mode = mode
        active_s = "background: #FFFFFF; color: #0067C0; border: 1px solid #D6D6D6; border-radius: 4px;"
        inactive_s = "background: transparent; color: #5C5C5C; border: none;"
        if mode == "hold":
            self.btn_mode_hold.setStyleSheet(active_s)
            self.btn_mode_toggle.setStyleSheet(inactive_s)
        else:
            self.btn_mode_hold.setStyleSheet(inactive_s)
            self.btn_mode_toggle.setStyleSheet(active_s)

    def _toggle_api_visibility(self):
        if self.inp_api.echoMode() == QLineEdit.EchoMode.Password:
            self.inp_api.setEchoMode(QLineEdit.EchoMode.Normal)
            self.btn_eye.set_open(True)
        else:
            self.inp_api.setEchoMode(QLineEdit.EchoMode.Password)
            self.btn_eye.set_open(False)

    def _open_legal_docs(self, initial_tab: int = 0):
        dlg = LegalDocsDialog(initial_tab=initial_tab, parent=self)
        dlg.exec()

    def _toggle_network_frame(self):
        visible = not self.frame_network.isVisible()
        self.frame_network.setVisible(visible)
        self.btn_toggle_network.setText(
            "Настройки прокси и сети ▴" if visible else "Настройки прокси и сети ▾"
        )

    def _on_engine_changed(self):
        mode = self.cmb_engine.currentData()
        self.whisper_widget.setVisible(mode in ("auto", "local_fast"))
        self.groq_widget.setVisible(mode == "groq")

        if mode == "vosk":
            self.lbl_api_hint.setText("Режим «Только Vosk»: интернет и API-ключ не требуются, минимальное потребление памяти.")
            self.lbl_api_hint.setStyleSheet(
                "color: #0F7B0F; background: #DFF6DD; border: 1px solid #BCE5B8; border-radius: 5px; padding: 8px 10px;"
            )
            self.lbl_api_hint.show()
        elif mode == "local_fast":
            self.lbl_api_hint.setText("Локальный Faster-Whisper: высокое качество пунктуации и речи полностью офлайн, без API-ключа.")
            self.lbl_api_hint.setStyleSheet(
                "color: #005A9E; background: #EFF6FC; border: 1px solid #CFE4F7; border-radius: 5px; padding: 8px 10px;"
            )
            self.lbl_api_hint.show()
        elif mode == "auto":
            self.lbl_api_hint.setText("Умный гибрид: живой предпросмотр через Vosk + точная финальная обработка Faster-Whisper локально.")
            self.lbl_api_hint.setStyleSheet(
                "color: #0F7B0F; background: #DFF6DD; border: 1px solid #BCE5B8; border-radius: 5px; padding: 8px 10px;"
            )
            self.lbl_api_hint.show()
        else:
            self.lbl_api_hint.hide()

    def _check_api_key_async(self):
        key = self.inp_api.text().strip()
        if not key:
            self.btn_check_api.setText("Введите ключ")
            return

        proxy_val = self.inp_proxy.text().strip()
        base_val = self.inp_base_url.text().strip()

        if base_val:
            parsed = urlparse(base_val)
            host = (parsed.hostname or "").lower()
            if parsed.scheme not in ("https", "http") or (
                parsed.scheme == "http" and host not in ("localhost", "127.0.0.1", "::1")
            ):
                self.lbl_api_hint.setText("Base URL должен использовать HTTPS (или http://localhost).")
                self.lbl_api_hint.setStyleSheet(
                    "color: #C42B1C; background: #FDE7E9; border: 1px solid #F4BFC3; border-radius: 5px; padding: 8px 10px;"
                )
                self.lbl_api_hint.show()
                return

        self.btn_check_api.setText("Проверка...")
        self.btn_check_api.setEnabled(False)
        self.lbl_api_hint.hide()

        def _worker():
            status_ok = False
            is_403 = False
            msg = ""
            proxies = {"http": proxy_val, "https": proxy_val} if proxy_val else None
            if base_val:
                clean_b = base_val.rstrip("/")
                if clean_b.endswith("/audio/transcriptions"):
                    clean_b = clean_b[: -len("/audio/transcriptions")]
                check_url = f"{clean_b}/models"
            else:
                check_url = "https://api.groq.com/openai/v1/models"

            try:
                r = requests.get(
                    check_url,
                    headers={
                        "Authorization": f"Bearer {key}",
                        "User-Agent": f"VoiceTyping/{APP_VERSION}",
                    },
                    proxies=proxies,
                    timeout=(2.0, 3.0),
                )
                if r.status_code == 200:
                    status_ok = True
                elif r.status_code == 401:
                    msg = "Неверный ключ"
                elif r.status_code == 403:
                    is_403 = True
                    msg = "Блок РФ (403)"
                else:
                    msg = f"Код {r.status_code}"
            except requests.exceptions.Timeout:
                msg = "Таймаут сети"
            except Exception:
                msg = "Ошибка связи"

            def _done():
                self.btn_check_api.setEnabled(True)
                if status_ok:
                    self.btn_check_api.setText("Ключ валиден ✓")
                    self.btn_check_api.setStyleSheet(
                        "background: #DFF6DD; color: #0F7B0F; border: 1px solid #BCE5B8; border-radius: 5px;"
                    )
                    self.lbl_api_hint.hide()
                else:
                    self.btn_check_api.setText(msg or "Ошибка")
                    self.btn_check_api.setStyleSheet(
                        "background: #FDE7E9; color: #C42B1C; border: 1px solid #F4BFC3; border-radius: 5px;"
                    )
                    if is_403:
                        self.lbl_api_hint.setText(
                            "Доступ к Groq ограничен для вашего региона (403). Укажите прокси ниже, включите VPN или выберите локальный режим."
                        )
                        self.lbl_api_hint.setStyleSheet(
                            "color: #C42B1C; background: #FDE7E9; border: 1px solid #F4BFC3; border-radius: 5px; padding: 8px 10px;"
                        )
                        self.lbl_api_hint.show()
                        if not self.frame_network.isVisible():
                            self._toggle_network_frame()
                    elif "Таймаут" in msg or "Ошибка" in msg:
                        self.lbl_api_hint.setText(
                            "Не удалось связаться с сервером. Проверьте интернет, прокси или выберите локальный режим."
                        )
                        self.lbl_api_hint.setStyleSheet(
                            "color: #C42B1C; background: #FDE7E9; border: 1px solid #F4BFC3; border-radius: 5px; padding: 8px 10px;"
                        )
                        self.lbl_api_hint.show()

            self._api_check_result_done = _done
            from PyQt6.QtCore import QMetaObject, Qt as QtCoreQt
            QMetaObject.invokeMethod(self, "_on_api_check_done", QtCoreQt.ConnectionType.QueuedConnection)

        threading.Thread(target=_worker, daemon=True).start()

    def _on_api_check_done(self):
        if getattr(self, "_api_check_result_done", None):
            self._api_check_result_done()

    def _on_update_check_done(self):
        if getattr(self, "_update_check_result_done", None):
            self._update_check_result_done()

    def _start_listening_key(self):
        self._is_listening_hotkey = True
        self.lbl_current_key.setText("Нажмите...")
        self.lbl_current_key.setStyleSheet(
            "background: #EFF6FC; color: #0067C0; border: 1.5px solid #0067C0; border-radius: 5px;"
        )

    def _restore_hotkey_label(self):
        self.lbl_current_key.setText(self._pending_hotkey.upper())
        self.lbl_current_key.setStyleSheet(
            "background: #FFFFFF; color: #1A1A1A; border: 1px solid #D1D1D1; border-radius: 5px;"
        )

    def keyPressEvent(self, event):
        if self._is_listening_hotkey:
            key = event.key()
            if key == Qt.Key.Key_Escape:
                self._is_listening_hotkey = False
                self._restore_hotkey_label()
                return

            key_map = {
                Qt.Key.Key_F1: "F1", Qt.Key.Key_F2: "F2", Qt.Key.Key_F3: "F3",
                Qt.Key.Key_F4: "F4", Qt.Key.Key_F5: "F5", Qt.Key.Key_F6: "F6",
                Qt.Key.Key_F7: "F7", Qt.Key.Key_F8: "F8", Qt.Key.Key_F9: "F9",
                Qt.Key.Key_F10: "F10", Qt.Key.Key_F11: "F11", Qt.Key.Key_F12: "F12",
                Qt.Key.Key_CapsLock: "Caps_Lock", Qt.Key.Key_ScrollLock: "Scroll_Lock",
                Qt.Key.Key_Pause: "Pause", Qt.Key.Key_Insert: "Insert",
            }
            res_key = key_map.get(key)
            if not res_key:
                nvk = event.nativeVirtualKey()
                if nvk == 0xA5:
                    res_key = "Alt_R"
                elif nvk == 0xA3:
                    res_key = "Ctrl_R"
                elif (65 <= nvk <= 90) or (48 <= nvk <= 57):
                    res_key = chr(nvk)
                elif event.text() and event.text().isascii() and event.text().isprintable():
                    res_key = event.text().upper()

            if res_key:
                self._pending_hotkey = res_key.lower()
                self._is_listening_hotkey = False
                self._restore_hotkey_label()
            return
        super().keyPressEvent(event)

    def _clear_cache_clicked(self):
        clear_cache_dir()
        sz = get_cache_size_mb()
        self.lbl_cache_info.setText(f"Локальные модели — {sz} МБ")
        self.lbl_status.setText("✓  Кэш моделей очищен")
        self.lbl_status.setStyleSheet("color: #0F7B0F; border: none;")

    def _manual_check_updates(self):
        self.btn_chk_updates.setEnabled(False)
        self.btn_chk_updates.setText("Проверка...")
        self.lbl_card_upd_status.setText("Соединение...")
        self.lbl_card_upd_status.setStyleSheet("color: #616161;")
        self.lbl_status.setText("Проверка обновлений...")
        self.lbl_status.setStyleSheet("color: #616161; border: none;")

        proxy_val = self.inp_proxy.text().strip()

        def _worker():
            res = check_github_update(current_version=APP_VERSION, proxy_url=proxy_val, force_refresh=True)

            def _done():
                self.btn_chk_updates.setEnabled(True)
                self.btn_chk_updates.setText("Проверить")
                if res.get("has_update"):
                    latest = res.get("latest_version")
                    self.lbl_card_upd_status.setText(f"Доступна v{latest}")
                    self.lbl_card_upd_status.setStyleSheet("color: #0067C0;")
                    self.lbl_status.setText(f"Доступно обновление: v{latest}")
                    self.lbl_status.setStyleSheet("color: #0067C0; border: none;")
                    url = res.get("download_url") or res.get("release_url")
                    open_release_page(url)
                elif res.get("error"):
                    err_msg = str(res.get("error"))
                    self.lbl_card_upd_status.setText("Ошибка сети")
                    self.lbl_card_upd_status.setStyleSheet("color: #C42B1C;")
                    self.lbl_status.setText(f"Ошибка: {err_msg}")
                    self.lbl_status.setStyleSheet("color: #C42B1C; border: none;")
                else:
                    self.lbl_card_upd_status.setText("Актуально ✓")
                    self.lbl_card_upd_status.setStyleSheet("color: #0F7B0F;")
                    self.lbl_status.setText("✓  Установлена последняя версия")
                    self.lbl_status.setStyleSheet("color: #0F7B0F; border: none;")

            self._update_check_result_done = _done
            from PyQt6.QtCore import QMetaObject, Qt as QtCoreQt
            QMetaObject.invokeMethod(self, "_on_update_check_done", QtCoreQt.ConnectionType.QueuedConnection)

        threading.Thread(target=_worker, daemon=True).start()

    def _load_values(self):
        s = self.settings
        self.inp_api.setText(s.get("groq_api_key", ""))
        self._pending_hotkey = s.get("hotkey", "f8")
        self._restore_hotkey_label()

        stt_mode = s.get("stt_mode", "auto")
        idx_e = self.cmb_engine.findData(stt_mode)
        if idx_e != -1:
            self.cmb_engine.setCurrentIndex(idx_e)

        whisper_size = s.get("whisper_model_size", "small")
        idx_wm = self.cmb_whisper_model.findData(whisper_size)
        if idx_wm != -1:
            self.cmb_whisper_model.setCurrentIndex(idx_wm)

        self._on_engine_changed()

        self.inp_proxy.setText(s.get("proxy_url", ""))
        self.inp_base_url.setText(s.get("api_base_url", ""))

        self._set_activation_mode(s.get("activation_mode", "hold"))

        current_theme = s.get("theme", "terracotta")
        legacy_map = {"dark": "emerald", "light": "cyan", "minimal": "amber"}
        current_theme = legacy_map.get(current_theme, current_theme)
        self._pending_theme = current_theme
        for c in self.theme_cards:
            c.set_active(c.theme_id == current_theme)

        self.cb_sound.setChecked(s.get("sound_enabled", True))
        vol = int(float(s.get("sound_volume", 0.5)) * 100)
        self.slider_vol.setValue(vol)

        self.cb_autostart.setChecked(s.get("autostart", False))
        self.cb_stream.setChecked(s.get("stream_preview", True))
        self.cb_updates.setChecked(s.get("check_updates", True))
        self.cb_tray_close.setChecked(s.get("minimize_to_tray", True))
        self.cb_voice_punct.setChecked(s.get("voice_punctuation", True))
        self.cb_trailing_space.setChecked(s.get("trailing_space", False))
        self.cb_block_hotkey.setChecked(s.get("block_hotkey", True))

        lang = s.get("language", "ru")
        idx = self.cmb_lang.findData(lang)
        if idx != -1:
            self.cmb_lang.setCurrentIndex(idx)

        dev_idx = s.get("audio_device", None)
        if dev_idx is not None:
            c_idx = self.cmb_mic.findData(dev_idx)
            if c_idx != -1:
                self.cmb_mic.setCurrentIndex(c_idx)

    def _save_settings(self, checked=False):
        self.settings["hotkey"] = self._pending_hotkey
        self.settings["theme"] = self._pending_theme
        self.settings["activation_mode"] = self._pending_activation_mode
        self.settings["stt_mode"] = self.cmb_engine.currentData() or "auto"
        self.settings["whisper_model_size"] = self.cmb_whisper_model.currentData() or "small"
        self.settings["groq_api_key"] = self.inp_api.text().strip()
        self.settings["proxy_url"] = self.inp_proxy.text().strip()
        self.settings["api_base_url"] = self.inp_base_url.text().strip()
        self.settings["sound_enabled"] = self.cb_sound.isChecked()
        self.settings["sound_volume"] = round(self.slider_vol.value() / 100.0, 2)
        self.settings["autostart"] = self.cb_autostart.isChecked()
        self.settings["stream_preview"] = self.cb_stream.isChecked()
        self.settings["check_updates"] = self.cb_updates.isChecked()
        self.settings["minimize_to_tray"] = self.cb_tray_close.isChecked()
        self.settings["voice_punctuation"] = self.cb_voice_punct.isChecked()
        self.settings["trailing_space"] = self.cb_trailing_space.isChecked()
        self.settings["block_hotkey"] = self.cb_block_hotkey.isChecked()
        self.settings["language"] = self.cmb_lang.currentData() or "ru"
        self.settings["audio_device"] = self.cmb_mic.currentData()

        set_windows_autostart(self.settings["autostart"])
        save_settings(self.settings)
        self.settings_saved.emit(dict(self.settings))

        self.btn_save.setText("Сохранено ✓")
        self.btn_save.setStyleSheet(
            "QPushButton { background: #0F7B0F; color: #FFFFFF; border: none; border-radius: 5px; }"
        )
        self.lbl_status.setText("✓  Настройки сохранены")
        self.lbl_status.setStyleSheet("color: #0F7B0F; border: none;")

        QTimer.singleShot(2000, self._reset_save_button)

    def _reset_save_button(self):
        if hasattr(self, "btn_save") and hasattr(self, "_btn_save_default_style"):
            self.btn_save.setText("Сохранить")
            self.btn_save.setStyleSheet(self._btn_save_default_style)
        if hasattr(self, "lbl_status"):
            self.lbl_status.setText("✓  Готово к работе")
            self.lbl_status.setStyleSheet("color: #0F7B0F; border: none;")

    def _save_and_close(self):
        self._save_settings()
        self.close()
