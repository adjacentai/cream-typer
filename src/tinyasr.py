"""TinyASR engine: recognizes speech in this process, while it is being spoken.

The library and models live in config.TINY_DIR (`make run-tiny` builds and
downloads them). There is no server and no network code here.
"""

import ctypes
import io
import json
import queue
import re
import threading
import time
import unicodedata
import wave
from collections import deque
from collections.abc import Callable

import numpy as np

from .config import SAMPLE_RATE, TINY_DIR
from .recorder import AudioRecorder

THREADS = 4  # fastest on M1 Max; 8 is slower
FILE_CHUNK = 5 * SAMPLE_RATE

_ptr, _str, _u32, _size = ctypes.c_void_p, ctypes.c_char_p, ctypes.c_uint32, ctypes.c_size_t
_pcm = ctypes.POINTER(ctypes.c_float)
_clock_t = ctypes.CFUNCTYPE(ctypes.c_double)
_clock = _clock_t(time.monotonic)  # module-level: C keeps the pointer

_SIGNATURES = {
    "load_file": (_ptr, _str, _str, _str, _size),
    "set_para_file": (ctypes.c_int, _ptr, _str, _str, _size),
    "set_threads": (None, _ptr, _u32),
    "file_new": (_ptr, _ptr, _str, _u32, _str, _size),
    "file_push": (None, _ptr, _pcm, _size),
    "file_finish": (None, _ptr),
    "file_next": (_str, _ptr),
    "file_free": (None, _ptr),
    "session_new": (_ptr, _ptr, _str, _clock_t, _u32, ctypes.c_int, _str, _size),
    "session_push": (_str, _ptr, _pcm, _size),
    "session_finish": (_str, _ptr),
    "session_free": (None, _ptr),
}


def join_words(words: list[dict]) -> str:
    """Words carry `join` when they are written without a space before them."""
    out = ""
    for w in words:
        out += ("" if w.get("join") or not out else " ") + w["text"]
    return out.strip()


def _pcm_args(x: np.ndarray):
    x = np.ascontiguousarray(x, dtype=np.float32)
    return x.ctypes.data_as(_pcm), len(x)


class Engine:
    """The loaded library and models (~0.1 s to load, ~100 MB)."""

    def __init__(self):
        lib = ctypes.CDLL(str(TINY_DIR / "build/libtinyasr.dylib"))
        for name, (restype, *argtypes) in _SIGNATURES.items():
            fn = getattr(lib, f"tinyasr_{name}")
            fn.restype, fn.argtypes = restype, argtypes
            setattr(self, name, fn)
        asr, vad, para = (
            str(TINY_DIR / "models" / f).encode()
            for f in ("en-ru-uk.tzf", "silero_vad.onnx", "tinypar.tpar")
        )
        self.models = self.checked(self.load_file, asr, vad)
        self.checked(self.set_para_file, self.models, para)
        self.set_threads(self.models, THREADS)

    @staticmethod
    def checked(fn, *args):
        err = ctypes.create_string_buffer(512)
        result = fn(*args, err, len(err))
        if not result:
            raise RuntimeError(err.value.decode(errors="replace"))
        return result

    def transcribe(self, wav_bytes: bytes, lang: str) -> str:
        """The whole recording at once — the fallback when streaming failed."""
        with wave.open(io.BytesIO(wav_bytes)) as w:
            x = np.frombuffer(w.readframes(w.getnframes()), "<i2").astype(np.float32) / 32768
        words: list[dict] = []
        f = self.checked(self.file_new, self.models, lang.encode(), 0)
        try:
            for i in range(0, len(x), FILE_CHUNK):
                self.file_push(f, *_pcm_args(x[i : i + FILE_CHUNK]))
                while (piece := self.file_next(f)) is not None:
                    words += json.loads(piece)
            self.file_finish(f)
            while (piece := self.file_next(f)) is not None:
                words += json.loads(piece)
        finally:
            self.file_free(f)
        return join_words(words)


class Stream:
    """One live dictation. Use from a single thread."""

    def __init__(self, engine: Engine, lang: str):
        self._engine = engine
        self._session = engine.checked(
            lambda *a: engine.session_new(engine.models, lang.encode(), _clock, 0, 0, *a)
        )
        self._final: list[dict] = []
        self._open: list[dict] = []  # still being refined

    @property
    def text(self) -> str:
        return join_words(self._final + self._open)

    def _apply(self, events: bytes | None) -> None:
        for e in json.loads(events or b"[]"):
            if e["type"] == "commit":
                self._final += e["words"]
            elif e["type"] == "replace":
                self._final = e["words"]
            elif e["type"] == "partial":
                self._open = e["open"] + e["tail"]

    def push(self, x: np.ndarray) -> None:
        self._apply(self._engine.session_push(self._session, *_pcm_args(x)))

    def finish(self) -> str:
        self._apply(self._engine.session_finish(self._session))
        self._open = []
        return self.text

    def close(self) -> None:
        self._engine.session_free(self._session)
        self._session = None


