"""End-to-end hybrid production scenario.

Uses catalogue engines (not installed), the recipe system and a local Scene IR preview
renderer. No external repository, cloud resource or paid service is used.
"""

from __future__ import annotations

import hashlib
import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image, ImageDraw

from video_os.core.ir import (
    AssetRef,
    AudioTrack,
    GenericEngineRequestAdapter,
    Layer,
    SceneIR,
    camera_for_purpose,
    validate_scene_ir,
)
from video_os.core.recipes import Recipe, resolve_audio_plan

pytestmark = pytest.mark.e2e


def _sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _make_background(path: Path, size, top, bottom, label: str) -> Path:
    w, h = size
    img = Image.new("RGB", size, top)
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        color = tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3))
        draw.line([(0, y), (w, y)], fill=color)
    draw.ellipse([w * 0.58, h * 0.34, w * 0.78, h * 0.62], fill=(250, 235, 200))
    draw.polygon([(0, h), (w * 0.35, h * 0.62), (w * 0.6, h)], fill=(38, 70, 83))
    draw.text((24, 20), label, fill=(255, 255, 255))
    img.save(path)
    return path


def _make_character(path: Path, size=(180, 220)) -> Path:
    img = Image.new("RGBA", size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    draw.ellipse([50, 20, 130, 100], fill=(255, 196, 120, 255))
    draw.rectangle([72, 100, 108, 170], fill=(70, 110, 200, 255))
    draw.line([(72, 120), (30, 160)], fill=(255, 196, 120, 255), width=10)
    draw.line([(108, 120), (150, 150)], fill=(255, 196, 120, 255), width=10)
    draw.arc([70, 50, 110, 80], start=10, end=170, fill=(60, 30, 20, 255), width=4)
    img.save(path)
    return path


def _make_narration(path: Path, duration: float = 4.0) -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", f"sine=frequency=330:duration={duration}", "-ar", "44100", str(path)],
        check=True, capture_output=True, text=True,
    )
    return path


def test_hybrid_recipe_validation_and_scene_ir_construction(container):
    recipe = container.recipes.get("illustrated-story-hybrid")
    result = container.recipes.validate("illustrated-story-hybrid")
    assert result.valid, result.errors
    assert [s.engine_id or s.service_id for s in recipe.stages] == [
        "story-to-handdrawn-video", "cartoon-shorts-kit", "central-audio-service",
        "hyperframes", "media-encoder",
    ]
    edges = {(e["from_stage"], e["to_stage"]): e for e in result.compatibility_edges}
    # Most recent direct producer of the "video" token wins: the character clip feeds HyperFrames directly.
    assert edges[("character_animation", "camera_and_composition")]["compatibility"] == "direct"
    assert edges[("audio_composition", "camera_and_composition")]["compatibility"] == "direct"
    assert edges[("camera_and_composition", "final_encoding")]["compatibility"] == "direct"
    assert "cartoon-shorts-kit" in result.required_engines
    assert result.missing_engines == []
    # Engines exist in the catalogue and are not installed: the plan is a plan, not an execution claim.
    for eid in result.required_engines:
        e = container.registry.get(eid)
        assert e.installed is False and e.production_approved is False

    sha = "b" * 64
    scene = SceneIR(
        video_id="story_001",
        scene_id="scene_01",
        title="The old lighthouse",
        duration_seconds=2.0,
        fps=12,
        aspect_ratio="16:9",
        resolution="640x360",
        layers=[
            Layer(layer_id="illustration", kind="image", order=0, duration_seconds=2.0,
                  asset=AssetRef(uri="s3://production-archive/scene01.png", checksum_sha256=sha,
                                 mime_type="image/png", source_engine_id="story-to-handdrawn-video"),
                  source_engine_id="story-to-handdrawn-video"),
            Layer(layer_id="character", kind="image", order=1, duration_seconds=2.0,
                  asset=AssetRef(uri="s3://production-archive/character.png", checksum_sha256=sha,
                                 mime_type="image/png", source_engine_id="cartoon-shorts-kit"),
                  source_engine_id="cartoon-shorts-kit",
                  position={"x": 0.62, "y": 0.56, "scale": 0.6, "fit": "contain"}),
        ],
        camera=camera_for_purpose("character_reaction", 2.0),
        audio=[AudioTrack(track_id="narration", role="narration", duration_seconds=2.0,
                          asset=AssetRef(uri="s3://production-archive/narration.wav", checksum_sha256=sha,
                                         mime_type="audio/wav"))],
        transition={"type": "xfade", "duration_seconds": 0.25},
        provenance={"engine_id": "hyperframes", "stage_id": "camera_and_composition"},
        output_requirements={"format": "mp4", "resolution": "640x360", "aspect_ratio": "16:9", "fps": 12},
    )
    report = validate_scene_ir(scene)
    assert report.valid, report.errors
    adapter = GenericEngineRequestAdapter()
    request = adapter.translate(scene, ["video", "image", "html", "audio"])
    assert request["unsupported_layer_kinds"] == []
    assert len(request["layers"]) == 2
    assert request["camera"]["keyframes"][-1]["zoom"] > request["camera"]["keyframes"][0]["zoom"]


