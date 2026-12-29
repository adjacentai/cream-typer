"""TinyASR module logic. The native library is faked, so this runs without it."""

import json
import queue
from unittest.mock import MagicMock

import numpy as np

from cream_typer.tinyasr import LiveText, Stream, StreamRecorder, _Tap, join_words


def _ev(*events):
    return json.dumps(events).encode()


def _w(*texts):
    return [{"text": t} for t in texts]


def _recorder(engine):
    rec = StreamRecorder.__new__(StreamRecorder)
    rec._engine, rec._live = engine, MagicMock()
    rec._text, rec._error = "", None
    return rec


def _frames(n):
    q = queue.Queue()
    for _ in range(n):
        q.put(np.zeros(1024, np.float32).tobytes())
    q.put(None)
    return q


def test_join_words_respects_join_flag():
    assert (
        join_words([{"text": "Да"}, {"text": "\n\n", "join": True}, {"text": "нет", "join": True}])
        == "Да\n\nнет"
    )
    assert join_words(_w("раз", "два")) == "раз два"


def test_partial_is_replaced_and_final_pass_wins():
    engine = MagicMock()
    engine.session_push.side_effect = [
        _ev({"type": "partial", "open": _w("при"), "tail": []}),
        _ev(
            {"type": "commit", "words": _w("привет")},
            {"type": "partial", "open": [], "tail": _w("ми")},
        ),
    ]
    engine.session_finish.return_value = _ev({"type": "replace", "words": _w("Привет,", "мир.")})
    s = Stream(engine, "ru")
    s.push(np.zeros(4, np.float32))
    assert s.text == "при"
    s.push(np.zeros(4, np.float32))
    assert s.text == "привет ми"
    assert s.finish() == "Привет, мир."


def test_recorder_feeds_live_text_and_returns_final():
    engine = MagicMock()
    engine.session_push.return_value = _ev({"type": "partial", "open": _w("раз"), "tail": []})
    engine.session_finish.return_value = _ev({"type": "commit", "words": _w("Раз.")})
    rec = _recorder(engine)
    rec._recognize(_frames(3), "ru")
    assert [c.args for c in rec._live.update.call_args_list] == [("раз",)] * 3
    assert rec.result(b"", "ru") == ("Раз.", None)
    engine.session_free.assert_called_once()


def test_stream_failure_falls_back_to_the_recording():
    engine = MagicMock()
    engine.session_push.side_effect = RuntimeError("boom")
    engine.transcribe.return_value = "целиком"
    rec = _recorder(engine)
    rec._recognize(_frames(1), "ru")
    assert rec.result(b"wav", "ru") == ("целиком", None)
    engine.transcribe.assert_called_once_with(b"wav", "ru")


def test_silence_is_no_text_and_no_error():
    assert _recorder(MagicMock()).result(b"", "ru") == (None, None)


def test_tap_keeps_frames_and_forwards_them():
    q = queue.Queue()
    tap = _Tap(q)
    tap.append(b"x")
    assert tap == [b"x"] and q.get_nowait() == b"x"


class Field:
    """A text field, plus a user who may take the cursor away."""

    def __init__(self):
        self.text, self.erased, self.user_active = "", 0, False

    def begin(self):
        self.user_active = False

    def write(self, erase, text):
        if self.user_active:
            return False
        self.text = self.text[: len(self.text) - erase] + text
        self.erased += erase
        return True


def _say(live, *texts):
    for t in texts:
        for _ in range(LiveText.STABLE):
            live.update(t)


def test_live_types_only_settled_words():
    field = Field()
    live = LiveText(field)
    live.update("привет мир")
    assert field.text == ""
    _say(live, "привет мир")
    assert field.text == "привет"  # the last word may still change
    assert live.finish("привет, мир.") == ""
    assert field.text == "привет, мир."


def test_live_types_the_last_word_in_a_pause():
    field = Field()
    live = LiveText(field)
    for _ in range(LiveText.SETTLED - 1):
        live.update("привет мир")
    assert field.text == "привет"
    live.update("привет мир")
    assert field.text == "привет мир"
    _say(live, "привет мир как дела")
    assert (field.text, field.erased) == ("привет мир как", 0)


def test_live_corrects_a_revised_word():
    field = Field()
    live = LiveText(field)
    _say(live, "один дав три", "один два три")
    assert field.text == "один два"
    assert field.erased == 2


def test_live_never_types_newlines():
    field = Field()
    live = LiveText(field)
    _say(live, "раз.\n\nДва три")
    assert live.finish("раз.\n\nДва три") == ""
    assert field.text == "раз. Два три"


def test_user_input_stops_typing_and_the_rest_is_pasted():
    field = Field()
    live = LiveText(field)
    _say(live, "раз два три")
    field.user_active = True
    _say(live, "раз два три четыре пять")
    assert field.text == "раз два"
    assert live.finish("Раз, два, три четыре пять.") == " три четыре пять."
    assert (field.text, field.erased) == ("раз два", 0)


def test_nothing_typed_yet_means_paste_as_is():
    assert LiveText(Field()).finish("Раз.\n\nДва.") == "Раз.\n\nДва."
