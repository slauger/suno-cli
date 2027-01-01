import pytest

from suno_cli.api import SunoClient


@pytest.fixture(autouse=True)
def no_sleep(monkeypatch):
    """Polling loops must not slow the tests down"""
    monkeypatch.setattr("time.sleep", lambda seconds: None)


@pytest.fixture
def client():
    return SunoClient("test-key")


@pytest.fixture
def mp3_file(tmp_path):
    """A minimal MP3 without ID3 header: a few silent MPEG-1 Layer III frames"""
    frame = b"\xff\xfb\x90\x00" + b"\x00" * 413
    path = tmp_path / "song.mp3"
    path.write_bytes(frame * 10)
    return path
