"""Bounded analysis of user-supplied music. Rhythm estimates are advisory."""
from array import array
from math import log10, sqrt
from pathlib import Path
from statistics import median
import subprocess

import imageio_ffmpeg

from video_os.core.archive import ArchiveError

RATE = 6000
HOP = 120
MAX_SECONDS = 300


def analyze_music(path: Path, *, seconds: int = MAX_SECONDS):
    try:
        pcm = subprocess.run(
            [imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-v", "error", "-threads", "1",
             "-protocol_whitelist", "file", "-i", str(path), "-map", "0:a:0", "-t", str(seconds),
             "-ac", "1", "-ar", str(RATE), "-f", "s16le", "-"],
            capture_output=True, check=True, timeout=35,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        raise ArchiveError("The audio could not be analyzed within its resource allowance.") from None
    samples = array("h", pcm)
    if len(samples) < RATE // 2:
        raise ArchiveError("Audio analysis needs at least half a second of decodable sound.")
    energy, attacks = [], []
    previous = 0
    for start in range(0, len(samples), HOP):
        block = samples[start:start + HOP]
        energy.append(sqrt(sum(value * value for value in block) / len(block)))
        attacks.append(sum(abs(b - a) for a, b in zip(block, block[1:])) / len(block))
    envelope = [0.]
    for level, earlier, noise, previous_noise in zip(energy[1:], energy, attacks[1:], attacks):
        strength = max(0., level - earlier) + .55 * max(0., noise - previous_noise)
        envelope.append(strength)
    ranked = sorted(envelope)
    floor = max(70., ranked[int(len(ranked) * .86)])
    picks = [i for i in range(1, len(envelope) - 1)
             if envelope[i] >= floor and envelope[i] > envelope[i - 1] and envelope[i] >= envelope[i + 1]]
    peaks = []
    for index in picks:
        if not peaks or index - peaks[-1] >= 6:
            peaks.append(index)
        elif envelope[index] > envelope[peaks[-1]]:
            peaks[-1] = index
    rhythm = [0.] * len(energy)
    for index in peaks:
        rhythm[index] = 1.
        if index:
            rhythm[index - 1] = .55
        if index + 1 < len(rhythm):
            rhythm[index + 1] = .55
    autocorr = [(sum(a * b for a, b in zip(rhythm, rhythm[lag:])) / max(1, len(peaks)), lag)
                for lag in range(15, 48)] if len(peaks) >= 5 else []
    confidence, period = max(autocorr, default=(0., 0))
    beat_indices = []
    if period and confidence >= .4:
        phase = max(range(period), key=lambda step: sum(rhythm[step::period]))
        for predicted in range(phase, len(rhythm), period):
            best = max(range(max(0, predicted - 2), min(len(rhythm), predicted + 3)), key=envelope.__getitem__)
            beat_indices.append(best if envelope[best] >= floor else predicted)
    sec = HOP / RATE
    second_energy = [median(energy[i:i + 50]) for i in range(0, len(energy), 50)]
    db = [round(max(-100, 20 * log10(max(1e-5, value / 32768))), 1) for value in second_energy]
    changes = [{"at": i, "delta_db": round(b - a, 1)} for i, (a, b) in enumerate(zip(db, db[1:]), 1)
               if abs(b - a) >= 5]
    borders = [0]
    for event in changes:
        if event["at"] - borders[-1] >= 2:
            borders.append(event["at"])
    duration = len(samples) / RATE
    sections = [{"start": a, "end": round(b, 3), "median_dbfs": round(median(db[a:max(a + 1, int(b))]), 1)}
                for a, b in zip(borders, [*borders[1:], duration])]
    return {
        "method": "pcm-onset-autocorrelation-v1", "analyzed_seconds": round(duration, 3),
        "tempo_bpm_estimate": round(60 / (period * sec), 1) if beat_indices else None,
        "rhythm_evidence": round(confidence, 3), "beats_seconds": [round(i * sec, 3) for i in beat_indices],
        "onsets_seconds": [round(i * sec, 3) for i in peaks],
        "energy_dbfs_by_second": db, "significant_energy_changes": changes, "sections": sections,
        "lyrics_transcription": "Unavailable without an authorized transcription provider.",
        "interpretation": "Tempo and sections are signal estimates. Audition cues and interpret the emotional arc separately.",
        "peak_dbfs": round(20 * log10(max(1, max(map(abs, samples))) / 32768), 2),
    }
