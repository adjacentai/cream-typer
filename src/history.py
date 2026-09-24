"""Append-only transcript log (see config.HISTORY_FILE).

The text is written *before* the paste. If Cmd+V lands in the wrong window or
gets swallowed, the dictation is still here. Menu bar → «📜 History» opens it.
"""

import time
from pathlib import Path

from . import config
from .backend import open_file


def _path() -> Path | None:
    return Path(config.HISTORY_FILE).expanduser() if config.HISTORY_FILE else None


def _write(block: str) -> None:
    path = _path()
    if path is None:
        return
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as f:
            f.write(block)
    except OSError as e:
        print(f"⚠️ history: {e}")


def _stamp() -> str:
    return time.strftime("%Y-%m-%d %H:%M:%S")


def append(text: str, *, mode: str, audio_sec: float, took_sec: float) -> None:
    _write(f"─── {_stamp()}  {mode}  {audio_sec:.0f}s audio → {took_sec:.1f}s ───\n{text}\n\n")


def append_error(err: str, *, mode: str, audio_sec: float) -> None:
    _write(f"─── {_stamp()}  {mode}  {audio_sec:.0f}s audio ─── ⚠️ {err}\n\n")


def reveal() -> None:
    """Open the log in the default editor (creates it first, so «open» has a target)."""
    path = _path()
    if path is None:
        return
    _write("")
    open_file(str(path))