class _Tap(list):
    """The recorder's frame list; every frame also goes to the recognizer."""

    def __init__(self, frames: queue.Queue):
        super().__init__()
        self._queue = frames

    def append(self, frame: bytes) -> None:
        super().append(frame)
        self._queue.put(frame)


def _flat(text: str) -> str:
    """One line, precomposed: Enter would send a chat message, and one Backspace must equal one character."""
    return unicodedata.normalize("NFC", re.sub(r"\s+", " ", text)).strip()


def _common_prefix(texts: list[str]) -> str:
    low, high = min(texts), max(texts)  # every other string shares what these two share
    for i, char in enumerate(low):
        if char != high[i]:
            return low[:i]
    return low


class LiveText:
    """Turns the changing hypothesis into keystrokes at the cursor.

    A word is typed once it has survived STABLE updates in a row, so corrections
    (Backspaces) are rare. The last word may be half-spoken, so it waits for the
    next one or for a pause: SETTLED updates without any change.
    """

    STABLE = 6  # updates of 64 ms each
    SETTLED = 12  # 6 would be 0.4 s faster but triples the corrections
    MAX_ERASE = 200  # a bigger rewrite is not worth watching: keep what is typed

    def __init__(self, typer):
        self._typer = typer
        self.begin()

    def begin(self) -> None:
        self._typed = ""
        self._typing = True
        self._recent: deque[str] = deque(maxlen=self.SETTLED)

    def update(self, text: str) -> None:
        """Call after every chunk of audio, changed or not."""
        self._recent.append(_flat(text))
        if not self._typing or len(self._recent) < self.STABLE:
            return
        recent = list(self._recent)
        if len(recent) == self.SETTLED and len(set(recent)) == 1:
            stable = recent[-1]  # a pause: the last word is complete
        else:
            stable = _common_prefix(recent[-self.STABLE :])
            stable = stable[: max(stable.rfind(" "), 0)]  # whole words only
        if not self._typed.startswith(stable):
            self._change_to(stable)

    def finish(self, text: str) -> str:
        """Bring the typed text to its final form. Returns what is still to be pasted."""
        if not self._typed:
            return text
        final = _flat(text)
        if self._typing and self._change_to(final):
            return ""
        rest = " ".join(final.split(" ")[len(self._typed.split()) :])
        return f" {rest}" if rest else ""

    def _change_to(self, text: str) -> bool:
        if not self._typed:
            self._typer.begin()  # until the first word the user may still be choosing the field
        keep = len(_common_prefix([self._typed, text]))
        erase = len(self._typed) - keep
        self._typing = erase <= self.MAX_ERASE and self._typer.write(erase, text[keep:])
        if self._typing:
            self._typed = text
        return self._typing


class StreamRecorder(AudioRecorder):
    """AudioRecorder that types while you speak and has the text ready when you stop."""

    def __init__(self, get_mode: Callable[[], str], typer):
        super().__init__()
        self._engine = Engine()
        self._get_mode = get_mode
        self._live = LiveText(typer)
        self._text = ""
        self._error: Exception | None = None

    def start(self):
        self._text, self._error = "", None
        self._live.begin()
        self._queue: queue.Queue = queue.Queue()
        # Own thread: a slow decode must never make the microphone drop audio.
        self._worker = threading.Thread(
            target=self._recognize, args=(self._queue, self._get_mode()), daemon=True
        )
        self._worker.start()
        super().start()

    def _record(self):
        self._frames = _Tap(self._queue)
        super()._record()

    def stop(self) -> bytes | None:
        wav = super().stop()
        self._queue.put(None)
        self._worker.join()
        return wav

    def _recognize(self, frames: queue.Queue, lang: str) -> None:
        stream = None
        try:
            stream = Stream(self._engine, lang)
            while (frame := frames.get()) is not None:
                stream.push(np.frombuffer(frame, np.float32))
                self._live.update(stream.text)
            self._text = stream.finish()
        except Exception as e:
            print(f"⚠️ TinyASR stream: {e}")
            self._error = e
        finally:
            if stream:
                stream.close()

    def result(self, wav_bytes: bytes, mode: str) -> tuple[str | None, str | None]:
        """(text, error), same contract as transcriber.transcribe."""
        try:
            text = self._text if self._error is None else self._engine.transcribe(wav_bytes, mode)
            return text or None, None
        except Exception as e:
            return None, f"TinyASR error: {e}"

    def finish_typing(self, text: str) -> str:
        """Complete the text at the cursor. Returns the part to paste, if any."""
        return self._live.finish(text)
