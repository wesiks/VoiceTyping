import html
import re
import sys
import webbrowser
from pathlib import Path
from PyQt6.QtWidgets import (
    QDialog, QVBoxLayout, QHBoxLayout, QLabel, QPushButton,
    QFrame, QScrollArea, QWidget, QApplication
)
from PyQt6.QtCore import Qt, QTimer, QPropertyAnimation, QEasingCurve

from font_loader import get_body_font, get_title_font

DEFAULT_PRIVACY_TEXT = """<h2>Политика конфиденциальности VoiceTyping</h2>
<p style="color: #616161;"><i>Дата вступления в силу: 8 сентября 2026 г.</i></p>
<p>VoiceTyping уважает вашу конфиденциальность. Приложение разработано для Windows и ставит безопасность ваших данных на первое место.</p>

<h3 style="color: #0067C0;">1. Обработка звука и распознавание речи</h3>
<ul>
  <li><b>Режим «Только офлайн (Vosk) / Faster-Whisper»:</b> запись и перевод речи в текст происходят <b>100% локально на вашем ПК</b>. Звук не отправляется в сеть и не сохраняется на серверах.</li>
  <li><b>Режим «Облачный Groq API»:</b> аудио кратковременно передается по зашифрованному протоколу TLS напрямую в Groq API. Серверов-посредников разработчика нет.</li>
</ul>

<h3 style="color: #0067C0;">2. Буфер обмена и журнал</h3>
<p>Программа использует системный буфер Windows исключительно для быстрой вставки текста в целевое окно (с исключением из истории Win+V) и сразу восстанавливает предыдущий текстовый элемент. Приложение <b>не ведет историю ввода</b> и не записывает распознанный текст в логи.</p>

<h3 style="color: #0067C0;">3. Отсутствие телеметрии</h3>
<p>VoiceTyping не собирает личные данные, IP-адреса, пароли и не содержит сторонней рекламы или скрытой аналитики.</p>

<h3 style="color: #0067C0;">4. Открытый исходный код</h3>
<p>Код программы полностью открыт и доступен для независимой проверки: <a href="https://github.com/wesiks/VoiceTyping" style="color: #0067C0;">github.com/wesiks/VoiceTyping</a>.</p>
"""

DEFAULT_TERMS_TEXT = """<h2>Условия использования VoiceTyping</h2>
<p style="color: #616161;"><i>Дата вступления в силу: 8 сентября 2026 г.</i></p>

<h3 style="color: #0067C0;">1. Общие положения и лицензия</h3>
<p>VoiceTyping распространяется на условиях открытой международной лицензии <b>MIT</b>. Программа бесплатна для личного и коммерческого использования, не содержит скрытых платежей или платных подписок.</p>

<h3 style="color: #0067C0;">2. Права пользователя</h3>
<ul>
  <li>Свободная установка и запуск на любом количестве компьютеров под Windows;</li>
  <li>Свободная настройка всех параметров под свои задачи;</li>
  <li>Изучение исходного кода и создание собственных сборок.</li>
</ul>

<h3 style="color: #0067C0;">3. Ограничение ответственности</h3>
<p>Программа предоставляется по принципу <b>«КАК ЕСТЬ» («AS IS»)</b> без каких-либо явных или косвенных гарантий. Разработчик не несет ответственности за сбои сторонних сервисов (включая сторонние API) или возможные потери данных.</p>
"""

_LINK_RE = re.compile(r"\[([^\]]+)\]\((https://[^)\s]+)\)")
_BOLD_RE = re.compile(r"\*\*([^*]+)\*\*")
_ITALIC_RE = re.compile(r"(?<!\*)\*([^*]+)\*(?!\*)")
_CODE_RE = re.compile(r"`([^`]+)`")

def _format_inline_md(raw: str) -> str:
    escaped = html.escape(raw)
    escaped = _LINK_RE.sub(r'<a href="\2" style="color: #0067C0;">\1</a>', escaped)
    escaped = _BOLD_RE.sub(r"<b>\1</b>", escaped)
    escaped = _ITALIC_RE.sub(r"<i>\1</i>", escaped)
    escaped = _CODE_RE.sub(
        r'<code style="background: #EFEFEF; padding: 1px 4px; border-radius: 3px;">\1</code>',
        escaped,
    )
    return escaped

