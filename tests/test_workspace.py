"""Exercise the production approval boundary and real FFmpeg output."""

from io import BytesIO
import json

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from video_os.api import create_app
from video_os.config import Settings
from video_os.container import Container
from video_os.core.speech import SpeechError


def test_kokoro_capabilities_survive_optional_polly_outage(container):
    class UnavailablePolly:
        def voices(self):
            raise SpeechError("Standard voices unavailable.")

    container.production.speech = UnavailablePolly()
    container.production.kokoro_verified = True
    response = TestClient(create_app(container=container)).get("/api/audio/capabilities")
    assert response.status_code == 200
    result = response.json()
    assert result["tts"]["enabled"] and not result["tts"]["available"]
    assert result["tts"]["voices"] == []
    assert result["kokoro"]["enabled"] and result["kokoro"]["target"] == "ec2_cpu"


def test_brief_creates_an_editable_plan_without_auto_approval(tmp_path):
    class DraftProvider:
        def generate(self, system, context):
            request = json.loads(context)
            assert request["channel"]["name"] == "Geometry Lab"
            assert "diagram" in request["available_visual_methods"]
            if "correction" in request:
                assert any("flow diagram" in item["problem"] for item in request["correction"])
                labels = ["Start", "Finish"]
            else:
                labels = ["Start"]
            return json.dumps({"title": "Read the diagram", "script": "Follow the labels.", "scenes": [{
                "beat": "Introduce a labeled flow", "seconds": 5, "purpose": "explanation",
                "graphic": {"title": "Read left to right", "method": "diagram", "labels": labels},
                "direction": "Hold the frame until the second label can be read.",
                "suggested_engines": ["packaged-pillow-art", "mock_manim"],
            }]})

    app = Container(Settings.from_env(home=tmp_path, hybrid_enabled=True))
    app.script_director.provider = DraftProvider()
    client = TestClient(create_app(container=app))
    assert client.post("/api/channels", json={"channel_id": "geometry-lab", "name": "Geometry Lab"}).status_code == 201
    result = client.post("/api/channels/geometry-lab/projects/from-brief", json={
        "brief": "Explain which direction a flow diagram should be read.",
        "duration_seconds": 5, "scene_count": 1,
    })
    assert result.status_code == 201, result.text
    job = result.json()
    assert job["status"] == "AWAITING_APPROVAL"
    assert job["request"]["scenes"][0]["suggested_engines"] == ["packaged-pillow-art"]
    assert job["plan"]["hybrid"]["strategy"]["scenes"][0]["method"] == "diagram"
    assert job["plan"]["voice_lines"] == []


def _image(color):
    stream = BytesIO()
    Image.new("RGB", (160, 90), color).save(stream, format="PNG")
    return stream.getvalue()


@pytest.mark.e2e
def test_channel_scoped_approved_production(container):
    client = TestClient(create_app(container=container))
    for channel in ("test-channel", "other-channel"):
        response = client.post("/api/channels", json={"channel_id": channel, "name": channel})
        assert response.status_code == 201, response.text

    base = "/api/channels/test-channel"
    assets = []
    for i, color in enumerate(["#125566", "#241e69"]):
        response = client.post(f"{base}/assets?name=scene-{i}.png", content=_image(color),
                               headers={"Content-Type": "image/png"})
        assert response.status_code == 201, response.text
        assets.append(response.json()["asset_id"])
    body = {
        "title": "Cut timing", "brief": "A two-shot test using independent image assets",
        "idempotency_key": "studio-test",
        "scenes": [{"beat": f"Scene {i}", "seconds": 1, "assets": [{"asset_id": asset_id}]}
                   for i, asset_id in enumerate(assets)],
    }
    response = client.post(f"{base}/projects", json=body)
    assert response.status_code == 201, response.text
    job = response.json()
    assert not container.production.work_once()
    assert client.post("/api/channels/other-channel/projects", json=body).status_code == 422
    assert client.post(f"{base}/projects", json={**body, "title": "Changed"}).status_code == 422
    assert client.post(f"{base}/projects", json=body).json()["id"] == job["id"]
    job_path = f"{base}/projects/{job['id']}"
    assert client.get(f"/api/channels/other-channel/projects/{job['id']}").status_code == 404
    assert client.post(f"{job_path}/control", json={"action": "approve", "plan_id": "wrong"}).status_code == 422
    assert client.post(f"{job_path}/control", json={"action": "approve", "plan_id": job["plan_id"]}).status_code == 200
    assert container.production.work_once()
    result = client.get(job_path).json()
    assert result["status"] == "COMPLETED", result
    assert result["result"]["qa"]["duration_seconds"] == pytest.approx(2, abs=0.05)
    asset_id = result["result"]["artifact"]["asset_id"]
    assert client.get(f"{base}/assets/{asset_id}").headers["content-type"] == "video/mp4"
    assert client.get(f"/api/channels/other-channel/assets/{asset_id}").status_code == 422


