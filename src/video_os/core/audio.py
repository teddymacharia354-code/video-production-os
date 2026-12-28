"""Mix user-provided narration, music and effects without provider calls."""

from pathlib import Path
import subprocess

import imageio_ffmpeg

from video_os.core.ir import SceneIR


def timeline_length(scenes: list[SceneIR]) -> float:
    total = sum(round(scene.duration_seconds * scene.fps) / scene.fps for scene in scenes)
    return total - sum(
        max(1, round(scene.transition.duration_seconds * scene.fps)) / scene.fps
        for scene in scenes[1:] if scene.transition and scene.transition.type != "cut" and scene.transition.duration_seconds
    )


def mix_audio(narration: Path | None, tracks: list[tuple[dict, Path]],
              duration: float, output: Path) -> Path | None:
    if not tracks:
        return narration
    inputs = []
    filters = []
    labels = []
    ducked = []
    needs_ducking = bool(narration and any(track["role"] == "music" and track["ducking"] for track, _ in tracks))
    if narration:
        inputs.extend(["-protocol_whitelist", "file", "-i", str(narration)])
        voice = f"[0:a:0]aformat=sample_rates=48000:channel_layouts=stereo,apad=whole_dur={duration:.6f}"
        filters.append(voice + (",asplit=2[narration][sidechain]" if needs_ducking else "[narration]"))
        labels.append("[narration]")
    for index, (track, path) in enumerate(tracks, start=int(narration is not None)):
        inputs.extend(["-protocol_whitelist", "file", "-i", str(path)])
        delay = round(track["offset_seconds"] * 1000)
        label = f"[audio{index}]"
        filters.append(f"[{index}:a:0]aformat=sample_rates=48000:channel_layouts=stereo,"
                       f"volume={track['volume']:.4f},adelay={delay}:all=1,apad=whole_dur={duration:.6f}{label}")
        if narration and track["role"] == "music" and track["ducking"]:
            ducked.append(label)
        else:
            labels.append(label)
    if ducked:
        chain = ducked[0]
        if len(ducked) > 1:
            filters.append("".join(ducked) + f"amix=inputs={len(ducked)}:normalize=0[music]")
            chain = "[music]"
        filters.append(chain + "[sidechain]sidechaincompress=threshold=0.025:ratio=8:attack=18:release=300[ducked]")
        labels.append("[ducked]")
    filters.append("".join(labels) + f"amix=inputs={len(labels)}:normalize=0,alimiter=limit=0.92[mix]")
    subprocess.run(
        [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-y", "-v", "error", "-filter_complex_threads", "1",
         *inputs, "-filter_complex", ";".join(filters), "-map", "[mix]", "-t", f"{duration:.6f}",
         "-c:a", "pcm_s16le", str(output)],
        capture_output=True, check=True, timeout=120,
    )
    return output