def _load_doc(filename: str, fallback_html: str) -> str:
    candidates = [
        Path(__file__).resolve().parent.parent / filename,
        Path(sys.executable).parent / filename,
        Path(sys.executable).parent / "_internal" / filename,
    ]
    if hasattr(sys, "_MEIPASS"):
        candidates.insert(0, Path(sys._MEIPASS) / filename)

    for p in candidates:
        if p.exists():
            try:
                content = p.read_text(encoding="utf-8")
                lines = []
                in_list = False
                for raw_line in content.splitlines():
                    stripped = raw_line.strip()
                    if stripped.startswith("- "):
                        if not in_list:
                            lines.append("<ul style='margin: 4px 0 8px 18px;'>")
                            in_list = True
                        lines.append(f"<li>{_format_inline_md(stripped[2:])}</li>")
                        continue
                    if in_list:
                        lines.append("</ul>")
                        in_list = False

                    if stripped.startswith("# "):
                        lines.append(f"<h2 style='color: #1A1A1A;'>{_format_inline_md(stripped[2:])}</h2>")
                    elif stripped.startswith("### "):
                        lines.append(f"<h3 style='color: #0067C0;'>{_format_inline_md(stripped[4:])}</h3>")
                    elif stripped.startswith("## "):
                        lines.append(f"<h3 style='color: #1A1A1A;'>{_format_inline_md(stripped[3:])}</h3>")
                    elif stripped == "---":
                        lines.append("<hr style='border: none; border-top: 1px solid #E5E5E5; margin: 12px 0;'>")
                    elif stripped:
                        lines.append(f"<p>{_format_inline_md(stripped)}</p>")
                if in_list:
                    lines.append("</ul>")
                return "".join(lines)
            except Exception:
                pass
    return fallback_html

