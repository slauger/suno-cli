import json
from pathlib import Path

import click
import pytest
from click.testing import CliRunner

from suno_cli import __version__
from suno_cli import cli as cli_module
from suno_cli.api import SunoAPIError
from suno_cli.cli import (
    DEFAULT_FILENAME_FORMAT,
    build_song_job,
    cli,
    find_next_variant,
    format_filename,
    format_filename_base,
    load_content,
    next_output_file,
)
from suno_cli.config import Config

METADATA = {
    "status": "SUCCESS",
    "response": {"sunoData": [{"title": "API Title", "tags": "pop"}, {"title": "API Title"}]},
}


class FakeClient:
    """Stands in for SunoClient and records what the commands ask for"""

    instances = []

    def __init__(self, api_key, callback_url=None):
        self.generated = []
        self.downloads = []
        FakeClient.instances.append(self)

    def generate_song(self, **kwargs):
        if kwargs["title"] == "Broken":
            raise SunoAPIError("Failed to generate song: boom")
        self.generated.append(kwargs)
        return f"task-{len(self.generated)}"

    def wait_for_completion(self, task_id, poll_interval=10, max_wait=600):
        return ["https://cdn/a.mp3", "https://cdn/b.mp3"], METADATA

    def get_status(self, task_id):
        if task_id == "unknown":
            return {"code": 200, "data": None}
        if task_id == "failed":
            return {"data": {"status": "SENSITIVE_WORD_ERROR", "errorMessage": "bad words"}}
        return {"data": {**METADATA, "response": {"sunoData": [
            {"title": "API Title", "audioUrl": "https://cdn/a.mp3"},
        ]}}}

    def download_audio(self, url, output_path):
        self.downloads.append(url)
        Path(output_path).write_bytes(b"audio")

    def generate_cover(self, task_id):
        raise SunoAPIError("Failed to generate cover: no credits")

    def get_credits(self):
        return 646.0


@pytest.fixture
def fake_client(monkeypatch, tmp_path):
    FakeClient.instances = []
    monkeypatch.setattr(cli_module, "SunoClient", FakeClient)
    monkeypatch.setattr(cli_module, "set_id3_tags", lambda **kwargs: None)
    monkeypatch.setattr(Config, "DEFAULT_CONFIG_PATH", tmp_path / "no-config.yaml")
    monkeypatch.setenv("SUNO_API_KEY", "test-key")
    return FakeClient


def run(*args, **kwargs):
    return CliRunner().invoke(cli, [str(arg) for arg in args], **kwargs)


def mp3_names(path):
    return sorted(file.name for file in path.rglob("*.mp3"))


# --- filenames ---

def test_format_filename():
    name = format_filename(DEFAULT_FILENAME_FORMAT, title="Song", artist="Band", track=3, variant=2)
    assert name == "03 - Band - Song (2).mp3"


def test_format_filename_without_track_has_no_leading_separator():
    assert format_filename(DEFAULT_FILENAME_FORMAT, title="Song", artist="Band") == "Band - Song (1).mp3"
    assert format_filename_base(DEFAULT_FILENAME_FORMAT, title="Song", artist="Band") == "Band - Song"


def test_format_filename_sanitizes_values():
    name = format_filename("{title}.mp3", title='AC/DC: "Live"?')
    assert name == "AC_DC_ _Live__.mp3"


def test_find_next_variant(tmp_path):
    assert find_next_variant(tmp_path / "missing", "01 - Band - Song") == 1
    assert find_next_variant(tmp_path, "01 - Band - Song") == 1
    (tmp_path / "01 - Band - Song (1).mp3").touch()
    (tmp_path / "01 - Band - Song (4).mp3").touch()
    (tmp_path / "01 - Band - Song Remix (9).mp3").touch()
    assert find_next_variant(tmp_path, "01 - Band - Song") == 5


