"""Pillow stage that interprets approved scene data as structured motion-ready artwork."""

from math import cos, sin
from pathlib import Path
from textwrap import wrap
from typing import Literal

from PIL import Image, ImageDraw, ImageFont
from pydantic import BaseModel, Field


class ChartPoint(BaseModel):
    label: str = Field(min_length=1, max_length=22)
    value: float = Field(ge=-1_000_000_000, le=1_000_000_000)


class CharacterDirection(BaseModel):
    setting: Literal["room", "street", "hall"] = "room"
    action: Literal["observe", "walk", "react"] = "observe"
    framing: Literal["wide", "push_in", "follow"] = "wide"
    mood: Literal["dusk", "night"] = "dusk"


class BeatCue(BaseModel):
    seconds: float = Field(ge=0, le=30)
    strength: float = Field(default=1, gt=0, le=1)


class RoutePoint(BaseModel):
    label: str = Field(min_length=1, max_length=44)
    longitude: float = Field(ge=-180, le=180)
    latitude: float = Field(ge=-80, le=80)


class SceneGraphic(BaseModel):
    method: Literal["auto", "card", "diagram", "wireframe", "chart", "character", "vinyl", "collage", "orbit",
                    "motion_title", "geometry", "art_motion", "drawn_story", "cartoon", "scenic_route", "painted", "styx3d"] = "auto"
    title: str = Field(min_length=1, max_length=120)
    labels: list[str] = Field(default_factory=list, max_length=6)
    accent: str = Field(default="#74E2B8", pattern=r"^#[A-Fa-f0-9]{6}$")
    chart: list[ChartPoint] = Field(default_factory=list, max_length=8)
    units: str = Field(default="", max_length=38)
    character: CharacterDirection | None = None
    beats: list[BeatCue] = Field(default_factory=list, max_length=32)
    route: list[RoutePoint] = Field(default_factory=list, max_length=20)
    source_image: str | None = Field(default=None, pattern=r"^[a-f0-9]{32}$")

    def validate_method(self, method, seconds):
        if method == "chart" and len(self.chart) < 2:
            raise ValueError("An animated chart requires two or more supplied values.")
        if method == "geometry" and (seconds < 2 or self.chart and (
                len(self.chart) != 2 or any(not 1 <= point.value <= 10 for point in self.chart))):
            raise ValueError("Manim geometry takes at least two seconds. Use default legs or two lengths in [1, 10].")
        if method == "character" and self.character is None:
            raise ValueError("Character animation requires a setting, action and framing.")
        if method == "diagram" and len(self.labels) < 2:
            raise ValueError("A flow diagram needs two or more labels.")
        if method == "vinyl" and (not self.beats or
                [cue.seconds for cue in self.beats] != sorted({cue.seconds for cue in self.beats}) or
                any(cue.seconds >= seconds for cue in self.beats)):
            raise ValueError("Paper Vinyl requires unique, ordered beat cues within the scene.")
        if method == "collage" and any(cue.seconds >= seconds for cue in self.beats):
            raise ValueError("Collage beat cues must fall within the scene.")
        if method in {"cartoon", "styx3d"} and not self.character:
            raise ValueError("Choose character action, framing and setting for this animation.")
        if method == "drawn_story" and not self.source_image:
            raise ValueError("The hand-drawn story renderer requires an approved illustration asset.")
        if method == "scenic_route" and (len(self.route) < 2 or
                len({(p.longitude, p.latitude) for p in self.route}) < 2 or any(
                    abs(a.longitude - b.longitude) > 180 for a, b in zip(self.route, self.route[1:]))):
            raise ValueError("A scenic route needs two distinct points and cannot cross the antimeridian.")
        if method == "art_motion" and any(cue.seconds >= seconds for cue in self.beats):
            raise ValueError("Art Motion emphasis cues must fall within the scene.")

    @classmethod
    def methods(cls, spec):
        # An explicit artistic direction is a constraint in the approved plan.
        if spec.method != "auto":
            return [spec.method]
        choices = ["diagram", "wireframe", "card"] if spec.labels else ["wireframe", "card"]
        if len(spec.chart) >= 2:
            choices.append("chart")
        if spec.character is not None:
            choices.append("character")
        if spec.beats:
            choices.append("vinyl")
        if spec.labels:
            choices.append("motion_title")
        return choices


