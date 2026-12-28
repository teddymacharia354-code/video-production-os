"""Application-owned offline 3D scene. The same geometry runs on CUDA or CPU."""
from hashlib import file_digest
import json
from math import ceil, cos, pi, sin
import os
from pathlib import Path
import shutil
import subprocess
from time import perf_counter


def render_orbit(settings, output, *, gpu=False, ffmpeg=None, cancelled=lambda: False):
    start = perf_counter()
    width, height = map(int, settings["resolution"].split("x"))
    fps, duration = settings["fps"], settings["duration"]
    if min(width, height) < 240 or max(width, height) > 1920 or not 1 <= fps <= 30 or not .5 <= duration <= 20:
        raise ValueError("Orbit scene exceeds worker limits")
    if gpu:
        import torch
        if not torch.cuda.is_available():
            raise RuntimeError("CUDA accelerator unavailable")
        xp = torch
        coord = lambda n: torch.linspace(-1, 1, n, device="cuda", dtype=torch.float32)
        encode = lambda channels: torch.stack(channels, dim=-1).clamp(0, 255).byte().cpu().numpy().tobytes()
        device = torch.cuda.get_device_name()
    else:
        import numpy as np
        xp = np
        coord = lambda n: np.linspace(-1, 1, n, dtype=np.float32)
        encode = lambda channels: np.stack(channels, axis=-1).clip(0, 255).astype(np.uint8).tobytes()
        device = "CPU"
    x = coord(width)[None, :] * (width / height)
    y = coord(height)[:, None]
    radius = .50
    squared = x * x + y * y
    inside = squared <= radius * radius
    z = xp.sqrt(xp.maximum(radius * radius - squared, squared * 0))
    grad = xp.exp(-.8 * squared)
    color = bytes.fromhex(settings.get("accent", "#74e2b8")[1:])
    stars = ((xp.sin(x * 173 + y * 251) * xp.cos(x * 293 - y * 137)) > .993) * (28 + 12 * grad)
    command = [ffmpeg or shutil.which("ffmpeg") or "ffmpeg", "-nostdin", "-v", "error", "-y",
               "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{width}x{height}", "-r", str(fps), "-i", "-",
               "-an", "-c:v", "libx264", "-threads", "2", "-preset", "veryfast", "-pix_fmt", "yuv420p",
               "-movflags", "+faststart", str(output)]
    completed = 0
    process = subprocess.Popen(command, stdin=subprocess.PIPE, stderr=subprocess.DEVNULL)
    try:
        for frame in range(ceil(fps * duration)):
            if cancelled():
                raise RuntimeError("Orbit render cancelled")
            angle = frame / max(1, fps * duration) * 2 * pi
            tilt = .30 + .12 * sin(angle)
            orbit = xp.sqrt((x * .95 + y * .31) ** 2 + ((y * .95 - x * .31) / tilt) ** 2)
            light = xp.maximum((x * cos(angle) - y * .6 + z * .88) / radius, squared * 0)
            texture = .85 + .11 * xp.sin(y * 54 + xp.sin(x * 39 + angle) * 1.6)
            glow = xp.exp(-18 * (xp.sqrt(squared) - radius) ** 2)
            ring = xp.exp(-320 * (orbit - .79) ** 2) * (.7 + .3 * xp.sin(orbit * 96))
            visible_ring = xp.where(inside & (y < 0), 0, ring)
            channels = [xp.where(inside, c * (.21 + .79 * light) * texture,
                                 base + grad * lift + c * .15 * glow + stars) + visible_ring * c * .42
                        for c, base, lift in zip(color, (9, 13, 26), (11, 18, 30))]
            process.stdin.write(encode(channels))
            completed += 1
    finally:
        process.stdin.close()
        rc = process.wait()
    if rc or completed != ceil(fps * duration):
        raise RuntimeError("Orbit video encode failed")
    with Path(output).open("rb") as body:
        checksum = file_digest(body, "sha256").hexdigest()
    return {"sha256": checksum, "device": device, "gpu": gpu, "frames": completed,
            "seconds": round(perf_counter() - start, 3), "format": "mp4"}


def run_notebook(settings):
    target = Path("/kaggle/working")
    target.mkdir(exist_ok=True)
    receipt = render_orbit(settings, target / "scene.mp4", gpu=True)
    receipt["assignment"] = settings["assignment"]
    (target / "receipt.json").write_text(json.dumps(receipt), encoding="utf-8")
