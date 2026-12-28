
import httpx
import pytest

from video_os.config import Settings
from video_os.container import Container
from video_os.core.aura import AuraProjection
from video_os.core.hybrid import ART, COMPOSE
from video_os.core.production import ProductionError, ProjectInput
from video_os.core.schemas import ChannelProfile
from video_os.core.vidiq import VidIQError, VidIQRequest, VidIQResearch


def test_vidiq_discovers_and_dispatches_read_only_tool():
    calls = []
    keywords = {"name": "provider_keyword_research_v2", "description": "Keyword research",
                "annotations": {"readOnlyHint": True},
                "inputSchema": {"properties": {key: {} for key in ("keyword", "includeRelated", "mode", "limit")}}}
    mutate = {**keywords, "name": "keyword_research_write", "annotations": {"readOnlyHint": False}}

    def handler(request):
        assert request.headers["Authorization"] == "Bearer fixture"
        if request.method == "DELETE":
            assert request.headers["Mcp-Session-Id"] == "session-fixture"
            return httpx.Response(200)
        import json
        payload = json.loads(request.content)
        calls.append(payload["method"])
        if payload["method"] == "initialize":
            return httpx.Response(200, headers={"Mcp-Session-Id": "session-fixture"}, json={
                "jsonrpc": "2.0", "id": 1, "result": {"protocolVersion": "2025-06-18"},
            })
        assert request.headers["Mcp-Session-Id"] == "session-fixture"
        if payload["method"] == "notifications/initialized":
            return httpx.Response(202)
        if payload["method"] == "tools/list":
            return httpx.Response(200, json={"id": 1, "result": {"tools": [mutate, keywords]}})
        assert payload["params"]["name"] == keywords["name"]
        assert payload["params"]["arguments"]["keyword"] == "geometry"
        return httpx.Response(200, headers={"Content-Type": "text/event-stream"}, text=(
            'data: {"id":1,"result":{"structuredContent":{"keywords":["geometry"],"creditsUsed":5,'
            '"tokenEcho":"fixture"}}}\n\n'
        ))

    provider = VidIQResearch("fixture", httpx.MockTransport(handler))
    response = provider.query(VidIQRequest(operation="keywords", topic="geometry"))
    assert response["credits_used"] == 5
    assert response["result"]["tokenEcho"] == "[redacted]"
    assert calls == ["initialize", "notifications/initialized", "tools/list", "tools/call"]


@pytest.mark.parametrize("failure, expected", [(401, 403), (429, 429), ("timeout", 504)])
def test_vidiq_provider_failures(failure, expected):
    def handler(request):
        if failure == "timeout":
            raise httpx.ReadTimeout("sensitive test payload", request=request)
        return httpx.Response(failure, text="sensitive test payload")

    v = VidIQResearch("fixture", httpx.MockTransport(handler))
    with pytest.raises(VidIQError) as exc:
        v.query(VidIQRequest(operation="keywords", topic="geometry"))
    assert exc.value.status == expected
    assert "sensitive test payload" not in str(exc.value)


def test_aura_failure_does_not_stop_local_planning(tmp_path):
    from neo4j.exceptions import ServiceUnavailable

    class FailedDriver:
        def session(self, **values):
            raise ServiceUnavailable("sensitive fixture")

    settings = Settings.from_env(home=tmp_path, neo4j_mode="live", neo4j_uri="neo4j+s://sample.databases.neo4j.io",
                                 neo4j_user="fixture", neo4j_password="fixture")
    c = Container(settings)
    c.graph.aura = AuraProjection(settings, driver=FailedDriver())
    assert not c.graph.status()["connected_to_neo4j"]
    ids, source = c.graph.capability_engines(["map_animation"])
    assert "map-shorts" in ids and source == "local projection"


