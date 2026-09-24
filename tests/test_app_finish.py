"""VoiceTyper._finish — the contract that makes a lost paste recoverable.

The tray, recorder, paster, and whisper client are all mocked; only the
orchestration in app.py runs.
"""

import sys
from unittest.mock import MagicMock, call, patch

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin", reason="app.py pulls in the macOS backend"
)

WAV_10S = b"\0" * (10 * 16000 * 2)  # 10 s of 16-bit mono silence


def _typer(wav=WAV_10S):
    """A VoiceTyper without running __init__ (no tray, no threads, no CGEventTap)."""
    from cream_typer.app import VoiceTyper

    vt = VoiceTyper.__new__(VoiceTyper)
    vt._mode = "ru"
    vt._recorder = MagicMock(stop=MagicMock(return_value=wav))
    vt._paster = MagicMock()
    vt._tray = MagicMock()
    vt._recording = False
    vt._busy = True
    return vt


def test_text_is_logged_before_it_is_pasted():
    vt = _typer()
    order = MagicMock()  # one mock records the call order across both collaborators
    vt._paster.paste_text = order.paste
    with (
        patch("cream_typer.app.transcribe", return_value=("привет", None)),
        patch("cream_typer.app.history.append", order.log),
    ):
        vt._finish()

    assert order.mock_calls[0] == call.log(
        "привет", mode="ru", audio_sec=10.0, took_sec=order.mock_calls[0].kwargs["took_sec"]
    )
    assert order.mock_calls[1] == call.paste("привет")
    assert vt._busy is False


def test_timeout_scales_with_audio_length():
    from cream_typer.config import WHISPER_TIMEOUT

    vt = _typer()
    with (
        patch("cream_typer.app.transcribe", return_value=("ok", None)) as tr,
        patch("cream_typer.app.history.append"),
    ):
        vt._finish()

    assert tr.call_args.kwargs["timeout"] == WHISPER_TIMEOUT + 10.0


def test_error_is_logged_and_nothing_is_pasted():
    vt = _typer()
    with (
        patch("cream_typer.app.transcribe", return_value=(None, "Read timed out")),
        patch("cream_typer.app.history.append_error") as log_err,
        patch("cream_typer.app.history.append") as log_ok,
    ):
        vt._finish()

    log_err.assert_called_once_with("Read timed out", mode="ru", audio_sec=10.0)
    log_ok.assert_not_called()
    vt._paster.paste_text.assert_not_called()
    assert vt._busy is False


def test_too_short_recording_skips_everything():
    vt = _typer(wav=None)
    with (
        patch("cream_typer.app.transcribe") as tr,
        patch("cream_typer.app.history.append") as log_ok,
    ):
        vt._finish()

    tr.assert_not_called()
    log_ok.assert_not_called()
    vt._paster.paste_text.assert_not_called()
    assert vt._busy is False
