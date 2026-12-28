"""Independent, evidence-backed creative observations and reviewer findings."""
from pathlib import Path
from typing import Literal

from PIL import Image, ImageChops, ImageStat
from pydantic import BaseModel, Field


class Finding(BaseModel):
    area: Literal["story", "hook", "visuals", "continuity", "motion", "pacing", "camera", "audio", "brief", "reference"]
    finding: str = Field(min_length=8, max_length=700)
    severity: Literal["strength", "note", "revision"]
    second: float | None = Field(default=None, ge=0, le=300)


class CreativeReview(BaseModel):
    artifact_sha256: str = Field(pattern=r"^[a-f0-9]{64}$")
    reviewer: Literal["human", "assistant"]
    observed: Literal["contact_sheet", "video", "video_and_audio"]
    findings: list[Finding] = Field(min_length=1, max_length=24)
    recommendation: Literal["ready_for_operator", "revise", "needs_review"]


def sampled_observations(sheet: Path, count: int, duration: float) -> dict:
    """Report changes across sampled images. An editorial judgment requires a reviewer."""
    changes = []
    with Image.open(sheet) as image:
        previous = None
        for index in range(count):
            columns = min(4, count)
            left, top = (index % columns) * 200, (index // columns) * 116
            shot = image.crop((left, top, left + 200, top + 116)).convert("L").resize((32, 18))
            if previous is not None:
                distance = ImageStat.Stat(ImageChops.difference(previous, shot)).mean[0] / 255
                changes.append({"at": round(duration * (index + .5) / count, 2), "luma_change": round(distance, 4)})
            previous = shot
    return {"method": "sampled-luma-change-v1", "sampled_frames": count, "relative_luma_changes": changes,
            "editorial_status": "needs_review",
            "human_review_areas": ["hook", "story", "originality", "continuity", "pacing", "audio", "brief", "reference"]}