def test_external_narration_and_caption_policy_per_recipe(container):
    story = container.recipes.get("illustrated-story-hybrid")
    default = resolve_audio_plan(story)
    assert default.use_tts is True and default.use_external_narration is False and default.captions_enabled is False
    external = resolve_audio_plan(story, supplied_narration=True, captions_requested=False)
    assert external.use_external_narration is True and external.use_tts is False
    with_caps = resolve_audio_plan(story, supplied_narration=True, captions_requested=True)
    assert with_caps.use_external_narration is True and with_caps.use_tts is False
    assert with_caps.captions_enabled is True

    explainer = container.recipes.get("explainer-data-hybrid")
    assert explainer.tts.mode == "disabled"
    plan = resolve_audio_plan(explainer)
    assert plan.use_tts is False
    assert any("silent" in n or "supply narration externally" in n for n in plan.notes)
    assert resolve_audio_plan(explainer, captions_requested=True).captions_enabled is True


def test_mock_gpu_hybrid_recipe_resource_rules(container):
    recipe = container.recipes.get("mock-cinematic-gpu-hybrid")
    res = container.recipes.validate("mock-cinematic-gpu-hybrid")
    assert res.valid, res.errors
    assert recipe.resource_requirements.render_target == "ec2_gpu"
    assert recipe.resource_requirements.gpu_required is True

    data = recipe.model_dump(mode="json")
    data["recipe_id"] = "mock-cinematic-cpu-misconfigured"
    data["resource_requirements"] = {
        "render_target": "local_cpu", "cpu_cores_min": 2, "ram_gb_min": 4,
        "gpu_required": False, "vram_gb_min": 0, "storage_gb_min": 5,
    }
    bad = Recipe(**data)
    bad_res = container.recipes.validator.validate(bad)
    assert bad_res.valid is False
    assert any("requires a GPU" in e for e in bad_res.errors)


def test_e2e_hybrid_sample_render(container, tmp_path):
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        pytest.skip("ffmpeg/ffprobe not available locally; sample render skipped (plan validation above still ran)")

    from video_os.core.preview_render import render_scenes

    size = (640, 360)
    bg1 = _make_background(tmp_path / "scene1.png", size, (28, 52, 84), (88, 140, 170), "Scene 1 - establishing")
    bg2 = _make_background(tmp_path / "scene2.png", size, (240, 170, 110), (60, 40, 80), "Scene 2 - reaction")
    character = _make_character(tmp_path / "character.png")
    narration = _make_narration(tmp_path / "user_narration.wav", duration=4.0)

    scenes = []
    for i, (bg, purpose, label) in enumerate([
        (bg1, "establishing", "The lighthouse stood alone"),
        (bg2, "character_reaction", "Mira climbed the stairs"),
    ]):
        layers = [
            Layer(layer_id="bg", kind="image", order=0, duration_seconds=2.0,
                  asset=AssetRef(uri=str(bg), checksum_sha256=_sha256(bg), mime_type="image/png",
                                 source_engine_id="story-to-handdrawn-video"),
                  source_engine_id="story-to-handdrawn-video"),
        ]
        if i == 1:
            layers.append(Layer(
                layer_id="character", kind="image", order=1, duration_seconds=2.0,
                asset=AssetRef(uri=str(character), checksum_sha256=_sha256(character),
                               mime_type="image/png", source_engine_id="cartoon-shorts-kit"),
                source_engine_id="cartoon-shorts-kit",
                position={"x": 0.62, "y": 0.56, "scale": 0.55, "fit": "contain"},
            ))
        scene = SceneIR(
            video_id="e2e_story", scene_id=f"scene_{i + 1:02d}", title=label,
            duration_seconds=2.0, fps=12, aspect_ratio="16:9", resolution="640x360",
            layers=layers, camera=camera_for_purpose(purpose, 2.0),
            transition={"type": "xfade", "duration_seconds": 0.3},
            provenance={"engine_id": "hyperframes", "stage_id": "camera_and_composition"},
            output_requirements={"format": "mp4", "resolution": "640x360", "aspect_ratio": "16:9", "fps": 12},
        )
        assert validate_scene_ir(scene).valid
        scenes.append(scene)

    # External narration is attached to the scene IR (no TTS step is invoked).
    scenes[0].audio = [AudioTrack(
        track_id="narration", role="narration", offset_seconds=0.0, duration_seconds=4.0,
        asset=AssetRef(uri=str(narration), checksum_sha256=_sha256(narration), mime_type="audio/wav"),
    )]

    output = tmp_path / "hybrid_sample.mp4"
    result = render_scenes(scenes, [bg1, bg2], output, audio_path=narration, work_dir=tmp_path / "segments")
    assert output.exists() and output.stat().st_size > 10_000
    assert result["video_codec"] == "h264"
    assert result["audio_codec"] == "aac"
    assert result["has_audio"] is True
    assert (result["width"], result["height"]) == (640, 360)
    assert 3.0 <= result["duration_seconds"] <= 4.3  # 2 + 2 - 0.3 transition ≈ 3.7s
    assert result["renderer"].startswith("preview_render")
