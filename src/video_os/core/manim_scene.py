"""Isolated Manim CE renderer for a structured right-triangle scene."""

import json
from math import hypot
import os
from pathlib import Path
import subprocess
import sys
from tarfile import TarError, open as open_tar
from time import monotonic

from video_os.core.recipes import RecipeError

REVISION = "7c11535be64c452971bb05706e64eaa3f23dde8f"


def render_geometry(spec, task, output, cancel):
    assets = Path(os.environ.get("VIDEO_OS_SCENE_ASSETS", "/opt/video-os-worker/scene-assets"))
    work = output.parents[3]
    runtime = work / "manim-runtime"
    if not (runtime / "revision").is_file():
        try:
            with open_tar(assets / "manim-runtime.tar.gz", "r:gz") as bundle:
                bundle.extractall(work, filter="data")
        except (OSError, TarError) as error:
            raise RecipeError("The pinned Manim runtime could not be unpacked.") from error
    if (runtime / "revision").read_text().strip() != REVISION:
        raise RecipeError("The Manim runtime revision differs from the approved plan.")
    request = output.with_suffix(".geometry.json")
    request.write_text(json.dumps({"title": spec.title, "accent": spec.accent, "resolution": task["resolution"],
                                   "duration": task["duration"], "fps": task["fps"],
                                   "legs": [point.value for point in spec.chart[:2]] or [3, 4]}))
    env = {"PATH": os.defpath, "HOME": str(output.parent), "TMPDIR": str(output.parent),
           "PYTHONPATH": str(runtime / "packages"), "LD_LIBRARY_PATH": str(runtime / "native"),
           "FONTCONFIG_FILE": str(assets / "fonts.conf"), "OPENBLAS_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1"}
    with output.with_suffix(".manim.log").open("wb") as log:
        command = [sys.executable, str(Path(__file__).resolve()), str(request), str(output)]
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = monotonic() + 160
        while process.poll() is None:
            if monotonic() > deadline or cancel.wait(.2):
                process.kill()
                process.wait()
                raise RecipeError("Manim render exceeded its allowance or was cancelled.")
    if process.returncode or not output.is_file():
        raise RecipeError("Manim failed to render the approved scene.")


def _render(params, output):
    from manim import Create, DOWN, FadeIn, Line, Polygon, RIGHT, Scene, Text, UP, VGroup, tempconfig
    import numpy as np

    width, height = map(int, params["resolution"].split("x"))
    seconds = params["duration"]
    a, b = params["legs"]
    c = hypot(a, b)
    accent = params["accent"]

    class RightTriangle(Scene):
        def construct(self):
            points = [np.array((0., 0., 0.)), np.array((a, 0., 0.)), np.array((0., b, 0.))]
            triangle = Polygon(*points, color="#EEF5FE", fill_color="#30465A", fill_opacity=.6)
            squares = VGroup()
            labels = VGroup()
            colors = [accent, "#68A2E4", "#E6B574"]
            for p, q, length, color in zip(points, points[1:] + points[:1], (a, c, b), colors, strict=True):
                edge = q - p
                outward = np.array((edge[1], -edge[0], 0))
                square = Polygon(p, q, q + outward, p + outward, color=color, fill_color=color, fill_opacity=.20)
                squares.add(square)
                labels.add(Text(f"{length * length:.4g}", font="Noto Sans", font_size=25).move_to(square.get_center()))
            geometry = VGroup(triangle, *squares)
            raw_width, raw_height = geometry.width, geometry.height
            geometry.add(*labels)
            frame_height = 8
            frame_width = frame_height * width / height
            geometry.scale(min(frame_width * .75 / raw_width, 5.45 / raw_height)).move_to(DOWN * .06)
            title = Text(params["title"], font="Noto Sans", font_size=31, color="#EEF5FE").to_edge(UP, buff=.38)
            if title.width > frame_width * .82:
                title.scale_to_fit_width(frame_width * .82)
            formula = Text(f"{a:g}² + {b:g}² = {c*c:.4g}", font="Noto Sans", font_size=27, color=accent)
            formula.to_edge(DOWN, buff=.35)
            offset = RIGHT * frame_width * .21
            rule = Line(-offset, offset, color="#67839A", stroke_width=2)
            rule.next_to(formula, UP, buff=.14)
            self.play(FadeIn(title), Create(triangle), run_time=seconds * .22)
            self.play(*(Create(shape) for shape in squares), run_time=seconds * .27)
            self.play(*(FadeIn(label) for label in labels), run_time=seconds * .20)
            self.play(FadeIn(formula), Create(rule), run_time=seconds * .20)
            self.wait(seconds * .11)

    with tempconfig({"renderer": "cairo", "pixel_width": width, "pixel_height": height,
                     "frame_rate": params["fps"], "background_color": "#101C29", "media_dir": str(output.parent / "manim"),
                     "output_file": "geometry", "disable_caching": True, "write_to_movie": True,
                     "format": "mp4", "progress_bar": "none", "verbosity": "WARNING"}):
        scene = RightTriangle()
        scene.render()
        rendered = scene.output_plan.primary_artifact
        Path(rendered).replace(output)


if __name__ == "__main__":
    _render(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]))
