<div align="center">

# VoiceTyping

**Быстрый голосовой ввод текста для Windows 10/11**

Распознавание речи в реальном времени, живой HUD-виджет и моментальная вставка текста в любое приложение.

[![Version](https://img.shields.io/badge/version-3.0.0-0067C0?style=flat-square)](https://github.com/wesiks/VoiceTyping/releases/latest)
[![Platform](https://img.shields.io/badge/platform-Windows%2010%2F11%20x64-10B981?style=flat-square)](https://github.com/wesiks/VoiceTyping/releases)
[![License](https://img.shields.io/badge/license-MIT-555555?style=flat-square)](LICENSE)

[Скачать установщик](https://github.com/wesiks/VoiceTyping/releases/latest) · [Сообщить об ошибке](https://github.com/wesiks/VoiceTyping/issues)

</div>

---

## Возможности

- **Работает в любом окне** — зажмите `F8` (или другую клавишу), продиктуйте текст и отпустите. Готовый текст сразу вставляется в позицию курсора.
- **Три режима распознавания**:
  - **Умный гибрид** — живой предпросмотр через Vosk + точная финальная расшифровка через Faster-Whisper локально.
  - **Локальный Faster-Whisper / Vosk** — полностью офлайн, без интернета и API-ключей.
  - **Groq Cloud API** — быстрая облачная расшифровка с поддержкой прокси и кастомного `Base URL`.
- **Плавающий HUD-виджет** — компактная панель с эквалайзером и 6 цветовыми палитрами (`Terracotta`, `Cyan`, `Emerald`, `Violet`, `Crimson`, `Amber`), которая не перехватывает фокус.
- **Умная пунктуация** — расстановка знаков препинания, заглавных букв и голосовые команды.
- **Приватность** — API-ключ шифруется через Windows DPAPI, текст диктовки не сохраняется в логи и не попадает в историю буфера обмена (`Win+V`).

---

## Установка

1. Скачайте **`VoiceTyping_Setup.exe`** на странице [релизов](https://github.com/wesiks/VoiceTyping/releases/latest).
2. Запустите установщик — после установки приложение появится в системном трее.

---

## Горячие клавиши и команды

| Действие | По умолчанию |
|---|---|
| Начать / остановить диктовку | `F8` *(переназначается в настройках)* |
| Отменить текущую запись | `Esc` |
| Открыть параметры | `Ctrl + Shift + V` |

<details>
<summary>Голосовые команды пунктуации</summary>

| Фраза | Результат |
|---|:---:|
| `запятая` | `, ` |
| `точка` | `. ` |
| `вопросительный знак` | `? ` |
| `восклицательный знак` | `! ` |
| `двоеточие` | `: ` |
| `точка с запятой` | `; ` |
| `многоточие` | `... ` |
| `тире` / `дефис` | ` — ` |
| `с новой строки` / `новый абзац` | Перенос строки |

</details>

---

## Сборка из исходников

```powershell
python -m venv .venv
.\.venv\Scripts\activate
pip install -r requirements.txt
python main.py
```

---

<div align="center">
  <sub>Распространяется под лицензией <a href="LICENSE">MIT</a></sub>
</div>
