"""history.py — the transcript log that makes a failed paste recoverable."""

import sys

import pytest

pytestmark = pytest.mark.skipif(
    sys.platform != "darwin", reason="history imports the macOS backend"
)


@pytest.fixture
def log(tmp_path, monkeypatch):
    from cream_typer import config

    path = tmp_path / "nested" / "transcripts.txt"
    monkeypatch.setattr(config, "HISTORY_FILE", str(path))
    return path


def test_append_writes_header_and_text(log):
    from cream_typer import history

    history.append("привет, мир", mode="ru", audio_sec=12.4, took_sec=0.8)

    body = log.read_text(encoding="utf-8")
    assert "привет, мир" in body
    assert "ru" in body and "12s audio" in body and "0.8s" in body


def test_append_is_append_only(log):
    from cream_typer import history

    history.append("first", mode="en", audio_sec=1, took_sec=0.1)
    history.append("second", mode="en", audio_sec=1, took_sec=0.1)

    body = log.read_text(encoding="utf-8")
    assert body.index("first") < body.index("second")


def test_append_error_is_logged(log):
    from cream_typer import history

    history.append_error("Read timed out", mode="ru", audio_sec=283)

    assert "⚠️ Read timed out" in log.read_text(encoding="utf-8")


def test_empty_history_file_disables_logging(tmp_path, monkeypatch):
    from cream_typer import config, history

    monkeypatch.setattr(config, "HISTORY_FILE", "")
    monkeypatch.chdir(tmp_path)
    history.append("nothing", mode="en", audio_sec=1, took_sec=0.1)

    assert list(tmp_path.iterdir()) == []


def test_reveal_creates_file_and_opens_it(log, monkeypatch):
    from cream_typer import history

    opened = []
    monkeypatch.setattr(history, "open_file", opened.append)
    history.reveal()

    assert log.exists()
    assert opened == [str(log)]
