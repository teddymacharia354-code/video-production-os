"""FFmpeg composition for uploaded clips and animated layer transforms."""

from pathlib import Path
import subprocess

import imageio_ffmpeg

from video_os.core.ir import Layer, SceneIR


def _curve(points, time="t", default=0):
    if not points:
        return str(default)
    result = str(points[-1][1])
    for (start, left, easing), (end, right, _) in reversed(list(zip(points, points[1:]))):
        x = f"max(0,min(1,({time}-{start:.6f})/{end - start:.6f}))"
        if easing == "ease_in":
            x = f"pow({x},2)"
        elif easing == "ease_out":
            x = f"(1-pow(1-{x},2))"
        elif easing == "ease_in_out":
            x = f"({x}*{x}*(3-2*{x}))"
        result = f"if(lt({time},{end:.6f}),{left:.6f}+({right:.6f}-{left:.6f})*{x},{result})"
    return result


def _property(layer: Layer, name: str, time: str):
    points = [(key.time_seconds, key.value, key.easing) for key in layer.keyframes if key.property == name]
    points.sort()
    if any(right[0] <= left[0] for left, right in zip(points, points[1:])):
        raise ValueError(f"Duplicate {name} timestamps in layer {layer.layer_id}")
    return _curve(points, time, getattr(layer.position, name))


def render_motion(scene: SceneIR, output: Path) -> Path:
    width, height = (int(item) for item in scene.resolution.split("x"))
    fps = scene.fps
    duration = scene.duration_seconds
    inputs = ["-f", "lavfi", "-i", f"color=c=black:s={width}x{height}:r={fps}:d={duration}"]
    graph = ["[0:v]format=rgba[canvas0]"]
    for index, layer in enumerate(sorted(scene.layers, key=lambda item: item.order), start=1):
        if layer.kind not in {"image", "video"} or layer.blend_mode not in {"normal", "over"}:
            raise ValueError("Motion composition accepts image and MP4 layers with normal blending.")
        if layer.kind == "image":
            inputs.extend(["-loop", "1", "-framerate", str(fps)])
        inputs.extend(["-protocol_whitelist", "file", "-threads", "1", "-i", layer.asset.uri])
        pos = layer.position
        chain = [f"[{index}:v:0]fps={fps}", "setsar=1", "format=rgba"]
        if pos.crop:
            clip = pos.crop
            chain.append(f"crop=iw*{1 - clip.left - clip.right:.6f}:ih*{1 - clip.top - clip.bottom:.6f}:"
                         f"iw*{clip.left:.6f}:ih*{clip.top:.6f}")
        if pos.fit == "cover":
            chain.extend([f"scale={width}:{height}:force_original_aspect_ratio=increase", f"crop={width}:{height}"])
        elif pos.fit == "contain":
            chain.append(f"scale={width}:{height}:force_original_aspect_ratio=decrease")
        else:
            chain.append(f"scale={width}:{height}")
        scale = _property(layer, "scale", "t")
        chain.append(f"scale=w='max(2,2*trunc(iw*({scale})/2))':h='max(2,2*trunc(ih*({scale})/2))':eval=frame")
        if pos.rotation_degrees:
            angle = pos.rotation_degrees
            chain.append(f"rotate={angle}*PI/180:ow=rotw({angle}*PI/180):oh=roth({angle}*PI/180):c=none")
        if any(key.property == "opacity" for key in layer.keyframes):
            alpha = _property(layer, "opacity", "T")
            chain.append(f"geq=r='r(X,Y)':g='g(X,Y)':b='b(X,Y)':a='alpha(X,Y)*({alpha})',format=rgba")
        elif pos.opacity != 1:
            chain.append(f"colorchannelmixer=aa={pos.opacity:.6f}")
        if layer.kind == "video":
            chain.append(f"tpad=stop_mode=clone:stop_duration={duration}")
        chain.extend([f"trim=duration={layer.duration_seconds}", f"setpts=PTS-STARTPTS+{layer.start_seconds}/TB"])
        graph.append(",".join(chain) + f"[layer{index}]")
        x, y = (_property(layer, axis, f"(t-{layer.start_seconds:.6f})") for axis in ("x", "y"))
        graph.append(
            f"[canvas{index - 1}][layer{index}]overlay="
            f"x='W*({x})-w/2':y='H*({y})-h/2':format=auto:eof_action=pass[canvas{index}]"
        )
    end = f"[canvas{len(scene.layers)}]"
    if scene.camera:
        keys = scene.camera.keyframes
        time = f"(on/{fps})"
        x, y, zoom = (_curve([(k.time_seconds, getattr(k, name), scene.camera.easing) for k in keys], time)
                      for name in ("x", "y", "zoom"))
        graph.append(f"{end}scale={width * 2}:{height * 2},"
                     f"zoompan=z='{zoom}':x='max(0,min(iw-iw/zoom,iw*({x})-iw/zoom/2))':"
                     f"y='max(0,min(ih-ih/zoom,ih*({y})-ih/zoom/2))':d=1:s={width}x{height}:fps={fps},"
                     "format=yuv420p[v]")
    else:
        graph.append(end + "format=yuv420p[v]")
    subprocess.run([
        imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-y", "-loglevel", "error", "-filter_complex_threads", "1",
        *inputs, "-filter_complex", ";".join(graph), "-map", "[v]", "-frames:v", str(max(1, round(duration * fps))),
        "-c:v", "libx264", "-threads", "1", "-preset", "veryfast", "-an", str(output),
    ], check=True, capture_output=True, timeout=180)
    return output