def test_explicit_direct_does_not_promote_mismatched_io(container):
    source = container.registry.get("story-to-handdrawn-video")
    target = container.registry.get("explainer-video")
    source = source.model_copy(update={"explicit_compatibility": {target.engine_id: "direct"}})
    result = container.compatibility.evaluate(source, target)
    assert result.raw_format_compatibility != "direct"
    assert result.compatibility != "direct"


def test_cancelled_cloud_attempt_keeps_reservation_until_usage_is_settled(container):
    from datetime import datetime, timezone
    from types import SimpleNamespace

    from sqlalchemy import select

    from video_os.core.production import ProductionError
    from video_os.db import CostRow, JobRow, PlanRow, WorkerRow

    profile = container.channels.list()[0]
    profile.monthly_budget_usd = 0.008
    container.channels.upsert(profile)
    service = container.production
    service.compute = SimpleNamespace(hourly_rate=0.0272)

    with container.session_factory.begin() as session:
        for job_id, status, plan_id in [("cancelled-job", "RUNNING", "plan-a"), ("followup-job", "AWAITING_APPROVAL", "plan-b")]:
            session.add(JobRow(
                id=job_id, status=status, plan_id=plan_id, channel_id=profile.channel_id,
                idempotency_key=job_id, execution_target="ec2_cpu",
                worker_id="cloud-attempt" if status == "RUNNING" else None,
            ))
            session.add(PlanRow(plan_id=plan_id, channel_id=profile.channel_id, job_id=job_id,
                                approved=status == "RUNNING", payload={"cost": {"incremental_compute_usd": 0.0077}}))
        session.add(WorkerRow(worker_id="cloud-attempt", job_id="cancelled-job", target="ec2_cpu",
                              state="running", instance_id="i-test-fixture"))

    service.control(profile.channel_id, "cancelled-job", "cancel", "operator")
    with pytest.raises(ProductionError, match="monthly compute budget"):
        service.control(profile.channel_id, "followup-job", "approve", "operator", "plan-b")

    with container.session_factory.begin() as session:
        worker = session.get(WorkerRow, "cloud-attempt")
        job = session.get(JobRow, "cancelled-job")
        now = datetime.now(timezone.utc)
        service._settle_worker(session, job, worker, now, 20, "stopped")
        service._settle_worker(session, job, worker, now, 30, "stopped")
    with container.session_factory() as session:
        [usage] = list(session.scalars(select(CostRow).where(CostRow.job_id == "cancelled-job")))
        assert usage.quantity == 60
        assert usage.amount_usd > 0


def test_narration_and_effects_have_a_bounded_mix(tmp_path):
    import wave

    from video_os.core.archive import probe_media
    from video_os.core.audio import mix_audio

    source = tmp_path / "source.wav"
    with wave.open(str(source), "wb") as tone:
        tone.setparams((1, 2, 16000, 0, "NONE", "not compressed"))
        tone.writeframes(b"\x00\x00" * 8000)
    options = {"role": "sfx", "offset_seconds": 0.25, "volume": 0.4, "ducking": True}
    output = mix_audio(source, [(options, source)], 1.5, tmp_path / "mix.wav")
    assert probe_media(output)["format"]["duration"] == pytest.approx(1.5, abs=0.03)