class LegalDocsDialog(QDialog):
    def __init__(self, initial_tab: int = 0, parent=None):
        super().__init__(parent)
        self.setWindowFlags(Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setFixedSize(620, 540)
        self._drag_pos = None

        self._privacy_html = _load_doc("PRIVACY.md", DEFAULT_PRIVACY_TEXT)
        self._terms_html = _load_doc("TERMS.md", DEFAULT_TERMS_TEXT)
        self._current_tab = initial_tab

        self._init_ui()
        self._switch_doc(initial_tab)

    def _init_ui(self):
        root_layout = QVBoxLayout(self)
        root_layout.setContentsMargins(10, 10, 10, 10)

        self.container = QFrame(self)
        self.container.setObjectName("legal_container")
        self.container.setStyleSheet("""
            QFrame#legal_container {
                background-color: #F3F3F3;
                border: 1px solid #D6D6D6;
                border-radius: 10px;
            }
        """)
        root_layout.addWidget(self.container)

        c_layout = QVBoxLayout(self.container)
        c_layout.setContentsMargins(0, 0, 0, 0)
        c_layout.setSpacing(0)

        header = QFrame(self.container)
        header.setFixedHeight(46)
        header.setStyleSheet("background: transparent; border: none;")
        h_layout = QHBoxLayout(header)
        h_layout.setContentsMargins(18, 0, 12, 0)

        title = QLabel("Правовая информация", header)
        title.setFont(get_title_font(12, bold=True))
        title.setStyleSheet("color: #1A1A1A; border: none;")
        h_layout.addWidget(title)
        h_layout.addStretch()

        btn_close = QPushButton("✕", header)
        btn_close.setFixedSize(34, 28)
        btn_close.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close.setStyleSheet("""
            QPushButton {
                background: transparent;
                color: #444444;
                border: none;
                font-size: 13px;
                border-radius: 5px;
            }
            QPushButton:hover {
                background: #C42B1C;
                color: #FFFFFF;
            }
        """)
        btn_close.clicked.connect(self.close)
        h_layout.addWidget(btn_close)
        c_layout.addWidget(header)

        switch_bar = QFrame(self.container)
        switch_bar.setFixedHeight(46)
        switch_bar.setStyleSheet(
            "background-color: #F3F3F3; border-bottom: 1px solid #E2E2E2;"
        )
        sb_layout = QHBoxLayout(switch_bar)
        sb_layout.setContentsMargins(16, 4, 16, 8)
        sb_layout.setSpacing(8)

        self.btn_tab_privacy = QPushButton("Политика конфиденциальности", switch_bar)
        self.btn_tab_terms = QPushButton("Условия использования", switch_bar)

        for b in (self.btn_tab_privacy, self.btn_tab_terms):
            b.setFixedHeight(32)
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(get_body_font(9, demi_bold=True))

        self.btn_tab_privacy.clicked.connect(lambda: self._switch_doc(0))
        self.btn_tab_terms.clicked.connect(lambda: self._switch_doc(1))

        sb_layout.addWidget(self.btn_tab_privacy)
        sb_layout.addWidget(self.btn_tab_terms)
        sb_layout.addStretch()
        c_layout.addWidget(switch_bar)

        scroll = QScrollArea(self.container)
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.Shape.NoFrame)
        scroll.setStyleSheet("""
            QScrollArea { background: #F9F9F9; border: none; }
            QScrollBar:vertical { width: 6px; background: transparent; margin: 4px 2px; }
            QScrollBar::handle:vertical { background: #CCCCCC; border-radius: 3px; }
            QScrollBar::handle:vertical:hover { background: #A8A8A8; }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
        """)

        self.content_widget = QWidget()
        self.content_widget.setStyleSheet("background: #F9F9F9;")
        cw_layout = QVBoxLayout(self.content_widget)
        cw_layout.setContentsMargins(22, 16, 22, 16)

        self.lbl_doc = QLabel(self.content_widget)
        self.lbl_doc.setFont(get_body_font(10))
        self.lbl_doc.setStyleSheet("color: #242424; border: none; line-height: 1.5;")
        self.lbl_doc.setWordWrap(True)
        self.lbl_doc.setOpenExternalLinks(True)
        self.lbl_doc.setTextInteractionFlags(
            Qt.TextInteractionFlag.TextSelectableByMouse | Qt.TextInteractionFlag.LinksAccessibleByMouse
        )
        cw_layout.addWidget(self.lbl_doc)
        cw_layout.addStretch()

        scroll.setWidget(self.content_widget)
        c_layout.addWidget(scroll)

        footer = QFrame(self.container)
        footer.setFixedHeight(54)
        footer.setStyleSheet(
            "background-color: #F3F3F3; border-top: 1px solid #E2E2E2; "
            "border-bottom-left-radius: 10px; border-bottom-right-radius: 10px;"
        )
        f_layout = QHBoxLayout(footer)
        f_layout.setContentsMargins(18, 0, 18, 0)
        f_layout.setSpacing(10)

        sec_btn_style = """
            QPushButton {
                background-color: #FFFFFF;
                color: #1A1A1A;
                border: 1px solid #D6D6D6;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #F5F5F5;
                border-color: #C4C4C4;
            }
        """

        self.btn_copy = QPushButton("Скопировать текст", footer)
        self.btn_copy.setFixedSize(145, 32)
        self.btn_copy.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_copy.setFont(get_body_font(9))
        self.btn_copy.setStyleSheet(sec_btn_style)
        self.btn_copy.clicked.connect(self._copy_text)
        f_layout.addWidget(self.btn_copy)

        self.btn_web = QPushButton("Открыть на GitHub", footer)
        self.btn_web.setFixedSize(145, 32)
        self.btn_web.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_web.setFont(get_body_font(9))
        self.btn_web.setStyleSheet(sec_btn_style)
        self.btn_web.clicked.connect(self._open_web)
        f_layout.addWidget(self.btn_web)

        f_layout.addStretch()

        btn_close_dlg = QPushButton("Закрыть", footer)
        btn_close_dlg.setFixedSize(96, 32)
        btn_close_dlg.setCursor(Qt.CursorShape.PointingHandCursor)
        btn_close_dlg.setFont(get_body_font(9, demi_bold=True))
        btn_close_dlg.setStyleSheet("""
            QPushButton {
                background-color: #0067C0;
                color: #FFFFFF;
                border: none;
                border-radius: 5px;
            }
            QPushButton:hover {
                background-color: #1074CA;
            }
        """)
        btn_close_dlg.clicked.connect(self.close)
        f_layout.addWidget(btn_close_dlg)

        c_layout.addWidget(footer)

    def _switch_doc(self, tab_idx: int):
        self._current_tab = tab_idx
        active_tab = (
            "background-color: #FFFFFF; color: #0067C0; border: 1px solid #D8D8D8; "
            "border-radius: 6px; padding: 0 14px;"
        )
        inactive_tab = (
            "background-color: transparent; color: #5C5C5C; border: none; "
            "border-radius: 6px; padding: 0 14px;"
        )
        if tab_idx == 0:
            self.btn_tab_privacy.setStyleSheet(active_tab)
            self.btn_tab_terms.setStyleSheet(inactive_tab)
            self.lbl_doc.setText(self._privacy_html)
        else:
            self.btn_tab_privacy.setStyleSheet(inactive_tab)
            self.btn_tab_terms.setStyleSheet(active_tab)
            self.lbl_doc.setText(self._terms_html)

    def _copy_text(self):
        clipboard = QApplication.clipboard()
        if clipboard:
            from PyQt6.QtGui import QTextDocument
            doc = QTextDocument()
            doc.setHtml(self.lbl_doc.text())
            clipboard.setText(doc.toPlainText())
            self.btn_copy.setText("Скопировано ✓")
            QTimer.singleShot(1500, lambda: self.btn_copy.setText("Скопировать текст"))

    def _open_web(self):
        if self._current_tab == 0:
            webbrowser.open("https://github.com/wesiks/VoiceTyping/blob/main/PRIVACY.md")
        else:
            webbrowser.open("https://github.com/wesiks/VoiceTyping/blob/main/TERMS.md")

    def showEvent(self, event):
        super().showEvent(event)
        self.setWindowOpacity(0.0)
        self._fade_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_anim.setDuration(180)
        self._fade_anim.setStartValue(0.0)
        self._fade_anim.setEndValue(1.0)
        self._fade_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_anim.start()

    def mousePressEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton and event.position().y() < 50:
            self._drag_pos = event.globalPosition().toPoint() - self.frameGeometry().topLeft()

    def mouseMoveEvent(self, event):
        if self._drag_pos and event.buttons() == Qt.MouseButton.LeftButton:
            self.move(event.globalPosition().toPoint() - self._drag_pos)

    def mouseReleaseEvent(self, event):
        self._drag_pos = None
