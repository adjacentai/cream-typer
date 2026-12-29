"""Entry point. Voice-typing business logic, free of platform-specific code.

Event flow:
  Caps Lock (tap 1) → start recording
  Caps Lock (tap 2) → stop → Whisper → clipboard → Cmd+V → restore clipboard

With ENGINE="tiny" the text is typed at the cursor during recording
(see tinyasr.py); only what could not be typed is pasted.

Platform-specific adapters (hotkey, paste, tray) live in cream_typer.backend.
"""

import threading
import time

from . import history
from .backend import HotkeyListener, KeyTyper, Paster, Tray
from .config import (
    CHANNELS,
    DEFAULT_MODE,
    ENGINE,
    MENU_MODES,
    MODE_LABELS,
    SAMPLE_RATE,
    WHISPER_TIMEOUT,
)
from .recorder import AudioRecorder
from .tinyasr import StreamRecorder
from .transcriber import is_alive, transcribe


class VoiceTyper:
    def __init__(self):
        self._mode = DEFAULT_MODE
        if ENGINE == "tiny":
            self._recorder = StreamRecorder(lambda: self._mode, KeyTyper())
        else:
            self._recorder = AudioRecorder()
        self._paster = Paster()
        self._recording = False
        self._busy = False  # blocks re-entry while a transcription is in flight

        self._tray = Tray(
            modes=[(code, MODE_LABELS[code]) for code in MENU_MODES],
            current_mode=self._mode,
            on_mode_select=self._on_mode_select,
            on_open_history=history.reveal,
        )

        # Hotkey listener is blocking — runs in its own thread.
        listener = HotkeyListener()
        threading.Thread(target=listener.start, args=(self._on_toggle,), daemon=True).start()

        # Whisper-server health check at startup.
        if ENGINE == "whisper":
            threading.Thread(target=self._check_whisper, daemon=True).start()

    def run(self) -> None:
        self._tray.run()

    # ── Hotkey ───────────────────────────────────────────────────────────────
    def _on_toggle(self) -> None:
        if self._busy:
            return

        if not self._recording:
            self._recording = True
            self._tray.set_title("🔴")
            self._tray.set_status("● Recording…")
            self._recorder.start()
        else:
            self._recording = False
            self._busy = True
            self._tray.set_title("⏳")
            self._tray.set_status("⏳ Transcribing…")
            threading.Thread(target=self._finish, daemon=True).start()

    def _finish(self) -> None:
        try:
            wav = self._recorder.stop()
            if wav is None:
                self._tray.set_status("⚠️ Too short")
                self._tray.set_title("🎙")
                return

            audio_sec = len(wav) / (2 * CHANNELS * SAMPLE_RATE)  # 16-bit PCM

            t0 = time.time()
            # Timeout grows with the clip: the fixed default is fine for a sentence,
            # not for a five-minute dictation.
            if isinstance(self._recorder, StreamRecorder):
                text, err = self._recorder.result(wav, self._mode)
            else:
                text, err = transcribe(wav, mode=self._mode, timeout=WHISPER_TIMEOUT + audio_sec)
            dur = time.time() - t0

            if err:
                history.append_error(err, mode=self._mode, audio_sec=audio_sec)
                self._tray.set_status(f"⚠️ {err[:60]}")
                self._tray.set_title("⚠️")
                return
            if not text:
                self._tray.set_status("⚠️ Silence")
                self._tray.set_title("🎙")
                return

            # Log first, paste second: a Cmd+V that lands nowhere must never lose text.
            history.append(text, mode=self._mode, audio_sec=audio_sec, took_sec=dur)
            to_paste = text
            if isinstance(self._recorder, StreamRecorder):
                to_paste = self._recorder.finish_typing(text)
            if to_paste:
                self._paster.paste_text(to_paste)
            preview = text[:40] + ("…" if len(text) > 40 else "")
            self._tray.set_status(f"✓ ({dur:.1f}s) {preview}")
            self._tray.set_title("🎙")
        finally:
            self._busy = False

    # ── Mode selection ───────────────────────────────────────────────────────
    def _on_mode_select(self, code: str) -> None:
        self._mode = code
        self._tray.set_status(f"Mode: {MODE_LABELS[code]}")

    # ── Whisper health ───────────────────────────────────────────────────────
    def _check_whisper(self) -> None:
        time.sleep(0.5)
        if not is_alive():
            self._tray.set_status("⚠️ Whisper not running — `make whisper-start`")
            self._tray.set_title("⚠️")


def main() -> None:
    """Console-script entry point (see pyproject.toml [project.scripts])."""
    VoiceTyper().run()


if __name__ == "__main__":
    main()