def draw_graphic(spec, method, resolution, output: Path):
    width, height = map(int, resolution.split("x"))
    image = Image.new("RGB", (width, height), "#101C29")
    draw = ImageDraw.Draw(image)
    scale = min(width, height)
    margin = int(scale * 0.09)
    title = ImageFont.load_default(size=max(16, int(scale * 0.065)))
    label_font = ImageFont.load_default(size=max(12, int(scale * 0.037)))
    draw.line((margin, margin, width - margin, margin), fill=spec.accent, width=max(2, scale // 160))
    lines = wrap(spec.title, width=max(16, int((width - 2 * margin) / (scale * 0.035))))[:3]
    draw.multiline_text((margin, margin + scale * 0.045), "\n".join(lines), font=title, fill="#EFF6FA", spacing=6)
    top = int(height * 0.38)
    if method == "diagram":
        labels = spec.labels
        if len(labels) < 2:
            raise ValueError("A flow diagram needs at least two labeled steps.")
        # Two rows are supported for wide canvases and a vertical stack for portrait video.
        if width >= height:
            cells = [(margin + (i % 3) * (width - 2 * margin) / 3,
                      top + (i // 3) * (height - top - margin) / 2,
                      (width - 2 * margin) / 3, (height - top - margin) / 2) for i in range(len(labels))]
        else:
            size = (height - top - margin) / len(labels)
            cells = [(margin, top + i * size, width - 2 * margin, size) for i in range(len(labels))]
        for i, (x, y, width_cell, height_cell) in enumerate(cells):
            right, bottom = x + width_cell * 0.89, y + height_cell * 0.82
            draw.rounded_rectangle((x, y, right, bottom), radius=max(4, scale // 40),
                                   outline=spec.accent, width=max(2, scale // 190), fill="#1C3044")
            chars = max(8, int(width_cell * 0.77 / (scale * 0.020)))
            draw.multiline_text(((x + right) / 2, (y + bottom) / 2),
                                "\n".join(wrap(f"{i + 1}  {labels[i][:60]}", width=chars)[:3]),
                                anchor="mm", align="center", font=label_font, fill="#F2F8FC")
    elif method == "wireframe":
        half = min((height - top - margin) * 0.39, width * 0.27)
        cx, cy = width / 2, (height + top - margin) / 2
        vertices = [(x, y, z) for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)]
        def project(vertex):
            x, y, z = vertex
            px = x * cos(0.64) - z * sin(0.64)
            depth = z * cos(0.64) + x * sin(0.64)
            py = y * cos(0.41) - depth * sin(0.41)
            perspective = 4.8 / (4.8 + depth)
            return cx + px * half * perspective, cy + py * half * perspective
        for i, a in enumerate(vertices):
            for b in vertices[i + 1:]:
                if sum(x != y for x, y in zip(a, b)) == 1:
                    draw.line([project(a), project(b)], fill=spec.accent, width=max(2, scale // 100))
        if spec.labels:
            draw.text((margin, height - margin * 0.8), spec.labels[0][:55], fill="#DAE8F5", font=label_font, anchor="ls")
    elif method == "card":
        draw.rounded_rectangle((margin, top, width - margin, height - margin),
                               radius=max(4, scale // 28), fill="#1B3146")
        draw.rectangle((margin, top, margin + scale * 0.017, height - margin), fill=spec.accent)
        for i, label in enumerate(spec.labels[:4]):
            draw.text((margin * 1.45, top + scale * (0.08 + i * 0.085)), label[:58], font=label_font, fill="#E5F1F8")
    else:
        raise ValueError("Unknown graphical scene method.")
    image.save(output, format="PNG")