def test_next_output_file_never_overwrites(tmp_path):
    first = next_output_file(tmp_path, DEFAULT_FILENAME_FORMAT, "Song", "Band", 1)
    first.touch()
    second = next_output_file(tmp_path, DEFAULT_FILENAME_FORMAT, "Song", "Band", 1)
    assert (first.name, second.name) == ("01 - Band - Song (1).mp3", "01 - Band - Song (2).mp3")


# --- load_content ---

def test_load_content_reads_files_and_keeps_strings(tmp_path):
    lyrics = tmp_path / "lyrics.txt"
    lyrics.write_text("la la la\n")
    assert load_content(str(lyrics)) == "la la la"
    assert load_content("pop, upbeat") == "pop, upbeat"
    assert load_content("Verse 1\nla la") == "Verse 1\nla la"


# --- batch song resolution ---

def job(song, defaults=None, config=None, subdirs=False, idx=2):
    return build_song_job(idx, song, defaults or {}, config or Config("missing.yaml"), "out", subdirs)


def test_build_song_job_priorities(tmp_path):
    config_file = tmp_path / "config.yaml"
    config_file.write_text("default_model: V6_MINI\ndefault_artist: Config Artist\n")
    config = Config(str(config_file))
    defaults = {"style": "pop", "artist": "Default Artist", "variety": 2}

    resolved = job({"title": "T", "prompt": "la", "variety": 4}, defaults, config)

    assert resolved.style == "pop"                 # YAML defaults
    assert resolved.artist == "Default Artist"     # YAML defaults > config
    assert resolved.model == "V6_MINI"             # config
    assert resolved.variety == 4                   # song > YAML defaults
    assert resolved.gender == "male"               # fallback
    assert resolved.track == 2                     # position in the batch


def test_build_song_job_output_paths():
    song = {"title": "T", "prompt": "la", "style": "pop"}
    assert job(song).output_path == Path("out")
    assert job(song, subdirs=True).output_path == Path("out/song_02")
    assert job({**song, "output": "custom"}).output_path == Path("out/custom")
    assert job({**song, "output": "/abs"}).output_path == Path("/abs")


@pytest.mark.parametrize("missing", ["title", "prompt", "style"])
def test_build_song_job_requires_fields(missing):
    song = {"title": "T", "prompt": "la", "style": "pop"}
    del song[missing]
    with pytest.raises(click.ClickException, match=missing):
        job(song)


# --- commands ---

BATCH = """
defaults:
  style: pop
  artist: Band
songs:
  - title: One
    prompt: la la
  - title: Broken
    prompt: la la
  - title: Three
    prompt: la la
    output: extra
    model: V6_1
"""


@pytest.fixture
def batch_file(tmp_path):
    path = tmp_path / "songs.yaml"
    path.write_text(BATCH)
    return path


@pytest.mark.parametrize("mode", [[], ["--parallel"]])
def test_batch(fake_client, batch_file, tmp_path, mode):
    out = tmp_path / "out"
    result = run("batch", batch_file, "-o", out, *mode)

    assert result.exit_code == 0, result.output
    assert "Completed: 2/3" in result.output
    assert "Failed: 1/3" in result.output
    assert mp3_names(out) == [
        "01 - Band - API Title (1).mp3",
        "01 - Band - API Title (2).mp3",
        "03 - Band - API Title (1).mp3",
        "03 - Band - API Title (2).mp3",
    ]
    assert (out / "extra" / "metadata-task-2.json").exists()
    assert [song["model"] for song in fake_client.instances[0].generated] == ["V6", "V6_1"]


def test_batch_validates_all_songs_before_starting(fake_client, tmp_path):
    path = tmp_path / "songs.yaml"
    path.write_text("songs:\n  - {title: One, prompt: la, style: pop}\n  - {title: Two, prompt: la}\n")
    result = run("batch", path, "-o", tmp_path / "out")

    assert result.exit_code == 1
    assert "Song 2 missing required field 'style'" in result.output
    assert fake_client.instances == []


