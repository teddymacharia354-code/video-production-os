"""Minimal local FFmpeg preview renderer for Scene IR.

This is NOT a production renderer. It proves that the common scene IR can drive a
real local render: per-scene image layers + time-based camera keyframes + xfade
transitions + optional external narration audio, encoded to H.264/AAC MP4.
"""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path
from typing import Any, Optional

from video_os.core.ir import SceneIR


class PreviewRenderError(Exception):
    pass


def ffmpeg_available() -> bool:
    return shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None


def _segment_expr(keyframes, prop: str, fps: int, total_frames: int) -> str:
    pts = [(round(k.time_seconds * fps), float(getattr(k, prop))) for k in keyframes]
    # Clamp to the scene frame range and keep strictly increasing frames.
    cleaned: list[tuple[int, float]] = []
    for n, v in pts:
        n = max(0, min(total_frames - 1, n))
        if cleaned and n <= cleaned[-1][0]:
            n = cleaned[-1][0] + 1
        if n <= total_frames - 1:
            cleaned.append((n, v))
    if not cleaned:
        return str(getattr(keyframes[-1], prop))
    if len(cleaned) == 1:
        return f"{cleaned[0][1]:.6f}"
    expr = f"{cleaned[-1][1]:.6f}"
    for (n0, v0), (n1, v1) in reversed(list(zip(cleaned, cleaned[1:]))):
        seg = f"({v0:.6f}+({v1:.6f}-{v0:.6f})*(on-{n0})/{max(1, n1 - n0)})"
        expr = f"if(lt(on,{n1}),{seg},{expr})"
    return expr


def _probe(path: str | Path) -> dict[str, Any]:
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-print_format", "json", "-show_streams", "-show_format", str(path)],
        capture_output=True, text=True, check=True,
    )
    return json.loads(out.stdout)


def render_scene_segment(scene: SceneIR, image_path: str | Path, out_path: str | Path) -> Path:
    """Render one scene from a single background image + optional alpha image + camera keyframes."""
    if not ffmpeg_available():
        raise PreviewRenderError("ffmpeg/ffprobe not found on PATH")
    image_path, out_path = Path(image_path), Path(out_path)
    if not image_path.exists():
        raise PreviewRenderError(f"scene image not found: {image_path}")
    width, height = (int(x) for x in scene.resolution.split("x"))
    fps = scene.fps
    duration = scene.duration_seconds
    total_frames = max(1, round(duration * fps))
    camera = scene.camera
    filter_chain: list[str] = [f"scale={width * 2}:{height * 2}:force_original_aspect_ratio=increase,crop={width * 2}:{height * 2}"]

    inputs: list[str] = ["-i", str(image_path)]
    if camera is not None:
        z = _segment_expr(camera.keyframes, "zoom", fps, total_frames)
        fx = _segment_expr(camera.keyframes, "x", fps, total_frames)
        fy = _segment_expr(camera.keyframes, "y", fps, total_frames)
        x_expr = f"max(0,min(iw-iw/zoom,iw*({fx})-iw/zoom/2))"
        y_expr = f"max(0,min(ih-ih/zoom,ih*({fy})-ih/zoom/2))"
        filter_chain.append(
            f"zoompan=z='{z}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={width}x{height}:fps={fps}"
        )
    else:
        filter_chain.append(f"fps={fps}")

    # Optional second layer (character png overlay) translated from IR layer order >= 1.
    overlays = [l for l in sorted(scene.layers, key=lambda l: l.order) if l.order > 0 and l.kind == "image" and l.asset]
    if overlays:
        overlay = overlays[0]
        ov_path = Path(overlay.asset.uri) if overlay.asset else None
        if ov_path and ov_path.exists():
            inputs += ["-loop", "1", "-framerate", str(fps), "-t", f"{duration}", "-i", str(ov_path)]
            pos = overlay.position
            # Scale overlay relative to canvas and composite at normalised focus point.
            scale_factor = max(0.05, min(1.0, pos.scale))
            ow = int(width * scale_factor)
            x = int(max(0, min(width - 1, pos.x * width - ow / 2)))
            y = int(max(0, min(height - 1, pos.y * height - ow / 2)))
            ov_filter = f"[1:v]scale={ow}:-1,format=rgba,colorchannelmixer=aa={pos.opacity:.3f}[ov]"
            graph = (
                f"[0:v]{','.join(filter_chain)}[base];"
                f"{ov_filter};[base][ov]overlay={x}:{y}:shortest=1,format=yuv420p[v]"
            )
        else:
            graph = f"[0:v]{','.join(filter_chain)},format=yuv420p[v]"
    else:
        graph = f"[0:v]{','.join(filter_chain)},format=yuv420p[v]"

    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *inputs,
        "-filter_complex", graph, "-map", "[v]", "-frames:v", str(total_frames),
        "-an", "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise PreviewRenderError(f"ffmpeg scene render failed: {res.stderr[-800:]}")
    return out_path