@pytest.mark.e2e
def test_approved_hybrid_strategy_executes_and_learns(tmp_path):
    c = Container(Settings.from_env(home=tmp_path, hybrid_enabled=True))
    profile = c.channels.create(ChannelProfile(channel_id="geometry-shorts", name="Geometry"))
    body = {
        "title": "What if we could look through a cube?", "brief": "Explain how a cube is built and viewed in perspective.",
        "scenes": [
            {"beat": "Inspect the cube geometry", "seconds": 1.5, "purpose": "object_focus",
             "graphic": {"title": "The cube", "method": "wireframe", "labels": ["View from above"]}},
            {"beat": "Show the process", "seconds": 1.5,
             "graphic": {"title": "From a square to a cube", "labels": ["Draw", "Extrude", "Connect"]}},
        ],
    }
    prepared = c.production.submit(profile, ProjectInput(**body), "test")
    plan = prepared["plan"]["hybrid"]
    assert len(plan["alternatives"]) >= 2
    assert prepared["request"]["scenes"][0]["graphic"]["method"] == "wireframe"
    assert {task["method"] for task in plan["tasks"].values()} >= {"wireframe", "diagram"}
    assert not c.production.work_once()
    c.production.control(profile.channel_id, prepared["id"], "approve", "test", prepared["plan_id"])
    assert c.production.work_once()
    completed = c.production.get(profile.channel_id, prepared["id"])
    assert completed["status"] == "COMPLETED", completed.get("error")
    assert set(completed["result"]["qa"]["executed_engines"]) == {ART, COMPOSE}
    assert len(completed["result"]["qa"]["generated_assets"]) == 2
    c.production.feedback(profile.channel_id, prepared["id"], 5, "The graph made the steps clearer.")
    next_plan = c.production.submit(profile, ProjectInput(**body), "test")["plan"]["hybrid"]
    assert next_plan["strategy"]["scenes"][0]["factors"]["feedback_samples"] == 1

    body["scenes"][0]["capability_hints"] = ["3d_character_animation"]
    hints = c.production.submit(profile, ProjectInput(**body), "test")["plan"]["hybrid"]["candidates"]
    animation = next(item for item in hints if item["id"] == "claude-3d-animated-shorts")
    assert "3d_character_animation" in animation["matched"] and animation["blocked"]
    body["scenes"][0]["locked_engine"] = "claude-3d-animated-shorts"
    with pytest.raises(ProductionError):
        c.production.submit(profile, ProjectInput(**body), "test")
    del body["scenes"][0]["locked_engine"]
    profile.disallowed_engines = [ART]
    with pytest.raises(ProductionError, match="disallowed"):
        c.production.submit(profile, ProjectInput(**body), "test")


def test_trending_uses_discovered_date_format():
    import datetime

    fields = {
        "titleQuery": {}, "videoFormat": {"enum": ["long", "short"]},
        "videoPublishedAfter": {"format": "date"}, "sortBy": {"enum": ["recentVph"]},
    }
    tool = {"inputSchema": {"properties": fields, "required": ["videoFormat"]}}
    args = VidIQResearch._arguments(VidIQRequest(operation="trends", topic="geometry", duration="long"), tool)
    assert datetime.date.fromisoformat(args["videoPublishedAfter"])
    assert args["titleQuery"] == "geometry" and args["sortBy"] == "recentVph"


@pytest.mark.e2e
def test_supplied_vocal_and_instrumental_stems_are_distinct(tmp_path):
    import wave

    c = Container(Settings.from_env(home=tmp_path, hybrid_enabled=True))
    channel = c.channels.create(ChannelProfile(channel_id="music-verification", name="Music"))
    stem = tmp_path / "fixture.wav"
    with wave.open(str(stem), "wb") as media:
        media.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        media.writeframes(b"\x00\x00" * 8000)
    vocals = c.archive.publish(channel.channel_id, "vocal-fixture.wav", "audio/wav", stem)["asset_id"]
    instrumental = c.archive.publish(channel.channel_id, "instrumental-fixture.wav", "audio/wav", stem)["asset_id"]
    narration = c.archive.publish(channel.channel_id, "narration-fixture.wav", "audio/wav", stem)["asset_id"]
    job = c.production.submit(channel, ProjectInput(
        title="Music edit verification", brief="Align independently supplied tracks with an original picture.",
        scenes=[{"beat": "Opening", "seconds": 2, "graphic": {"method": "card", "title": "Opening"}}],
        narration=narration, soundtracks=[
            {"role": "instrumental", "asset_id": instrumental, "offset_seconds": 0.1},
            {"role": "vocals", "asset_id": vocals, "offset_seconds": 0.4},
        ],
    ), "test")
    assert [track["arrangement_role"] for track in job["plan"]["soundtracks"]] == ["instrumental", "vocals"]
    assert job["plan"]["narration"] == narration and not job["plan"]["voice_lines"]
    c.production.control(channel.channel_id, job["id"], "approve", "test", job["plan_id"])
    c.production.work_once()
    done = c.production.get(channel.channel_id, job["id"])
    assert done["status"] == "COMPLETED" and done["result"]["qa"]["has_audio"]
