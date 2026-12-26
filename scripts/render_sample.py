"""Render a short local sample of the hybrid Scene IR pipeline to examples/out/sample_hybrid.mp4.

This is a preview renderer: it uses the local ffmpeg binary, synthetic placeholder illustrations
and a synthetic narration tone (not TTS, not real user narration). No external engine repo is
cloned, no cloud/paid service is called.
"""

from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "src"))

from PIL import Image, ImageDraw  # noqa: E402

from video_os.core.ir import AssetRef, AudioTrack, Layer, SceneIR, camera_for_purpose, validate_scene_ir  # noqa: E402
from video_os.core.preview_render import render_scenes  # noqa: E402

W, H = 1280, 720
FPS = 24
SCENE_SECONDS = 2.5
OUT_DIR = ROOT / "examples" / "out"
ASSET_DIR = OUT_DIR / "sample_assets"


def sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def gradient(path: Path, top, bottom, title: str, subtitle: str) -> Path:
    img = Image.new("RGB", (W, H), top)
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        d.line([(0, y), (W, y)], fill=tuple(int(top[i] + (bottom[i] - top[i]) * t) for i in range(3)))
    # Simple placeholder illustration: moon, hills, lighthouse.
    d.ellipse([W * 0.70, H * 0.10, W * 0.70 + 140, H * 0.10 + 140], fill=(250, 238, 200))
    d.polygon([(0, H), (W * 0.30, H * 0.58), (W * 0.62, H)], fill=(26, 52, 66))
    d.polygon([(W * 0.45, H), (W * 0.78, H * 0.66), (W, H)], fill=(18, 38, 52))
    d.rectangle([W * 0.22, H * 0.34, W * 0.27, H * 0.78], fill=(236, 232, 220))
    d.rectangle([W * 0.235, H * 0.30, W * 0.255, H * 0.36], fill=(255, 214, 120))
    d.text((60, 48), title, fill=(255, 255, 255))
    d.text((60, 76), subtitle, fill=(225, 235, 245))
    img.save(path)
    return path


def character(path: Path) -> Path:
    img = Image.new("RGBA", (300, 420), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.ellipse([95, 30, 205, 140], fill=(255, 200, 130, 255))
    d.rectangle([120, 140, 180, 260], fill=(64, 110, 200, 255))
    d.line([(120, 165), (55, 235)], fill=(255, 200, 130, 255), width=18)
    d.line([(180, 165), (245, 220)], fill=(255, 200, 130, 255), width=18)
    d.line([(135, 260), (110, 400)], fill=(40, 50, 80, 255), width=22)
    d.line([(165, 260), (190, 400)], fill=(40, 50, 80, 255), width=22)
    d.arc([112, 70, 188, 118], start=15, end=165, fill=(70, 35, 20, 255), width=6)
    img.save(path)
    return path


def narration_tone(path: Path, seconds: float = 5.0) -> Path:
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", f"sine=frequency=220:duration={seconds}", "-ar", "44100", str(path)],
        check=True, capture_output=True, text=True,
    )
    return path


def main() -> int:
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        print("ffmpeg/ffprobe not found; cannot render sample", file=sys.stderr)
        return 2
    OUT_DIR.mkdir(parents=True, exist_ok=True)
    ASSET_DIR.mkdir(parents=True, exist_ok=True)

    bg1 = gradient(ASSET_DIR / "scene_01.png", (24, 46, 76), (96, 150, 178),
                   "Scene 1 - establishing shot", "Illustrated story layer (placeholder asset)")
    bg2 = gradient(ASSET_DIR / "scene_02.png", (238, 166, 110), (64, 44, 88),
                   "Scene 2 - character reaction", "Illustrated story layer + character overlay")
    char = character(ASSET_DIR / "character_layer.png")
    tone = narration_tone(ASSET_DIR / "narration_tone.wav", seconds=SCENE_SECONDS * 2)

    scenes = []
    for i, (bg, purpose) in enumerate([(bg1, "establishing"), (bg2, "character_reaction")]):
        layers = [Layer(
            layer_id="illustration", kind="image", order=0, duration_seconds=SCENE_SECONDS,
            asset=AssetRef(uri=str(bg), checksum_sha256=sha256(bg), mime_type="image/png",
                           source_engine_id="story-to-handdrawn-video"),
            source_engine_id="story-to-handdrawn-video",
        )]
        if i == 1:
            layers.append(Layer(
                layer_id="character", kind="image", order=1, duration_seconds=SCENE_SECONDS,
                asset=AssetRef(uri=str(char), checksum_sha256=sha256(char), mime_type="image/png",
                               source_engine_id="cartoon-shorts-kit"),
                source_engine_id="cartoon-shorts-kit",
                position={"x": 0.30, "y": 0.62, "scale": 0.55, "fit": "contain"},
            ))
        scene = SceneIR(
            video_id="sample_hybrid_001", scene_id=f"scene_{i + 1:02d}",
            title="The old lighthouse" if i == 0 else "Mira climbs the stairs",
            duration_seconds=SCENE_SECONDS, fps=FPS, aspect_ratio="16:9", resolution=f"{W}x{H}",
            layers=layers, camera=camera_for_purpose(purpose, SCENE_SECONDS),
            transition={"type": "xfade", "duration_seconds": 0.5},
            provenance={"engine_id": "hyperframes", "stage_id": "camera_and_composition"},
            output_requirements={"format": "mp4", "resolution": f"{W}x{H}", "aspect_ratio": "16:9", "fps": FPS},
        )
        report = validate_scene_ir(scene)
        if not report.valid:
            raise SystemExit(f"scene IR invalid: {report.errors}")
        scenes.append(scene)

    scenes[0].audio = [AudioTrack(
        track_id="narration", role="narration", offset_seconds=0.0,
        duration_seconds=SCENE_SECONDS * 2,
        asset=AssetRef(uri=str(tone), checksum_sha256=sha256(tone), mime_type="audio/wav"),
    )]

    out = OUT_DIR / "sample_hybrid.mp4"
    result = render_scenes(scenes, [bg1, bg2], out, audio_path=tone, work_dir=OUT_DIR / "_segments")
    result["note"] = (
        "Local preview render from Scene IR using placeholder images and a synthetic tone as narration. "
        "No real catalogue engine was executed and no TTS was used."
    )
    (OUT_DIR / "sample_hybrid_report.json").write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
