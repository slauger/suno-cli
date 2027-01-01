import pytest
import requests

from suno_cli.api import (
    DEFAULT_MODEL,
    SunoAPIError,
    extract_audio_urls,
    is_stream_url,
    task_error,
)


class FakeResponse:
    def __init__(self, payload, status_code=200):
        self.payload = payload
        self.status_code = status_code

    def raise_for_status(self):
        if self.status_code >= 400:
            raise requests.exceptions.HTTPError(f"{self.status_code} Error")

    def json(self):
        return self.payload


def capture_payload(client, monkeypatch):
    """Let generate_song succeed and return the payload it sends"""
    sent = {}

    def fake_request(method, url, action, **kwargs):
        sent.update(kwargs["json"])
        return {"code": 200, "data": {"taskId": "task-1"}}

    monkeypatch.setattr(client, "_request", fake_request)
    return sent


def status(state, suno_data=None, **extra):
    return {"code": 200, "data": {"status": state, "response": {"sunoData": suno_data}, **extra}}


FINAL = [{"audioUrl": "https://cdn/a.mp3"}, {"audioUrl": "https://cdn/b.mp3"}]
STREAM = [{"audioUrl": "", "streamAudioUrl": "https://cdn/stream/a"}]


# --- extract_audio_urls / is_stream_url / task_error ---

def test_extract_prefers_final_over_stream():
    urls, is_final = extract_audio_urls(
        [{"audioUrl": "https://cdn/a.mp3", "streamAudioUrl": "https://cdn/stream/a"}]
    )
    assert urls == ["https://cdn/a.mp3"]
    assert is_final


def test_extract_is_not_final_if_one_variant_only_streams():
    urls, is_final = extract_audio_urls(FINAL[:1] + STREAM)
    assert urls == ["https://cdn/a.mp3", "https://cdn/stream/a"]
    assert not is_final


def test_extract_accepts_snake_case_fields():
    urls, is_final = extract_audio_urls([{"audio_url": "https://cdn/a.mp3"}])
    assert urls == ["https://cdn/a.mp3"]
    assert is_final


def test_extract_empty():
    assert extract_audio_urls([]) == ([], False)


def test_is_stream_url():
    assert is_stream_url("https://cdn/stream/a")
    assert is_stream_url("https://audiostream.example/a")
    assert not is_stream_url("https://cdn/a.mp3")


def test_task_error():
    assert task_error({"status": "SUCCESS"}) is None
    assert task_error({"status": "PENDING"}) is None
    assert task_error({"status": "GENERATE_AUDIO_FAILED"}) == "GENERATE_AUDIO_FAILED"
    assert (
        task_error({"status": "SENSITIVE_WORD_ERROR", "errorMessage": "bad words"})
        == "SENSITIVE_WORD_ERROR: bad words"
    )


# --- _request ---

def test_request_raises_on_error_code_in_body(client, monkeypatch):
    monkeypatch.setattr(
        client.session, "request",
        lambda *a, **k: FakeResponse({"code": 429, "msg": "insufficient credits", "data": None}),
    )
    with pytest.raises(SunoAPIError, match=r"insufficient credits \(code 429\)"):
        client.get_status("task-1")


def test_request_raises_on_http_error(client, monkeypatch):
    monkeypatch.setattr(client.session, "request", lambda *a, **k: FakeResponse({}, 500))
    with pytest.raises(SunoAPIError, match="Failed to get status"):
        client.get_status("task-1")


def test_get_credits(client, monkeypatch):
    monkeypatch.setattr(
        client.session, "request", lambda *a, **k: FakeResponse({"code": 200, "data": 646.0})
    )
    assert client.get_credits() == 646.0


# --- generate_song ---

def test_generate_custom_mode_payload(client, monkeypatch):
    sent = capture_payload(client, monkeypatch)
    task_id = client.generate_song(
        "lyrics", title="Title", style="pop", vocal_gender="female",
        negative_tags="metal", style_weight=0.655, weirdness=0.2, variety=2,
        persona_id="p1", max_mode=True, duration=120,
    )
    assert task_id == "task-1"
    assert sent == {
        "customMode": True,
        "instrumental": False,
        "prompt": "lyrics",
        "model": DEFAULT_MODEL,
        "callBackUrl": "https://example.com/callback",
        "title": "Title",
        "style": "pop",
        "vocalGender": "f",
        "duration": 120,
        "negativeTags": "metal",
        "styleWeight": 0.66,
        "weirdnessConstraint": 0.2,
        "variety": 2,
        "personaId": "p1",
        "maxMode": True,
    }


def test_generate_simple_mode_sends_no_custom_fields(client, monkeypatch):
    sent = capture_payload(client, monkeypatch)
    client.generate_song("a happy song", custom_mode=False, vocal_gender="male")
    assert sent["customMode"] is False
    assert sent["title"] == "" and sent["style"] == ""
    assert "vocalGender" not in sent


def test_generate_instrumental_sends_no_gender(client, monkeypatch):
    sent = capture_payload(client, monkeypatch)
    client.generate_song("", title="T", style="ambient", instrumental=True, vocal_gender="m")
    assert "vocalGender" not in sent


def test_generate_normalizes_model_name(client, monkeypatch):
    sent = capture_payload(client, monkeypatch)
    client.generate_song("lyrics", title="T", style="pop", model="v6_1")
    assert sent["model"] == "V6_1"


