"""Common production scene intermediate representation (Scene IR, schema 1.0).

The IR lets different engines contribute assets to one scene/video: images,
video clips, SVG/HTML/canvas/3D sequences, transparent layers and audio, with
explicit time-based camera instructions, transitions, provenance and validation.
Engines are not assumed to read this format directly; translation adapters map
the IR to engine-specific requests.
"""

from __future__ import annotations

import re
import uuid
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from video_os.core import formats as fmt

SCENE_IR_SCHEMA_VERSION = "1.0"
EASINGS = ("linear", "ease_in", "ease_out", "ease_in_out")
EASE_NAMES = EASINGS
RESOLUTION_RE = re.compile(r"^(\d{2,5})x(\d{2,5})$")
ASPECT_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")
SHA256_RE = re.compile(r"^[a-f0-9]{64}$")
LAYER_KINDS = (
    "image", "video", "svg", "html", "transparent_video", "image_sequence",
    "3d_sequence", "audio", "text",
)
LAYER_KIND_TO_INPUT = {
    "image": "image",
    "video": "video",
    "svg": "svg",
    "html": "html",
    "transparent_video": "transparent_video",
    "image_sequence": "image_sequence",
    "3d_sequence": "blender_scene",
    "audio": "audio",
    "text": "text",
}


def _new_ir_id() -> str:
    return f"ir_{uuid.uuid4().hex[:12]}"


class CameraKeyframe(BaseModel):
    time_seconds: float = Field(ge=0)
    x: float = Field(ge=0, le=1)
    y: float = Field(ge=0, le=1)
    zoom: float = Field(gt=0, le=20)


class CameraInstruction(BaseModel):
    keyframes: list[CameraKeyframe] = Field(min_length=1)
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"

    @model_validator(mode="after")
    def _sorted_unique(self) -> "CameraInstruction":
        times = [k.time_seconds for k in self.keyframes]
        if any(b <= a for a, b in zip(times, times[1:])):
            raise ValueError("camera keyframes must be strictly increasing in time_seconds")
        return self


