from array import array
from hashlib import sha256
from importlib.util import module_from_spec, spec_from_file_location
from io import BytesIO
from pathlib import Path
import sys
import wave

from PIL import Image, ImageDraw
import pytest
from sqlalchemy import inspect

from video_os.core.creative_review import CreativeReview, sampled_observations
from video_os.core.kokoro_voice import chunks
from video_os.core.music_analysis import analyze_music
from video_os.db import CreativeReviewRow, SchemaRevision, create_session_factory


@pytest.fixture
def production_client():
    script = Path(__file__).resolve().parents[1] / ".claude/skills/production-director/scripts/video-os.py"
    spec = spec_from_file_location("video_os_client", script)
    client = module_from_spec(spec)
    spec.loader.exec_module(client)
    return client


def test_client_upload_stream_includes_content_length(tmp_path, monkeypatch, production_client):
    payload = tmp_path / "plate.jpg"
    payload.write_bytes(b"image payload")

    def open_request(request, timeout):
        assert request.get_header("Content-length") == str(payload.stat().st_size)
        assert request.data.read() == payload.read_bytes()
        return BytesIO(b'{"asset_id":"uploaded"}')

    monkeypatch.setenv("VIDEO_OS_OPERATOR_TOKEN", "test-token")
    monkeypatch.setattr(sys, "argv", ["video-os.py", "upload", "/api/channels/test/assets", str(payload),
                                      "--mime", "image/jpeg"])
    monkeypatch.setattr(production_client, "urlopen", open_request)
    production_client.main()


def test_client_download_retries_keep_existing_data(tmp_path, monkeypatch, production_client):
    destination = tmp_path / "export.mp4"
    unrelated_partial = tmp_path / "export.mp4.partial"
    unrelated_partial.write_bytes(b"someone else's transfer")
    body = b"verified export"
    checksum = sha256(body).hexdigest()
    monkeypatch.setattr(production_client, "request", lambda *_: BytesIO(body))

    with pytest.raises(SystemExit, match="checksum discrepancy"):
        production_client.download_artifact("/api/asset", "token", destination, "wrong")
    assert list(tmp_path.iterdir()) == [unrelated_partial]
    production_client.download_artifact("/api/asset", "token", destination, checksum)

    def unexpected_network(*_):
        pytest.fail("a verified download should be reused locally")

    monkeypatch.setattr(production_client, "request", unexpected_network)
    assert production_client.download_artifact("/api/asset", "token", destination, checksum)["sha256"] == checksum
    with pytest.raises(SystemExit, match="different file"):
        production_client.download_artifact("/api/asset", "token", destination, "wrong")
    assert destination.read_bytes() == body
    assert unrelated_partial.read_bytes() == b"someone else's transfer"


def test_reviews_migrate_an_existing_database(tmp_path):
    url = f"sqlite:///{tmp_path / 'existing.db'}"
    sessions = create_session_factory(url)
    with sessions.begin() as session:
        session.delete(session.get(SchemaRevision, "0003-creative-reviews"))
        CreativeReviewRow.__table__.drop(session.connection())
    upgraded = create_session_factory(url)
    assert "creative_reviews" in inspect(upgraded.kw["bind"]).get_table_names()
    with upgraded() as session:
        assert session.get(SchemaRevision, "0003-creative-reviews") is not None


def test_pinned_speech_preprocessing_preserves_punctuation_and_pronunciation():
    lines = list(chunks('Aster waited... “Listen,” she said. Then came a second knock.', {"Aster": "As-ter"}))
    assert lines[0] == ("As-ter waited...", .34)
    joined = " ".join(line for line, _ in lines)
    assert "“Listen,” she said." in joined
    assert "second knock" in joined


def test_analyzes_periodic_pcm_fixture_as_rhythm_without_inventing_lyrics(tmp_path):
    path = tmp_path/"fixture.wav"
    data = array("h",[0])*(6000*8)
    for timestamp in range(0,len(data)-90,3000):
        for i in range(90):
            data[timestamp+i] = -14000 if i % 2 else 14000
    with wave.open(str(path),"wb") as stream:
        stream.setparams((1,2,6000,0,"NONE","not compressed"))
        stream.writeframes(data.tobytes())
    result = analyze_music(path)
    assert 110 <= result["tempo_bpm_estimate"] <= 125
    assert len(result["beats_seconds"]) >= 12
    assert "Unavailable" in result["lyrics_transcription"]


def test_sampled_activity_is_observation_and_requires_editorial_review(tmp_path):
    path = tmp_path/"sheet.png"
    img = Image.new("RGB",(400,116),"#25283f")
    ImageDraw.Draw(img).rectangle((200,0,399,115),fill="#f2f2df")
    img.save(path)
    result = sampled_observations(path,2,4)
    assert result["relative_luma_changes"][0]["luma_change"] > .6
    assert result["editorial_status"] == "needs_review"
    review = CreativeReview(artifact_sha256=sha256(b"verified export").hexdigest(), reviewer="assistant",
                            observed="contact_sheet", recommendation="needs_review",
                            findings=[{"area":"motion","finding":"The later sample is lighter in the second panel.","severity":"note","second":3}])
    assert review.findings[0].second == 3