def test_batch_interactive_stops_on_no(fake_client, batch_file, tmp_path):
    result = run("batch", batch_file, "-o", tmp_path / "out", "-i", input="n\n")

    assert result.exit_code == 0, result.output
    assert "Stopping batch processing" in result.output
    assert "Completed: 1/3" in result.output


def test_generate_custom_mode(fake_client, tmp_path):
    out = tmp_path / "out"
    result = run(
        "generate", "-p", "la la", "-t", "Mine", "-s", "pop", "-o", out,
        "--negative-tags", "metal", "--style-weight", "0.7", "--track", "5",
    )

    assert result.exit_code == 0, result.output
    sent = fake_client.instances[0].generated[0]
    assert sent["custom_mode"] is True
    assert sent["negative_tags"] == "metal"
    assert sent["style_weight"] == 0.7
    assert mp3_names(out) == ["05 - Suno AI - API Title (1).mp3", "05 - Suno AI - API Title (2).mp3"]
    assert json.loads((out / "metadata-task-1.json").read_text()) == METADATA


def test_generate_simple_mode_and_failed_cover(fake_client, tmp_path):
    result = run("generate", "-p", "a happy song", "-o", tmp_path / "out", "--generate-cover")

    assert result.exit_code == 0, result.output
    assert fake_client.instances[0].generated[0]["custom_mode"] is False
    assert "Cover generation failed" in result.output


def test_generate_warns_about_deprecated_model(fake_client, tmp_path):
    result = run("generate", "-p", "la", "-t", "T", "-s", "pop", "-o", tmp_path, "-m", "V4_5ALL")
    assert "V4_5ALL is deprecated" in result.output


def test_generate_requires_api_key(fake_client, tmp_path, monkeypatch):
    monkeypatch.delenv("SUNO_API_KEY")
    result = run("generate", "-p", "la", "-o", tmp_path)
    assert result.exit_code == 1
    assert "SUNO_API_KEY not found" in result.output


def test_download(fake_client, tmp_path):
    result = run("download", "task-1", "-o", tmp_path)
    assert result.exit_code == 0, result.output
    assert mp3_names(tmp_path) == ["Suno AI - API Title (1).mp3"]


@pytest.mark.parametrize("command", ["download", "status"])
def test_unknown_task(fake_client, tmp_path, command):
    args = ["-o", tmp_path] if command == "download" else []
    result = run(command, "unknown", *args)
    assert result.exit_code == 1
    assert "not found" in result.output


def test_status_shows_failure_reason(fake_client):
    result = run("status", "failed")
    assert "Generation failed: SENSITIVE_WORD_ERROR: bad words" in result.output


def test_credits(fake_client):
    result = run("credits")
    assert result.exit_code == 0
    assert "646" in result.output


def test_unresolved_placeholder_is_not_an_api_key(fake_client, tmp_path, monkeypatch):
    monkeypatch.delenv("SUNO_API_KEY")
    config = tmp_path / "config.yaml"
    Config.create_default_config(config)
    result = run("--config", config, "credits")
    assert result.exit_code == 1
    assert "SUNO_API_KEY not found" in result.output


def test_batch_from_url(fake_client, tmp_path, monkeypatch):
    class Response:
        text = BATCH

        def raise_for_status(self):
            pass

    monkeypatch.setattr(cli_module.requests, "get", lambda url, timeout: Response())
    result = run("batch", "https://example.com/album.yaml", "-o", tmp_path / "out")
    assert result.exit_code == 0, result.output
    assert "Completed: 2/3" in result.output


def test_batch_missing_file(fake_client, tmp_path):
    result = run("batch", tmp_path / "missing.yaml", "-o", tmp_path / "out")
    assert result.exit_code == 2
    assert "does not exist" in result.output


def test_version():
    result = run("--version")
    assert result.exit_code == 0
    assert result.output.startswith("suno, version ")
    assert __version__ in result.output
