from mutagen.id3 import ID3

from suno_cli.tags import extract_tags_from_metadata, set_id3_tags

DATA = {
    "status": "SUCCESS",
    "response": {
        "sunoData": [
            {"title": "One", "tags": "pop, cheerful", "imageUrl": "https://cdn/1.jpeg"},
            {"title": "One", "tags": "pop, cheerful", "image_url": "https://cdn/2.jpeg"},
        ]
    },
}


def test_extract_from_data_object():
    assert extract_tags_from_metadata(DATA) == {
        "title": "One",
        "genre": "pop, cheerful",
        "cover_url": "https://cdn/1.jpeg",
    }


def test_extract_from_full_status_response():
    assert extract_tags_from_metadata({"code": 200, "data": DATA})["title"] == "One"


def test_extract_per_variant():
    assert extract_tags_from_metadata(DATA, index=1)["cover_url"] == "https://cdn/2.jpeg"
    # Unknown variants fall back to the first one
    assert extract_tags_from_metadata(DATA, index=5)["cover_url"] == "https://cdn/1.jpeg"


def test_extract_without_audio_data():
    assert extract_tags_from_metadata({}) == {}
    assert extract_tags_from_metadata({"response": None}) == {}


def test_set_tags_on_file_without_id3_header(mp3_file, tmp_path):
    cover = tmp_path / "cover.png"
    cover.write_bytes(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)

    set_id3_tags(
        str(mp3_file), title="Title", artist="Artist", album="Album", genre="pop",
        year="2027", track_number=3, cover_file=str(cover),
    )

    tags = ID3(str(mp3_file))
    assert tags["TIT2"].text == ["Title"]
    assert tags["TPE1"].text == ["Artist"]
    assert tags["TALB"].text == ["Album"]
    assert tags["TCON"].text == ["pop"]
    assert tags["TRCK"].text == ["3"]
    assert tags.getall("APIC")[0].mime == "image/png"
