"""Scene IR schema, validation, camera presets and translation adapter tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_os.core.ir import (
    AssetRef,
    AudioTrack,
    CameraInstruction,
    CameraKeyframe,
    GenericEngineRequestAdapter,
    Layer,
    SceneIR,
    camera_for_purpose,
    validate_scene_ir,
)

VALID_SHA = "a" * 64


def _asset(uri="s3://production-archive/x.png", engine="story-to-handdrawn-video"):
    return AssetRef(uri=uri, checksum_sha256=VALID_SHA, mime_type="image/png", source_engine_id=engine)


def _scene(**overrides) -> SceneIR:
    data = dict(
        video_id="video_1",
        scene_id="scene_1",
        title="Opening",
        duration_seconds=4.0,
        fps=24,
        aspect_ratio="16:9",
        resolution="1280x720",
        layers=[
            Layer(layer_id="bg", kind="image", order=0, asset=_asset(), source_engine_id="story-to-handdrawn-video",
                  start_seconds=0.0, duration_seconds=4.0),
            Layer(layer_id="character", kind="image", order=1,
                  asset=_asset("s3://production-archive/char.png", "cartoon-shorts-kit"),
                  source_engine_id="cartoon-shorts-kit", start_seconds=0.0, duration_seconds=4.0,
                  position={"x": 0.62, "y": 0.55, "scale": 0.8, "fit": "contain"}),
        ],
        camera=camera_for_purpose("character_reaction", 4.0),
        audio=[
            AudioTrack(track_id="narration", role="narration",
                       asset=AssetRef(uri="file://narration.wav", checksum_sha256=VALID_SHA, mime_type="audio/wav"),
                       offset_seconds=0.0, duration_seconds=4.0, volume=1.0),
        ],
        transition={"type": "xfade", "duration_seconds": 0.4},
        provenance={"engine_id": "hyperframes", "stage_id": "camera_and_composition"},
        output_requirements={"format": "mp4", "resolution": "1280x720", "aspect_ratio": "16:9", "fps": 24},
    )
    data.update(overrides)
    return SceneIR(**data)


def test_valid_scene_ir_passes_validation():
    scene = _scene()
    report = validate_scene_ir(scene)
    assert report.valid is True
    assert report.errors == []
    assert scene.schema_version == "1.0"
    assert scene.camera.keyframes[0].time_seconds == 0.0
    assert scene.camera.keyframes[-1].time_seconds == 4.0
    assert scene.provenance.engine_id == "hyperframes"


def test_camera_keyframes_must_be_ordered_and_in_range():
    with pytest.raises(ValidationError):
        CameraInstruction(keyframes=[
            CameraKeyframe(time_seconds=2.0, x=0.5, y=0.5, zoom=1.2),
            CameraKeyframe(time_seconds=1.0, x=0.5, y=0.5, zoom=1.0),
        ])
    with pytest.raises(ValidationError):
        CameraInstruction(keyframes=[CameraKeyframe(time_seconds=0.0, x=1.5, y=0.5, zoom=1.0)])
    with pytest.raises(ValidationError):
        CameraInstruction(keyframes=[CameraKeyframe(time_seconds=0.0, x=0.5, y=0.5, zoom=0)])
    with pytest.raises(ValidationError):
        CameraInstruction(keyframes=[])


def test_camera_keyframe_beyond_scene_duration_is_an_error():
    scene = _scene(camera=CameraInstruction(keyframes=[
        CameraKeyframe(time_seconds=0.0, x=0.5, y=0.5, zoom=1.0),
        CameraKeyframe(time_seconds=5.0, x=0.6, y=0.4, zoom=1.3),
    ]))
    report = validate_scene_ir(scene)
    assert report.valid is False
    assert any("camera keyframe" in e for e in report.errors)


def test_layer_beyond_scene_duration_and_duplicate_order():
    bad_layer = Layer(layer_id="long", kind="image", order=3, asset=_asset(), duration_seconds=5.0)
    scene = _scene(layers=[bad_layer])
    report = validate_scene_ir(scene)
    assert report.valid is False
    assert any("beyond scene duration" in e for e in report.errors)

    a = Layer(layer_id="a", kind="image", order=0, asset=_asset(), duration_seconds=3.0)
    b = Layer(layer_id="b", kind="image", order=0, asset=_asset(), duration_seconds=3.0)
    report2 = validate_scene_ir(_scene(layers=[a, b]))
    assert report2.valid is False
    assert any("order" in e for e in report2.errors)


def test_asset_checksum_validation():
    with pytest.raises(ValidationError):
        AssetRef(uri="x.png", checksum_sha256="not-a-checksum")
    with pytest.raises(ValidationError):
        AssetRef(uri="", checksum_sha256=VALID_SHA)


def test_missing_checksum_is_a_warning_not_an_error():
    layer = Layer(layer_id="bg", kind="image", order=0,
                  asset=AssetRef(uri="x.png", source_engine_id="story-to-handdrawn-video"), duration_seconds=4.0)
    scene = _scene(layers=[layer])
    report = validate_scene_ir(scene)
    assert report.valid is True
    assert any("no checksum" in w for w in report.warnings)


def test_empty_layers_is_invalid_and_text_layer_requires_text():
    report = validate_scene_ir(_scene(layers=[]))
    assert report.valid is False
    assert any("no layers" in e for e in report.errors)
    with pytest.raises(ValidationError):
        Layer(layer_id="t", kind="text", order=0, duration_seconds=1.0)
    with pytest.raises(ValidationError):
        Layer(layer_id="img", kind="image", order=0, duration_seconds=1.0)  # no asset
    with pytest.raises(ValidationError):
        Layer(layer_id="tv", kind="transparent_video", order=0, asset=_asset(), duration_seconds=1.0,
              alpha_channel=False)


def test_transparent_video_layer_and_provenance_warnings():
    layer = Layer(layer_id="tv", kind="transparent_video", order=0, asset=_asset(), duration_seconds=4.0)
    scene = _scene(layers=[layer], provenance={})
    # Layer requires duration <= scene duration; 4.0 == 4.0 ok
    report = validate_scene_ir(scene)
    assert report.valid is True
    assert any("alpha_channel" in w for w in report.warnings)
    assert any("engine_id" in w for w in report.warnings)


def test_transition_and_audio_track_warnings():
    scene = _scene(transition={"type": "cut", "duration_seconds": 0.5})
    report = validate_scene_ir(scene)
    assert report.valid is True
    assert any("cut" in w for w in report.warnings)
    scene2 = _scene(audio=[AudioTrack(track_id="m", role="music",
                                      asset=AssetRef(uri="m.wav", checksum_sha256=VALID_SHA),
                                      offset_seconds=3.5, duration_seconds=2.0)])
    report2 = validate_scene_ir(scene2)
    assert report2.valid is True
    assert any("past the scene" in w for w in report2.warnings)


def test_camera_presets_are_explicit_and_time_based():
    for purpose in ("establishing", "character_reaction", "reveal", "detail_hold", "emotional_beat",
                    "suspense", "explanation", "something-else"):
        cam = camera_for_purpose(purpose, 5.0)
        assert cam.keyframes[0].time_seconds == 0.0
        assert cam.keyframes[-1].time_seconds == 5.0
        times = [k.time_seconds for k in cam.keyframes]
        assert times == sorted(times) and len(set(times)) == len(times)
        assert all(k.zoom > 0 and 0 <= k.x <= 1 and 0 <= k.y <= 1 for k in cam.keyframes)
    zoom_in = camera_for_purpose("character_reaction", 4.0)
    assert zoom_in.keyframes[-1].zoom > zoom_in.keyframes[0].zoom
    wide = camera_for_purpose("establishing", 4.0)
    assert wide.keyframes[-1].zoom < wide.keyframes[0].zoom


def test_translation_adapter_produces_engine_request():
    scene = _scene()
    adapter = GenericEngineRequestAdapter()
    request = adapter.translate(scene, ["video", "image", "html", "audio"])
    assert request["adapter_id"] == "generic-scene-ir"
    assert request["scene_id"] == "scene_1"
    assert len(request["layers"]) == 2
    assert request["camera"]["keyframes"][0]["zoom"] == 1.0
    assert request["audio"][0]["role"] == "narration"
    assert request["unsupported_layer_kinds"] == []
    partial = adapter.translate(scene, ["video"])
    assert partial["unsupported_layer_kinds"] == ["image"]


def test_scene_ir_rejects_unknown_fields_and_formats():
    with pytest.raises(ValidationError):
        SceneIR(video_id="v", scene_id="s", duration_seconds=2.0, unknown_field=1)
    with pytest.raises(ValidationError):
        SceneIR(video_id="v", scene_id="s", duration_seconds=2.0, output_requirements={"format": "mp5"})
    with pytest.raises(ValidationError):
        SceneIR(video_id="v", scene_id="s", duration_seconds=0)
