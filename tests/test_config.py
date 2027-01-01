import yaml

from suno_cli.api import DEFAULT_MODEL, MODELS
from suno_cli.config import Config


def test_defaults_without_config_file(tmp_path):
    config = Config(str(tmp_path / "missing.yaml"))
    assert config.get("default_model") == DEFAULT_MODEL
    assert config.get("poll_interval") == 10
    assert config.get("unknown", "fallback") == "fallback"


def test_config_file_overrides_defaults(tmp_path):
    path = tmp_path / "config.yaml"
    path.write_text("default_model: V6_1\ndefault_artist: Band\n")
    config = Config(str(path))
    assert config.get("default_model") == "V6_1"
    assert config.get_all()["default_artist"] == "Band"
    assert config.get("max_wait") == 600


def test_environment_variables_are_substituted(tmp_path, monkeypatch):
    monkeypatch.setenv("SUNO_TEST_KEY", "secret")
    monkeypatch.delenv("SUNO_TEST_MISSING", raising=False)
    path = tmp_path / "config.yaml"
    path.write_text('api_key: "${SUNO_TEST_KEY}"\ncallback_url: "${SUNO_TEST_MISSING}"\n')
    config = Config(str(path))
    assert config.get("api_key") == "secret"
    assert config.get("callback_url") == "${SUNO_TEST_MISSING}"


def test_default_config_template_is_valid(tmp_path):
    path = tmp_path / "nested" / "config.yaml"
    Config.create_default_config(path)
    data = yaml.safe_load(path.read_text())
    assert data["default_model"] == DEFAULT_MODEL
    assert data["default_model"] in MODELS
    assert data["api_key"] == "${SUNO_API_KEY}"
    assert data["filename_format"] == "{track} - {artist} - {title} ({variant}).mp3"
