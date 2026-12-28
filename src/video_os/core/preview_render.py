"""Minimal local FFmpeg preview renderer for Scene IR.

This is NOT a production renderer. It proves that the common scene IR can drive a
real local render: per-scene image layers + time-based camera keyframes + xfade
transitions + optional external narration audio, encoded to H.264/AAC MP4.
"""

from __future__ import annotations

import subprocess
from pathlib import Path
from typing import Any, Optional

import imageio_ffmpeg
from PIL import Image, ImageOps

from video_os.core.archive import probe_media
from video_os.core.ir import SceneIR
from video_os.core.motion import render_motion


class PreviewRenderError(Exception):
    pass


def ffmpeg_available() -> bool:
    try:
        return Path(imageio_ffmpeg.get_ffmpeg_exe()).is_file()
    except RuntimeError:
        return False


def _segment_expr(keyframes, prop: str, fps: int, total_frames: int, easing: str) -> str:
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
        t = f"max(0,min(1,(on-{n0})/{n1 - n0}))"
        if easing == "ease_in":
            t = f"pow({t},2)"
        elif easing == "ease_out":
            t = f"(1-pow(1-{t},2))"
        elif easing == "ease_in_out":
            t = f"({t}*{t}*(3-2*{t}))"
        seg = f"({v0:.6f}+({v1:.6f}-{v0:.6f})*{t})"
        expr = f"if(lt(on,{n1}),{seg},{expr})"
    return expr