@pytest.mark.parametrize(
    "kwargs, message",
    [
        ({"model": "V9"}, "Unknown model"),
        ({"title": "x" * 81}, "Title too long"),
        ({"style": "x" * 1001}, "Style too long"),
        ({"style": "x" * 201, "model": "V4"}, "Style too long"),
        ({"vocal_gender": "robot"}, "Invalid vocal gender"),
        ({"duration": 5}, "Duration must be between"),
        ({"duration": 60, "model": "V5"}, "Duration requires"),
        ({"max_mode": True, "model": "V5"}, "max_mode requires"),
        ({"style_weight": 1.5}, "style_weight must be between"),
        ({"variety": 5}, "variety must be between"),
        ({"title": None}, "requires both title and style"),
        ({"custom_mode": False, "weirdness": 0.5}, "Custom mode .* required for: weirdness"),
    ],
)
def test_generate_validation(client, monkeypatch, kwargs, message):
    capture_payload(client, monkeypatch)
    params = {"title": "Title", "style": "pop", **kwargs}
    with pytest.raises(SunoAPIError, match=message):
        client.generate_song("lyrics", **params)


def test_generate_prompt_limits(client, monkeypatch):
    capture_payload(client, monkeypatch)
    client.generate_song("x" * 5000, title="T", style="pop")
    with pytest.raises(SunoAPIError, match="Prompt too long"):
        client.generate_song("x" * 5001, title="T", style="pop")
    with pytest.raises(SunoAPIError, match="Prompt too long"):
        client.generate_song("x" * 3001, custom_mode=False)


# --- wait_for_completion ---

def responses(client, monkeypatch, *items):
    """Make get_status return the given responses one after another"""
    queue = list(items)
    monkeypatch.setattr(
        client, "get_status", lambda task_id: queue.pop(0) if len(queue) > 1 else queue[0]
    )


def test_wait_polls_until_final_files_exist(client, monkeypatch):
    responses(
        client, monkeypatch,
        status("PENDING"),
        {"code": 200, "data": None},
        status("TEXT_SUCCESS", STREAM),
        status("SUCCESS", FINAL),
    )
    urls, data = client.wait_for_completion("task-1")
    assert urls == ["https://cdn/a.mp3", "https://cdn/b.mp3"]
    assert data["status"] == "SUCCESS"


@pytest.mark.parametrize(
    "state", ["CREATE_TASK_FAILED", "GENERATE_AUDIO_FAILED", "SENSITIVE_WORD_ERROR", "FAILED"]
)
def test_wait_raises_on_failed_states(client, monkeypatch, state):
    responses(client, monkeypatch, status(state, errorMessage="the reason"))
    with pytest.raises(SunoAPIError, match=f"Generation failed: {state}: the reason"):
        client.wait_for_completion("task-1")


def test_wait_callback_exception_with_final_audio_succeeds(client, monkeypatch):
    responses(client, monkeypatch, status("CALLBACK_EXCEPTION", FINAL))
    urls, _ = client.wait_for_completion("task-1")
    assert len(urls) == 2


def test_wait_callback_exception_without_audio_fails(client, monkeypatch):
    responses(client, monkeypatch, status("CALLBACK_EXCEPTION"))
    with pytest.raises(SunoAPIError, match="CALLBACK_EXCEPTION"):
        client.wait_for_completion("task-1")


def test_wait_falls_back_to_stream_after_timeout(client, monkeypatch):
    responses(client, monkeypatch, status("TEXT_SUCCESS", STREAM))
    urls, _ = client.wait_for_completion("task-1", max_wait=-1)
    assert urls == ["https://cdn/stream/a"]


def test_wait_times_out(client, monkeypatch):
    responses(client, monkeypatch, status("PENDING"))
    with pytest.raises(SunoAPIError, match="Timeout"):
        client.wait_for_completion("task-1", max_wait=-1)


# --- cover ---

def cover_status(flag, images=None, **extra):
    return {"code": 200, "data": {"successFlag": flag, "response": {"images": images}, **extra}}


def test_generate_cover_reuses_existing_task(client, monkeypatch):
    monkeypatch.setattr(
        client.session, "request",
        lambda *a, **k: FakeResponse({"code": 400, "msg": "exists", "data": {"taskId": "cover-1"}}),
    )
    assert client.generate_cover("task-1") == "cover-1"


def test_generate_cover_raises_without_task_id(client, monkeypatch):
    monkeypatch.setattr(
        client.session, "request",
        lambda *a, **k: FakeResponse({"code": 400, "msg": "bad task", "data": None}),
    )
    with pytest.raises(SunoAPIError, match=r"bad task \(code 400\)"):
        client.generate_cover("task-1")


def test_get_cover_urls_polls_until_success(client, monkeypatch):
    queue = [cover_status(0), cover_status(2), cover_status(1, ["https://cdn/1.png"])]
    monkeypatch.setattr(client, "get_cover_status", lambda task_id: queue.pop(0))
    urls, _ = client.get_cover_urls("cover-1")
    assert urls == ["https://cdn/1.png"]


def test_get_cover_urls_raises_on_failure(client, monkeypatch):
    monkeypatch.setattr(
        client, "get_cover_status", lambda task_id: cover_status(3, errorMessage="nope")
    )
    with pytest.raises(SunoAPIError, match="Cover generation failed: nope"):
        client.get_cover_urls("cover-1")


# --- download ---

def test_download_failure_leaves_no_file(client, monkeypatch, tmp_path):
    def fail(*args, **kwargs):
        raise requests.exceptions.ConnectionError("offline")

    monkeypatch.setattr(requests, "get", fail)
    target = tmp_path / "song.mp3"
    with pytest.raises(SunoAPIError, match="offline"):
        client.download_audio("https://cdn/a.mp3", str(target))
    assert list(tmp_path.iterdir()) == []