def render_scenes(scenes: list[SceneIR], image_paths: list[str | Path], out_path: str | Path,
                  audio_path: Optional[str | Path] = None, work_dir: Optional[str | Path] = None) -> dict[str, Any]:
    """Render scenes to one video with xfade transitions and optional narration audio."""
    if not ffmpeg_available():
        raise PreviewRenderError("ffmpeg/ffprobe not found on PATH")
    if not scenes:
        raise PreviewRenderError("no scenes to render")
    if len(scenes) != len(image_paths):
        raise PreviewRenderError("one image path is required per scene")
    out_path = Path(out_path)
    work = Path(work_dir) if work_dir else out_path.parent / "_segments"
    work.mkdir(parents=True, exist_ok=True)
    segments: list[Path] = []
    for i, (scene, img) in enumerate(zip(scenes, image_paths)):
        seg = work / f"segment_{i:02d}.mp4"
        render_scene_segment(scene, img, seg)
        segments.append(seg)
    if len(segments) == 1:
        total = scenes[0].duration_seconds
        args = ["-i", str(segments[0])]
        if audio_path:
            args += ["-i", str(audio_path)]
            fc = "[1:a]apad[a]"
            maps = ["-map", "0:v", "-map", "[a]"]
        else:
            fc = None
            maps = ["-map", "0:v"]
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args]
        if fc:
            cmd += ["-filter_complex", fc, *maps, "-t", f"{total:.3f}"]
        else:
            cmd += maps
        cmd += ["-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", str(out_path)]
    else:
        args: list[str] = []
        for seg in segments:
            args += ["-i", str(seg)]
        total = sum(s.duration_seconds for s in scenes)
        graph_parts: list[str] = []
        prev = "[0:v]"
        offset = 0.0
        for i in range(1, len(scenes)):
            trans = scenes[i].transition
            ttype = "fade"
            tdur = 0.4
            if trans is not None:
                ttype = "fade" if trans.type in {"xfade", "fade", "dissolve", "cut"} else "fade"
                tdur = max(0.05, trans.duration_seconds or 0.0)
            tdur = min(tdur, scenes[i - 1].duration_seconds * 0.45, scenes[i].duration_seconds * 0.45)
            offset += scenes[i - 1].duration_seconds - tdur
            out_label = f"[v{i}]"
            graph_parts.append(
                f"{prev}[{i}:v]xfade=transition={ttype}:duration={tdur:.3f}:offset={offset:.3f}{out_label}"
            )
            prev = out_label
            total -= tdur
        audio_idx = len(scenes)
        if audio_path:
            args += ["-i", str(audio_path)]
            graph_parts.append(f"[{audio_idx}:a]apad[a]")
            maps = ["-map", prev, "-map", "[a]"]
        else:
            maps = ["-map", prev]
        cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", *args,
               "-filter_complex", ";".join(graph_parts), *maps, "-t", f"{total:.3f}",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out_path)]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        raise PreviewRenderError(f"ffmpeg final render failed: {res.stderr[-800:]}")
    info = _probe(out_path)
    video_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "video"]
    audio_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    return {
        "output": str(out_path),
        "duration_seconds": float(info.get("format", {}).get("duration", 0.0)),
        "size_bytes": out_path.stat().st_size,
        "video_codec": video_streams[0].get("codec_name") if video_streams else None,
        "width": video_streams[0].get("width") if video_streams else None,
        "height": video_streams[0].get("height") if video_streams else None,
        "audio_codec": audio_streams[0].get("codec_name") if audio_streams else None,
        "has_audio": bool(audio_streams),
        "renderer": "preview_render (local ffmpeg, Scene IR)",
    }