class AssetRef(BaseModel):
    uri: str = Field(min_length=1)
    checksum_sha256: Optional[str] = None
    mime_type: Optional[str] = None
    source_engine_id: Optional[str] = None
    width: Optional[int] = Field(default=None, ge=1)
    height: Optional[int] = Field(default=None, ge=1)

    @field_validator("checksum_sha256")
    @classmethod
    def _check_checksum(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not SHA256_RE.match(v):
            raise ValueError("checksum_sha256 must be a 64-character lowercase hex digest")
        return v


class CropBox(BaseModel):
    left: float = Field(default=0.0, ge=0, lt=1)
    top: float = Field(default=0.0, ge=0, lt=1)
    right: float = Field(default=0.0, ge=0, lt=1)
    bottom: float = Field(default=0.0, ge=0, lt=1)

    @model_validator(mode="after")
    def _check_crop(self) -> "CropBox":
        if self.left + self.right >= 1 or self.top + self.bottom >= 1:
            raise ValueError("crop leaves no visible area")
        return self


class LayerPosition(BaseModel):
    x: float = Field(default=0.5, ge=0, le=1)
    y: float = Field(default=0.5, ge=0, le=1)
    scale: float = Field(default=1.0, gt=0)
    rotation_degrees: float = 0.0
    crop: Optional[CropBox] = None
    fit: Literal["cover", "contain", "fill"] = "cover"
    opacity: float = Field(default=1.0, ge=0, le=1)


class EffectKeyframe(BaseModel):
    time_seconds: float = Field(ge=0)
    property: Literal["opacity", "scale", "x", "y"]
    value: float
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"


class Layer(BaseModel):
    layer_id: str = Field(min_length=1)
    kind: Literal["image", "video", "svg", "html", "transparent_video", "image_sequence", "3d_sequence", "audio", "text"]
    order: int = 0
    asset: Optional[AssetRef] = None
    source_engine_id: Optional[str] = None
    position: LayerPosition = Field(default_factory=LayerPosition)
    start_seconds: float = Field(default=0.0, ge=0)
    duration_seconds: float = Field(gt=0)
    blend_mode: Literal["normal", "screen", "multiply", "over"] = "normal"
    alpha_channel: Optional[bool] = None
    colour_space: Literal["srgb", "linear", "unknown"] = "unknown"
    keyframes: list[EffectKeyframe] = Field(default_factory=list)
    text: Optional[str] = None

    @model_validator(mode="after")
    def _check_content(self) -> "Layer":
        if self.kind == "text":
            if not self.text:
                raise ValueError("text layer requires text content")
        elif self.asset is None:
            raise ValueError(f"layer '{self.layer_id}' of kind '{self.kind}' requires an asset reference")
        if self.kind == "transparent_video" and self.alpha_channel is False:
            raise ValueError("transparent_video layer cannot declare alpha_channel=false")
        return self


class AudioTrack(BaseModel):
    track_id: str = Field(min_length=1)
    role: Literal["narration", "music", "sfx"]
    asset: AssetRef
    offset_seconds: float = Field(default=0.0, ge=0)
    duration_seconds: float = Field(gt=0)
    volume: float = Field(default=1.0, ge=0, le=1)
    fade_in_seconds: float = Field(default=0.0, ge=0)
    fade_out_seconds: float = Field(default=0.0, ge=0)
    ducking_under_narration: bool = False


class Transition(BaseModel):
    type: Literal["cut", "fade", "xfade", "wipe", "dissolve"] = "cut"
    duration_seconds: float = Field(default=0.0, ge=0)
    easing: Literal["linear", "ease_in", "ease_out", "ease_in_out"] = "ease_in_out"


class SceneProvenance(BaseModel):
    engine_id: Optional[str] = None
    adapter_id: Optional[str] = None
    stage_id: Optional[str] = None
    notes: list[str] = Field(default_factory=list)


class SceneOutputRequirements(BaseModel):
    format: str = "mp4"
    resolution: str = "1920x1080"
    aspect_ratio: str = "16:9"
    fps: int = Field(default=24, ge=1, le=120)
    video_codec: Optional[str] = None
    audio_codec: Optional[str] = None
    captions: bool = False

    @field_validator("format")
    @classmethod
    def _fmt(cls, v: str) -> str:
        if v not in fmt.OUTPUT_FORMATS:
            raise ValueError(f"unknown output format '{v}'")
        return v

    @field_validator("resolution")
    @classmethod
    def _res(cls, v: str) -> str:
        if not RESOLUTION_RE.match(v):
            raise ValueError("resolution must look like 1920x1080")
        return v

    @field_validator("aspect_ratio")
    @classmethod
    def _aspect(cls, v: str) -> str:
        if not ASPECT_RE.match(v):
            raise ValueError("aspect_ratio must look like 16:9")
        return v


class SceneIR(BaseModel):
    model_config = {"extra": "forbid"}

    schema_version: Literal["1.0"] = "1.0"
    ir_id: str = Field(default_factory=_new_ir_id)
    video_id: str = Field(min_length=1)
    scene_id: str = Field(min_length=1)
    title: str = ""
    duration_seconds: float = Field(gt=0, le=3600)
    fps: int = Field(default=24, ge=1, le=120)
    aspect_ratio: str = "16:9"
    resolution: str = "1920x1080"
    layers: list[Layer] = Field(default_factory=list)
    camera: Optional[CameraInstruction] = None
    audio: list[AudioTrack] = Field(default_factory=list)
    transition: Optional[Transition] = None
    provenance: SceneProvenance = Field(default_factory=SceneProvenance)
    output_requirements: SceneOutputRequirements = Field(default_factory=SceneOutputRequirements)
    validation_errors: list[str] = Field(default_factory=list)
    validation_warnings: list[str] = Field(default_factory=list)

    @field_validator("aspect_ratio")
    @classmethod
    def _aspect(cls, v: str) -> str:
        if not ASPECT_RE.match(v):
            raise ValueError("aspect_ratio must look like 16:9")
        return v

    @field_validator("resolution")
    @classmethod
    def _res(cls, v: str) -> str:
        if not RESOLUTION_RE.match(v):
            raise ValueError("resolution must look like 1920x1080")
        return v


class IRValidationReport(BaseModel):
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


def validate_scene_ir(scene: SceneIR, tolerance: float = 0.05) -> IRValidationReport:
    errors: list[str] = []
    warnings: list[str] = []

    if not scene.layers:
        errors.append("scene has no layers")

    orders = [layer.order for layer in scene.layers]
    if len(set(orders)) != len(orders):
        errors.append("layer order values must be unique")
    layer_ids = [layer.layer_id for layer in scene.layers]
    if len(set(layer_ids)) != len(layer_ids):
        errors.append("layer ids must be unique")

    for layer in scene.layers:
        end = layer.start_seconds + layer.duration_seconds
        if end > scene.duration_seconds + tolerance:
            errors.append(
                f"layer '{layer.layer_id}' ends at {end:.3f}s, beyond scene duration {scene.duration_seconds:.3f}s"
            )
        if layer.duration_seconds > scene.duration_seconds + tolerance:
            errors.append(f"layer '{layer.layer_id}' is longer than the scene")
        if layer.asset is not None:
            if layer.asset.checksum_sha256 is None:
                warnings.append(f"layer '{layer.layer_id}' asset has no checksum; archive integrity cannot be verified")
            if layer.source_engine_id is None and layer.asset.source_engine_id is None:
                warnings.append(f"layer '{layer.layer_id}' has no engine provenance")
            for kf in layer.keyframes:
                if kf.time_seconds > layer.duration_seconds + tolerance:
                    errors.append(
                        f"layer '{layer.layer_id}' keyframe at {kf.time_seconds}s exceeds layer duration"
                    )
            if layer.kind == "transparent_video" and layer.alpha_channel is None:
                warnings.append(f"layer '{layer.layer_id}' is transparent video but alpha_channel is not declared")
        if layer.kind == "video" and layer.asset is not None and layer.asset.mime_type and "mp4" not in layer.asset.mime_type and "webm" not in layer.asset.mime_type:
            warnings.append(f"layer '{layer.layer_id}' video mime type '{layer.asset.mime_type}' is unexpected")

    camera = scene.camera
    if camera is None:
        warnings.append("scene has no camera instruction; the compositor must choose a default")
    else:
        times = [k.time_seconds for k in camera.keyframes]
        if times[0] > tolerance:
            warnings.append(f"camera keyframes start at {times[0]}s, not at 0s")
        if times[-1] > scene.duration_seconds + tolerance:
            errors.append(
                f"camera keyframe at {times[-1]}s exceeds scene duration {scene.duration_seconds}s"
            )
        if times[-1] < scene.duration_seconds - tolerance:
            warnings.append("camera keyframes end before the scene ends; the last pose will be held")

    if scene.transition is not None:
        if scene.transition.duration_seconds > scene.duration_seconds + tolerance:
            errors.append("transition duration exceeds scene duration")
        if scene.transition.type != "cut" and scene.transition.duration_seconds <= 0:
            warnings.append("non-cut transition has zero duration; it will behave like a cut")
        if scene.transition.type == "cut" and scene.transition.duration_seconds > 0:
            warnings.append("cut transition has a non-zero duration; it will be ignored")

    track_ids = [t.track_id for t in scene.audio]
    if len(set(track_ids)) != len(track_ids):
        errors.append("audio track ids must be unique")
    for track in scene.audio:
        end = track.offset_seconds + track.duration_seconds
        if end > scene.duration_seconds + 0.5:
            warnings.append(f"audio track '{track.track_id}' extends {end - scene.duration_seconds:.2f}s past the scene")
        if track.asset.checksum_sha256 is None:
            warnings.append(f"audio track '{track.track_id}' asset has no checksum")

    m = RESOLUTION_RE.match(scene.resolution)
    a = ASPECT_RE.match(scene.aspect_ratio)
    if m and a:
        w, h = int(m.group(1)), int(m.group(2))
        ar_w, ar_h = int(a.group(1)), int(a.group(2))
        if abs((w / h) - (ar_w / ar_h)) > 0.02:
            warnings.append(
                f"resolution {scene.resolution} does not match aspect ratio {scene.aspect_ratio}"
            )

    if scene.provenance.engine_id is None:
        warnings.append("scene provenance has no engine_id")

    report = IRValidationReport(valid=not errors, errors=errors, warnings=warnings)
    scene.validation_errors = list(errors)
    scene.validation_warnings = list(warnings)
    return report


# --------------------------------------------------------------------------- camera presets

def camera_for_purpose(purpose: str, duration_seconds: float) -> CameraInstruction:
    """Time-based camera instruction for a narrative purpose.

    Keyframes are explicit (seconds, x, y, zoom). x/y are normalised focus points.
    """
    d = round(max(0.1, float(duration_seconds)), 3)
    p = (purpose or "").strip().lower()
    presets: dict[str, list[tuple[float, float, float, float]]] = {
        # (fraction of duration, x, y, zoom)
        "establishing": [(0.0, 0.5, 0.5, 1.12), (1.0, 0.5, 0.5, 1.0)],
        "establishing_wide": [(0.0, 0.5, 0.5, 1.06), (1.0, 0.5, 0.5, 1.0)],
        "character_reaction": [(0.0, 0.5, 0.5, 1.0), (1.0, 0.58, 0.42, 1.38)],
        "reveal": [(0.0, 0.35, 0.5, 1.15), (1.0, 0.65, 0.5, 1.15)],
        "detail_hold": [(0.0, 0.5, 0.5, 1.0), (0.45, 0.52, 0.48, 1.12), (1.0, 0.52, 0.48, 1.12)],
        "emotional_beat": [(0.0, 0.5, 0.5, 1.0), (1.0, 0.5, 0.48, 1.08)],
        "suspense": [(0.0, 0.5, 0.5, 1.0), (1.0, 0.52, 0.5, 1.28)],
        "explanation": [(0.0, 0.5, 0.5, 1.0), (1.0, 0.5, 0.5, 1.06)],
    }
    frames = presets.get(p, presets["explanation"])
    kfs = [CameraKeyframe(time_seconds=round(f * d, 3), x=x, y=y, zoom=z) for f, x, y, z in frames]
    # Guarantee strictly increasing times.
    for i in range(1, len(kfs)):
        if kfs[i].time_seconds <= kfs[i - 1].time_seconds:
            kfs[i].time_seconds = round(kfs[i - 1].time_seconds + 0.001, 3)
    return CameraInstruction(keyframes=kfs, easing="ease_in_out")


# --------------------------------------------------------------------------- translation adapters

class GenericEngineRequestAdapter:
    """Translates Scene IR into a normalised request dict for engine adapters.

    Engine-specific adapters can wrap or transform this dict into their own
    command line, API or file inputs. Engines are not assumed to accept the IR.
    """

    adapter_id = "generic-scene-ir"

    def translate(self, scene: SceneIR, engine_inputs: list[str]) -> dict[str, Any]:
        layer_kind_inputs = {
            LAYER_KIND_TO_INPUT.get(layer.kind, "text") for layer in scene.layers
        }
        unsupported = sorted(layer_kind_inputs - set(engine_inputs))
        return {
            "adapter_id": self.adapter_id,
            "scene_id": scene.scene_id,
            "video_id": scene.video_id,
            "title": scene.title,
            "duration_seconds": scene.duration_seconds,
            "fps": scene.fps,
            "resolution": scene.resolution,
            "aspect_ratio": scene.aspect_ratio,
            "layers": [
                {
                    "layer_id": layer.layer_id,
                    "kind": layer.kind,
                    "asset_uri": layer.asset.uri if layer.asset else None,
                    "checksum_sha256": layer.asset.checksum_sha256 if layer.asset else None,
                    "order": layer.order,
                    "start_seconds": layer.start_seconds,
                    "duration_seconds": layer.duration_seconds,
                    "position": layer.position.model_dump(),
                    "blend_mode": layer.blend_mode,
                    "alpha_channel": layer.alpha_channel,
                    "colour_space": layer.colour_space,
                    "text": layer.text,
                }
                for layer in scene.layers
            ],
            "camera": scene.camera.model_dump() if scene.camera else None,
            "audio": [track.model_dump() for track in scene.audio],
            "transition": scene.transition.model_dump() if scene.transition else None,
            "output_requirements": scene.output_requirements.model_dump(),
            "engine_id": scene.provenance.engine_id,
            "engine_inputs": list(engine_inputs),
            "unsupported_layer_kinds": unsupported,
        }
