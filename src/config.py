"""Application constants. Tweak here — leave the other files alone."""

import os
from pathlib import Path

# src/ is the package, its parent is the repo — for the editable install `make setup` does.
# A regular `pip install` puts us under site-packages instead; then fall back to the home dir.
PROJECT_ROOT = Path(__file__).resolve().parents[1]
if not (PROJECT_ROOT / "pyproject.toml").exists():
    PROJECT_ROOT = Path.home() / ".cream_typer"

# ── Hotkey ───────────────────────────────────────────────────────────────────
# Caps Lock is a stateful key (with the LED). 1st tap = start, 2nd tap = stop.
HOTKEY_KEYCODE = 57  # Caps Lock

# ── Audio ────────────────────────────────────────────────────────────────────
SAMPLE_RATE = 16000  # whisper.cpp expects 16 kHz
CHANNELS = 1
CHUNK_SIZE = 1024

# ── Engine ───────────────────────────────────────────────────────────────────
# "whisper": the whole clip goes to the local whisper-server after you stop.
# "tiny":    TinyASR inside this process, text while you speak (`make run-tiny`).
ENGINE = os.environ.get("CREAM_TYPER_ENGINE", "whisper")
if ENGINE not in ("whisper", "tiny"):
    raise ValueError(f"CREAM_TYPER_ENGINE must be 'whisper' or 'tiny', not {ENGINE!r}")
TINY_DIR = PROJECT_ROOT / "vendor" / "tiny"

# ── Whisper.cpp server ───────────────────────────────────────────────────────
# The Makefile exports WHISPER_HOST / WHISPER_PORT, so `make WHISPER_PORT=9000`
# moves the server and this client together. WHISPER_URL wins if set outright.
WHISPER_URL = os.environ.get(
    "WHISPER_URL",
    f"http://{os.environ.get('WHISPER_HOST', '127.0.0.1')}:{os.environ.get('WHISPER_PORT', '8080')}/inference",
)
WHISPER_TIMEOUT = 30  # seconds

# ── Transcription modes ──────────────────────────────────────────────────────
# Whisper quirk: the encoder produces a language-agnostic representation of the
# audio, and the decoder emits whichever language is named in `language`. This
# works IN ANY DIRECTION between languages the model knows: speak Russian with
# language=en → English translation; speak English with language=ru → Russian
# translation; and so on.
#
# We don't use the native `translate=true` flag — on large-v3-turbo it's broken
# (the model was fine-tuned without translation data). Swapping `language`
# sidesteps the limitation.
#
# The trick doesn't work with "auto" — Whisper would honestly detect the source
# language and emit that.
MODES = {
    "ru": {"language": "ru", "translate": "false"},
    "en": {"language": "en", "translate": "false"},
    "translate": {"language": "en", "translate": "false"},  # alias for en, kept for UX clarity
    "uk": {"language": "uk", "translate": "false"},
    "es": {"language": "es", "translate": "false"},
    "de": {"language": "de", "translate": "false"},
    "fr": {"language": "fr", "translate": "false"},
    "it": {"language": "it", "translate": "false"},
    "pt": {"language": "pt", "translate": "false"},
    "nl": {"language": "nl", "translate": "false"},
    "pl": {"language": "pl", "translate": "false"},
    "ja": {"language": "ja", "translate": "false"},
    "zh": {"language": "zh", "translate": "false"},
    "ko": {"language": "ko", "translate": "false"},
    "tr": {"language": "tr", "translate": "false"},
    "th": {"language": "th", "translate": "false"},
    "vi": {"language": "vi", "translate": "false"},
    "ar": {"language": "ar", "translate": "false"},
}

# Endonym labels — every language is named in its own script. This is the
# conventional best practice for language pickers.
MODE_LABELS = {
    "ru": "🇷🇺 Русский",
    "en": "🇬🇧 English",
    "translate": "🌐 → English (from any)",
    "uk": "🇺🇦 Українська",
    "es": "🇪🇸 Español",
    "de": "🇩🇪 Deutsch",
    "fr": "🇫🇷 Français",
    "it": "🇮🇹 Italiano",
    "pt": "🇵🇹 Português",
    "nl": "🇳🇱 Nederlands",
    "pl": "🇵🇱 Polski",
    "ja": "🇯🇵 日本語",
    "zh": "🇨🇳 中文",
    "ko": "🇰🇷 한국어",
    "tr": "🇹🇷 Türkçe",
    "th": "🇹🇭 ไทย",
    "vi": "🇻🇳 Tiếng Việt",
    "ar": "🇸🇦 العربية",
}

# Order of items in the «🌍 Languages» submenu. The current one gets a checkmark.
MENU_MODES = [
    "translate",
    "en",
    "uk",
    "es",
    "de",
    "fr",
    "it",
    "pt",
    "nl",
    "pl",
    "ja",
    "zh",
    "ko",
    "tr",
    "th",
    "vi",
    "ar",
    "ru",
]

DEFAULT_MODE = "en"

if ENGINE == "tiny":  # its model pack knows three languages and never translates
    MENU_MODES = ["en", "uk", "ru"]
    DEFAULT_MODE = "ru"

# ── History ──────────────────────────────────────────────────────────────────
# Every transcription is appended here *before* it is pasted, so a failed Cmd+V
# (wrong window, missing Accessibility permission, an app that swallows the
# paste) never loses text. Errors are logged too. Lives in the project root
# (gitignored) so it's one click away in the editor; not in .run/, which
# `make clean` wipes. Empty string disables it.
HISTORY_FILE = os.environ.get("CREAM_TYPER_HISTORY", str(PROJECT_ROOT / "transcripts.txt"))

# ── Behavior ─────────────────────────────────────────────────────────────────
MIN_RECORDING_SEC = 0.3  # shorter recordings are ignored (guards against accidental taps)
CLIPBOARD_RESTORE_DELAY = 0.15  # delay before restoring the clipboard after Cmd+V