def render_scene_segment(scene: SceneIR, image_path: str | Path, out_path: str | Path) -> Path:
    """Render one scene from a single background image + optional alpha image + camera keyframes."""
    if not ffmpeg_available():
        raise PreviewRenderError("ffmpeg/ffprobe not found on PATH")
    image_path, out_path = Path(image_path), Path(out_path)
    if not image_path.exists():
        raise PreviewRenderError(f"scene asset not found: {image_path}")
    if any(layer.kind == "video" or layer.keyframes or layer.start_seconds for layer in scene.layers):
        try:
            return render_motion(scene, out_path)
        except subprocess.CalledProcessError as error:
            raise PreviewRenderError("FFmpeg motion composition failed: " + error.stderr.decode(errors="replace")[-800:]) from None
    width, height = (int(x) for x in scene.resolution.split("x"))
    fps = scene.fps
    duration = scene.duration_seconds
    total_frames = max(1, round(duration * fps))
    camera = scene.camera
    # Composite all still layers onto an oversized canvas before moving the camera.
    canvas = Image.new("RGBA", (width * 2, height * 2), (0, 0, 0, 255))
    for index, layer in enumerate(sorted(scene.layers, key=lambda item: item.order)):
        if layer.kind != "image" or layer.keyframes or layer.start_seconds != 0 or abs(
            layer.duration_seconds - duration
        ) > 0.05 or layer.blend_mode not in {"normal", "over"}:
            raise PreviewRenderError("This image renderer needs full-scene still layers with normal blending")
        source = image_path if index == 0 else Path(layer.asset.uri)
        position = layer.position
        if position.scale > 3:
            raise PreviewRenderError("Image scale is limited to 3x")
        with Image.open(source) as opened:
            image = ImageOps.exif_transpose(opened).convert("RGBA")
        if position.crop:
            w, h = image.size
            crop = position.crop
            image = image.crop((round(w * crop.left), round(h * crop.top),
                                round(w * (1 - crop.right)), round(h * (1 - crop.bottom))))
        frame_width = max(1, round(canvas.width * position.scale))
        if index == 0:
            frame_height = max(1, round(canvas.height * position.scale))
        else:
            frame_height = max(1, round(frame_width * image.height / image.width))
        frame_height = min(frame_height, canvas.height * 3)
        frame = frame_width, frame_height
        if position.fit == "cover":
            image = ImageOps.fit(image, frame, method=Image.Resampling.LANCZOS)
        elif position.fit == "contain":
            image = ImageOps.contain(image, frame, method=Image.Resampling.LANCZOS)
        else:
            image = image.resize(frame, Image.Resampling.LANCZOS)
        if position.opacity < 1:
            image.putalpha(image.getchannel("A").point(lambda a: round(a * position.opacity)))
        if position.rotation_degrees:
            image = image.rotate(-position.rotation_degrees, resample=Image.Resampling.BICUBIC, expand=True)
        x = round(position.x * canvas.width - image.width / 2)
        y = round(position.y * canvas.height - image.height / 2)
        canvas.alpha_composite(image, dest=(x, y))
    if not scene.layers:
        with Image.open(image_path) as source:
            canvas = ImageOps.fit(source.convert("RGBA"), canvas.size)
    flattened = out_path.with_suffix(".png")
    canvas.convert("RGB").save(flattened)

    if camera is None:
        graph = f"scale={width}:{height},loop=loop={total_frames - 1}:size=1:start=0,setpts=N/{fps}/TB,fps={fps}"
    else:
        z, fx, fy = (_segment_expr(camera.keyframes, prop, fps, total_frames, camera.easing)
                     for prop in ("zoom", "x", "y"))
        x_expr = f"max(0,min(iw-iw/zoom,iw*({fx})-iw/zoom/2))"
        y_expr = f"max(0,min(ih-ih/zoom,ih*({fy})-ih/zoom/2))"
        graph = f"zoompan=z='{z}':x='{x_expr}':y='{y_expr}':d={total_frames}:s={width}x{height}:fps={fps}"
    cmd = [
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-filter_threads", "1", "-y", "-hide_banner",
        "-loglevel", "error", "-protocol_whitelist", "file", "-i", str(flattened),
        "-vf", graph + ",setsar=1,format=yuv420p", "-frames:v", str(total_frames),
        "-an", "-c:v", "libx264", "-threads", "1", "-preset", "ultrafast", "-pix_fmt", "yuv420p", str(out_path),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise PreviewRenderError(f"ffmpeg scene render failed: {res.stderr[-800:]}")
    return out_path


def render_scenes(scenes: list[SceneIR], image_paths: list[str | Path], out_path: str | Path,
                  audio_path: Optional[str | Path] = None, work_dir: Optional[str | Path] = None,
                  captions: list[dict] | None = None) -> dict[str, Any]:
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
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-filter_complex_threads", "1", "-y", "-hide_banner", "-loglevel", "error", *args]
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
        total = round(scenes[0].duration_seconds * scenes[0].fps) / scenes[0].fps
        graph_parts: list[str] = []
        prev = "[0:v]"
        transitions = {"fade": "fade", "xfade": "fade", "dissolve": "dissolve", "wipe": "wipeleft"}
        for i in range(1, len(scenes)):
            trans = scenes[i].transition
            scene = scenes[i]
            duration = round(scene.duration_seconds * scene.fps) / scene.fps
            out_label = f"[v{i}]"
            if trans is None or trans.type == "cut" or trans.duration_seconds == 0:
                graph_parts.append(f"{prev}[{i}:v]concat=n=2:v=1:a=0,settb=1/{scene.fps}{out_label}")
                total += duration
            else:
                overlap = max(1, round(trans.duration_seconds * scene.fps)) / scene.fps
                offset = total - overlap
                graph_parts.append(
                    f"{prev}[{i}:v]xfade=transition={transitions[trans.type]}:duration={overlap:.6f}:offset={offset:.6f}{out_label}"
                )
                total += duration - overlap
            prev = out_label
        audio_idx = len(scenes)
        if audio_path:
            args += ["-i", str(audio_path)]
            graph_parts.append(f"[{audio_idx}:a]apad[a]")
            maps = ["-map", prev, "-map", "[a]"]
        else:
            maps = ["-map", prev]
        cmd = [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-filter_complex_threads", "1", "-y", "-hide_banner", "-loglevel", "error", *args,
               "-filter_complex", ";".join(graph_parts), *maps, "-t", f"{total:.3f}",
               "-c:v", "libx264", "-preset", "ultrafast", "-pix_fmt", "yuv420p",
               "-c:a", "aac", "-b:a", "128k", "-movflags", "+faststart", str(out_path)]
    cmd[-1:-1] = ["-threads", "1"]
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=180)
    if res.returncode != 0:
        raise PreviewRenderError(f"ffmpeg final render failed: {res.stderr[-800:]}")
    if captions:
        def stamp(seconds):
            millis = round(seconds * 1000)
            minutes, millis = divmod(millis, 60_000)
            seconds, millis = divmod(millis, 1000)
            return f"00:{minutes:02d}:{seconds:02d},{millis:03d}"

        caption_file = work / "captions.srt"
        cues = []
        for index, cue in enumerate(captions, 1):
            # One line per cue keeps user text from introducing subtitle delimiters.
            content = " ".join(cue["text"].split()).replace("-->", "→")
            cues.append(f'{index}\n{stamp(cue["start_seconds"])} --> {stamp(cue["end_seconds"])}\n{content}')
        caption_file.write_text("\n\n".join(cues) + "\n", encoding="utf-8")
        muxed = work / "captioned.mp4"
        subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-y", "-loglevel", "error",
                        "-i", str(out_path), "-f", "srt", "-i", str(caption_file),
                        "-map", "0", "-map", "1:0", "-c", "copy", "-c:s", "mov_text",
                        "-movflags", "+faststart", str(muxed)], check=True, capture_output=True, timeout=60)
        muxed.replace(out_path)
    info = probe_media(out_path)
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
        "has_captions": any(stream.get("codec_type") == "subtitle" for stream in info["streams"]),
        "renderer": "preview_render (FFmpeg Scene IR image composition)",
    }
