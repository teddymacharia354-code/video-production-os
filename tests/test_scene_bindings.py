import json
from hashlib import sha256
from types import SimpleNamespace

import pytest

from video_os.config import Settings
from video_os.container import Container
from video_os.core.hybrid import COMPOSE, intermediate_specs
from video_os.core.kaggle_compute import KaggleGpu, KaggleWorkerError
from video_os.core.production import ProductionError, ProjectInput
from video_os.core.scene_engines import ART, CHART, SCENE_BINDINGS
from video_os.core.schemas import ChannelProfile


def test_kaggle_receipt_is_bound_to_media_and_assignment(tmp_path, monkeypatch):
    output = tmp_path / "output"
    output.mkdir()
    video = output / "scene.mp4"
    video.write_bytes(b"Example qualification bytes")
    payload = {"assignment": "approved-assignment", "resolution": "640x360", "duration": 2, "fps": 12}
    receipt = {"assignment": payload["assignment"], "sha256": sha256(video.read_bytes()).hexdigest(),
               "gpu": True, "device": "Tesla T4", "seconds": 11.5, "format": "mp4", "frames": 24}
    path = output / "receipt.json"
    path.write_text(json.dumps(receipt))
    monkeypatch.setattr("video_os.core.kaggle_compute.probe_media", lambda _: {
        "format": {"duration": 2}, "streams": [{"codec_type": "video", "codec_name": "h264", "width": 640, "height": 360}],
    })
    opened, evidence = KaggleGpu._verify(tmp_path, payload, "owner/qualification/1")
    assert opened == video and evidence["device"] == "Tesla T4"
    for change in ({"assignment": "another-assignment"}, {"frames": 23}, {"gpu": False}, {"sha256": "0" * 64}):
        path.write_text(json.dumps({**receipt, **change}))
        with pytest.raises(KaggleWorkerError, match="provenance or media validation"):
            KaggleGpu._verify(tmp_path, payload, "owner/qualification/1")


def test_auto_compute_compares_executable_scene_engines_and_orders_animated_stages(tmp_path):
    container = Container(Settings.from_env(home=tmp_path, hybrid_enabled=True))
    planner = container.production
    planner.compute = SimpleNamespace(hourly_rate=.03, max_seconds=900, runtime_key="qualified-test-bundle")
    manifest = json.loads((container.settings.seed_dir / "engines" / "matplotlib_animation.json").read_text())
    manifest.update(lifecycle_status="integrated", installed=True, available_for_selection=True, production_approved=True)
    manifest["evidence"].update(implementation_tested=True, integration_tested=True, evidence_level="integration_tested")
    manifest["integration"]["adapter_status"] = "installed"
    manifest["repository"]["commit"] = SCENE_BINDINGS[CHART].commit
    container.registry.register(manifest, source="test fixture", allow_approved=True, replace=True)
    channel = container.channels.create(ChannelProfile(channel_id="engines-test", name="Engine comparison"))
    data = [{"label": "First", "value": 4}, {"label": "Second", "value": 6}]
    request = ProjectInput(title="Demo", brief="Compare values", scenes=[
        {"beat": "Compare alternatives", "seconds": 3, "purpose": "explanation",
         "graphic": {"title": "Demo count", "chart": data, "labels": ["First", "Second"]}},
        {"beat": "Show a measurement", "seconds": 3, "purpose": "explanation",
         "graphic": {"title": "Other measurements", "method": "chart", "chart": data}},
    ])
    plan = planner.submit(channel, request, "test")["plan"]
    hybrid = plan["hybrid"]
    assert hybrid["recipe"]["resource_requirements"]["render_target"] == "ec2_cpu"
    assert [item["engine_id"] for item in hybrid["recipe"]["stages"]] == [CHART, CHART, COMPOSE]
    assert hybrid["recipe"]["stages"][1]["wait_for"] == ["art-scene-1"]
    assert any(s["scenes"][0]["engine"] == ART for s in hybrid["alternatives"])
    assert plan["scene_ir"][0]["layers"][0]["kind"] == "video"
    assert intermediate_specs(hybrid) == {"art-scene-1.mp4": "video/mp4", "art-scene-2.mp4": "video/mp4"}

    locked = request.model_copy(update={"compute": "bounded_cpu", "idempotency_key": "bounded-check"})
    with pytest.raises(ProductionError, match="temporary EC2 CPU worker"):
        planner.submit(channel, locked, "test")
