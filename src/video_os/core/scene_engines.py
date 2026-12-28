"""Application-owned adapters for pinned upstream scene engines."""

from base64 import b64decode
from dataclasses import dataclass
from importlib.util import module_from_spec, spec_from_file_location
from math import ceil
import os
from pathlib import Path
from textwrap import fill

import imageio_ffmpeg

from video_os.core.recipes import RecipeError
from video_os.core.scene_art import SceneGraphic, draw_graphic

ART = "packaged-pillow-art"
COMPOSE = "packaged-ffmpeg"
CHART = "matplotlib-animation"
STICKMAN = "stickman-skill"
VINYL = "paper-vinyl"
VOX = "vox-director"
ORBIT = "orbital-visualizer"
HYPERFRAMES = "hyperframes"
REMOTION = "remotion-runtime"
BLENDER = "blender-runtime"
MANIM = "manim-runtime"
ART_MOTION = "huashu-art-motion"
DRAWN = "story-to-handdrawn-video"
CARTOON = "cartoon-shorts-kit"
PAINTED = "claude-animation-base"
MAP = "map-shorts"
STYX = "styx-3d-stickman"


@dataclass(frozen=True)
class SceneBinding:
    methods: frozenset[str]
    output: str
    runtime: str
    max_seconds: float
    commit: str | None = None


SCENE_BINDINGS = {
    ART: SceneBinding(frozenset({"card", "diagram", "wireframe"}), "png", "any", 300),
    CHART: SceneBinding(frozenset({"chart"}), "mp4", "ec2_cpu", 60,
                        "1392cbe3c79cdb93f9282747841d648770f60249"),
    STICKMAN: SceneBinding(frozenset({"character"}), "mp4", "ec2_cpu", 24,
                           "d3f9321971f81c36de1834503eb1e3c1747a61d8"),
    VINYL: SceneBinding(frozenset({"vinyl"}), "mp4", "ec2_cpu", 12,
                        "dde15fae2e0020906c1ea0ae70e1de31609d87df"),
    VOX: SceneBinding(frozenset({"diagram", "collage"}), "mp4", "ec2_cpu", 30,
                      "6a85a7c341610442a6a5b1885e6e0217ab82a11f"),
    ORBIT: SceneBinding(frozenset({"orbit"}), "mp4", "ec2_cpu", 20),
    HYPERFRAMES: SceneBinding(frozenset({"motion_title"}), "mp4", "ec2_cpu", 20,
                              "1dc1ea76bfaaf42eb53c05edb107c184f44615e9"),
    REMOTION: SceneBinding(frozenset({"motion_title"}), "mp4", "ec2_cpu", 20,
                           "987c54d6fab4b8e3c35d1b6702a53fe99297d175"),
    BLENDER: SceneBinding(frozenset({"orbit"}), "mp4", "ec2_cpu", 10,
                          "67807e1800cc48cc7bff3c793525e1179a4d64ca"),
    MANIM: SceneBinding(frozenset({"geometry"}), "mp4", "ec2_cpu", 15,
                        "7c11535be64c452971bb05706e64eaa3f23dde8f"),
    ART_MOTION: SceneBinding(frozenset({"art_motion"}), "mp4", "ec2_cpu", 18, "c781d1ab5357ff3e9031151f000c1cf9099262e1"),
    DRAWN: SceneBinding(frozenset({"drawn_story"}), "mp4", "ec2_cpu", 16, "198aefa9b298af3a20d3bd757c93433623d38ccd"),
    CARTOON: SceneBinding(frozenset({"cartoon"}), "mp4", "ec2_cpu", 12, "168c53569d7c27954de164ecb1cb3d7e1672560f"),
    PAINTED: SceneBinding(frozenset({"painted"}), "mp4", "ec2_cpu", 10, "0ac8bf2b31942376cb6b8c4074715595d512acd2"),
    MAP: SceneBinding(frozenset({"scenic_route"}), "mp4", "ec2_cpu", 24, "c5dcc905debbd7722a77a8212357aedde920fe6f"),
    STYX: SceneBinding(frozenset({"styx3d"}), "mp4", "ec2_cpu", 10, "24ada8f9cbd23d0c3882da3f1ccc1987e8cecfbc"),
}
MIME = {"png": "image/png", "mp4": "video/mp4"}


def render_scene_art(engine, task, output, cancel):
    spec = SceneGraphic.model_validate(task["graphic"])
    binding = SCENE_BINDINGS[engine]
    if task["method"] not in binding.methods:
        raise RecipeError("The approved method does not belong to this binding.")
    if task.get("expected_output", binding.output) != binding.output:
        raise RecipeError("The approved output format does not match this binding.")
    if engine == ART:
        draw_graphic(spec, task["method"], task["resolution"], output)
        return
    if not 0 < task["duration"] <= binding.max_seconds or task.get("upstream_commit") != binding.commit:
        raise RecipeError("The approved animation exceeds a runtime bound or uses a different upstream revision.")
    if engine == CHART:
        _matplotlib(spec, task, output, cancel)
    elif engine == STICKMAN:
        _stickman(spec, task, output, cancel)
    elif engine == VINYL:
        _paper_vinyl(spec, task, output, cancel)
    elif engine == VOX:
        _vox_collage(spec, task, output, cancel)
    elif engine == ORBIT:
        from video_os.core.cuda_scene import render_orbit

        render_orbit({**task, "accent": spec.accent}, output, ffmpeg=imageio_ffmpeg.get_ffmpeg_exe(),
                     cancelled=cancel.is_set)
    elif engine in {HYPERFRAMES, REMOTION}:
        from video_os.core.web_scene import render_motion_title

        render_motion_title(engine, spec, task, output, cancel)
    elif engine == BLENDER:
        from video_os.core.blender_scene import isolate_blender

        isolate_blender(task, output, cancel)
    elif engine == MANIM:
        from video_os.core.manim_scene import render_geometry

        render_geometry(spec, task, output, cancel)
    elif engine == MAP:
        from video_os.core.creative_engines import render_map

        render_map(spec, task, output, cancel)
    elif engine in {ART_MOTION, DRAWN, CARTOON, PAINTED, STYX}:
        from video_os.core.creative_engines import render_browser

        render_browser(engine, spec, task, output, cancel)


def _frames(output, size, fps, *, input_format="rgb24"):
    writer = imageio_ffmpeg.write_frames(
        str(output), size, pix_fmt_in=input_format, pix_fmt_out="yuv420p",
        fps=fps, quality=7, codec="libx264", macro_block_size=2,
        output_params=["-threads", "2", "-preset", "veryfast", "-movflags", "+faststart"],
    )
    writer.send(None)
    return writer


def _matplotlib(spec, task, output, cancel):
    import matplotlib
    from matplotlib.backends.backend_agg import FigureCanvasAgg
    from matplotlib.figure import Figure
    from matplotlib.ticker import MaxNLocator, ScalarFormatter

    if matplotlib.__version__ != "3.10.8":
        raise RecipeError("Matplotlib does not match the approved runtime version.")
    width, height = map(int, task["resolution"].split("x"))
    fps = task["fps"]
    total = ceil(task["duration"] * fps)
    if len(spec.chart) < 2:
        raise RecipeError("An animated chart requires at least two supplied data values.")
    labels = [fill(point.label, width=17) for point in spec.chart]
    values = [point.value for point in spec.chart]
    font_scale = min(width, height) / 360
    paper = "#101B2A"
    figure = Figure(figsize=(width / 100, height / 100), dpi=100, facecolor=paper)
    canvas = FigureCanvasAgg(figure)
    ax = figure.add_axes((0.24, 0.13, 0.65, 0.56), facecolor=paper)
    figure.text(.08, .90, fill(spec.title, width=38 if width >= height else 25), parse_math=False,
                color="#F2F6FF", size=17 * font_scale, weight="bold", va="top")
    ax.grid(axis="x", alpha=.24, color="#9EAFC6", zorder=0)
    ax.set_yticks(range(len(labels)), labels, parse_math=False)
    ax.invert_yaxis()
    ax.tick_params(colors="#E4EDFC", labelsize=8 * font_scale, length=0)
    if spec.units:
        ax.set_xlabel(spec.units, color="#E4EDFC", size=8 * font_scale, parse_math=False)
    ax.xaxis.set_major_locator(MaxNLocator(nbins=5))
    ax.xaxis.set_major_formatter(ScalarFormatter(useOffset=False))
    for border in ax.spines.values():
        border.set_visible(False)
    low, high = min(0, *values), max(0, *values)
    padding = max((high - low) * .19, 1e-6) if high != low else 1
    ax.set_xlim(low - padding, high + padding)
    bars = ax.barh(range(len(labels)), [0] * len(labels), height=.62, color=spec.accent, zorder=2)
    marks = [ax.text(0, i, "", va="center", color="#F2F6FF", size=8 * font_scale, parse_math=False)
             for i in range(len(labels))]
    writer = _frames(output, (width, height), fps, input_format="rgba")
    try:
        for index in range(total):
            if cancel.is_set():
                raise RecipeError("Chart render cancelled.")
            for offset, (bar, mark, value) in enumerate(zip(bars, marks, values, strict=True)):
                progress = min(1, max(0, (index / max(1, total - 1) - offset * .045) / .52))
                ease = progress * progress * (3 - 2 * progress)
                bar.set_width(value * ease)
                mark.set(visible=progress >= 1, x=value + padding * (.12 if value >= 0 else -.12),
                         text=f"{value:,.4g}", ha="left" if value >= 0 else "right")
            canvas.draw()
            writer.send(canvas.buffer_rgba())
    finally:
        writer.close()


STICKMAN_SCRIPT = r"""
(args) => {
  const d = args.direction, duration = args.duration, floor = d.setting === "street" ? 930 : 918;
  const travel = makeWalk({
    pts: [[540, floor], [1260, floor]], t0: duration * .12, t1: duration * .74,
    steps: Math.max(4, Math.round(duration * 1.15)), s: .81
  });
  window.FILM = {
    dur: duration, cuts: [0, Math.ceil(duration * 30)], fadeIn: 0, fadeOut: 0,
    cam(shot, u, t) {
      const q = travel.at(t);
      if (d.framing === "push_in") return {x: 960, y: lerp(555, 640, ease(u)), z: 1 + .34 * ease(u)};
      if (d.framing === "follow") return {x: lerp(960, q.c[0], .65), y: 660, z: 1.18};
      return {x: 960, y: 558, z: 1};
    },
    draw(t, camera, shot, u) {
      const background = layer("stage", camera, .82);
      if (d.setting === "street") {
        streetSky(background, d.mood !== "night");
        streetBuildings(background);
        streetGround(background);
      } else if (d.setting === "hall") {
        drawHall(background);
      } else {
        drawRoom(background, d.mood === "night", t);
      }
      const actors = layer("actors", camera);
      let pose = {x: 930, y: standY(floor, .81), s: .81, face: 1, breath: t * 2};
      if (d.action === "walk") {
        const q = travel.at(t);
        pose = walkPose({...pose, x: q.c[0], y: standY(q.c[1], q.s), s: q.s}, q);
      } else {
        const lift = d.action === "react" ? Math.sin(Math.PI * ease(u)) : 0;
        pose.x += 30 * lift;
        pose.y -= 34 * lift;
        pose.face = u < .72 ? 1 : -1;
      }
      actor(actors, "lead", HERO, pose, camera, "#FFD096", 1);
      comp([["stage"], ["actors"]]);
    }
  };
  bootFilm();
  const target = document.createElement("canvas");
  target.width = args.width; target.height = args.height;
  const ctxOut = target.getContext("2d");
  window.sceneFrame = t => {
    renderAt(t);
    const crop = Math.min(W, H * (target.width / target.height));
    ctxOut.drawImage(main, (W-crop)/2, 0, crop, H, 0, 0, target.width, target.height);
    return target.toDataURL("image/png").split(",")[1];
  };
}
"""


def _browser_assets(engine, source_dir):
    root = Path(os.environ.get("VIDEO_OS_SCENE_ASSETS", "/opt/video-os-worker/scene-assets"))
    repo = root / source_dir
    if (repo / "revision").read_text().strip() != SCENE_BINDINGS[engine].commit:
        raise RecipeError("The worker lacks the approved browser engine source revision.")
    node = root / "node"
    if node.is_file():
        os.environ["PLAYWRIGHT_NODEJS_PATH"] = str(node)
    wrapper = root / "browser-launch"
    return repo, str(wrapper if wrapper.is_file() else root / "browser" / "chrome-headless-shell")


def _browser_frames(fps, size, duration, output, cancel, frame_at):
    from io import BytesIO
    from PIL import Image

    writer = _frames(output, size, fps)
    try:
        for index in range(ceil(duration * fps)):
            if cancel.is_set():
                raise RecipeError("Browser animation cancelled.")
            frame = b64decode(frame_at(index / fps))
            with Image.open(BytesIO(frame)) as image:
                writer.send(image.convert("RGB").tobytes())
    finally:
        writer.close()


def _stickman(spec, task, output, cancel):
    from playwright.sync_api import sync_playwright

    if spec.character is None:
        raise RecipeError("A character animation needs structured character direction.")
    repo, executable = _browser_assets(STICKMAN, "stickman")
    width, height = map(int, task["resolution"].split("x"))
    fps = task["fps"]
    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable, timeout=15000, args=["--disable-gpu"])
        try:
            page = browser.new_page()
            page.route("**/*", lambda route: route.abort())
            page.set_content('<canvas id="c" width="1920" height="1080"></canvas>')
            for script in ("core.js", "chars.js", "motion.js", "props.js", "sets/street.js", "sets/room.js"):
                page.add_script_tag(path=str(repo / "engine" / script))
            page.evaluate(STICKMAN_SCRIPT, {"direction": spec.character.model_dump(),
                                            "duration": task["duration"], "width": width, "height": height})
            _browser_frames(fps, (width, height), task["duration"], output, cancel,
                            lambda seconds: page.evaluate("t => window.sceneFrame(t)", seconds))
        finally:
            browser.close()


def _paper_vinyl(spec, task, output, cancel):
    from playwright.sync_api import sync_playwright

    repo, executable = _browser_assets(VINYL, "paper-vinyl")
    duration = task["duration"]
    score = {"duration": duration, "events": [{"t": cue.seconds, "force": cue.strength} for cue in spec.beats]}
    width, height = map(int, task["resolution"].split("x"))
    origin = "https://paper-vinyl.invalid/"
    scripts = {"geometry.js", "pickup.js", "world.js", "player.js", "vendor/three.js"}

    def serve(route):
        url = route.request.url
        path = url.removeprefix(origin)
        if not url.startswith(origin):
            route.abort()
        elif path == "score.json":
            route.fulfill(json=score)
        elif path == "index.html" or path in scripts:
            route.fulfill(path=repo / path, content_type="text/html" if path.endswith(".html") else "application/javascript")
        else:
            route.abort()

    with sync_playwright() as p:
        browser = p.chromium.launch(executable_path=executable, timeout=15000,
                                    args=["--use-gl=angle", "--use-angle=swiftshader",
                                          "--enable-unsafe-swiftshader", "--single-process",
                                          "--disable-gpu-sandbox"])
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.route("**/*", serve)
            page.goto(origin + "index.html", wait_until="domcontentloaded")
            page.wait_for_function("window.ready", timeout=15000)
            page.evaluate("([w,h]) => window.setSize(w,h)", [width, height])
            _browser_frames(task["fps"], (width, height), duration, output, cancel,
                            lambda seconds: page.evaluate("t => window.drawFrame(t * 30, true)", seconds))
        finally:
            browser.close()


def _vox_collage(spec, task, output, cancel):
    from PIL import Image, ImageDraw, ImageFont

    assets = Path(os.environ.get("VIDEO_OS_SCENE_ASSETS", "/opt/video-os-worker/scene-assets"))
    root = assets / "vox-director"
    if (root / "revision").read_text().strip() != SCENE_BINDINGS[VOX].commit:
        raise RecipeError("The worker lacks the approved Vox Director source revision.")
    loader = spec_from_file_location("video_os_pinned_vox_motion", root / "motion.py")
    motion = module_from_spec(loader)
    loader.loader.exec_module(motion)

    width, height = map(int, task["resolution"].split("x"))
    fps, duration = task["fps"], task["duration"]
    small = min(width, height)
    background = Image.new("RGBA", (width, height), "#ECDFCF")
    desk = ImageDraw.Draw(background)
    for height_on_desk in range(round(height * .32), height, max(10, small // 24)):
        desk.line((0, height_on_desk, width, height_on_desk), fill="#DECBB6")
    heading = ImageFont.load_default(size=max(16, round(small * .055)))
    desk.multiline_text((width * .075, height * .075),
                        fill(spec.title, width=max(18, int(width / (small * .038)))),
                        fill="#1E272F", font=heading, spacing=3)
    desk.line((width * .075, height * .29, width * .925, height * .29), fill=spec.accent,
              width=max(3, small // 90))

    labels = spec.labels[:6] or [spec.title]
    columns = min(3 if width >= height else 2, len(labels))
    rows = ceil(len(labels) / columns)
    cell_width = round(width * .86 / columns)
    cell_height = round(height * .55 / rows)
    card_width, card_height = round(cell_width * .84), round(cell_height * .79)
    preferred_size = max(10, round(min(card_width, card_height) * .15))
    layers = []
    for index, label in enumerate(labels):
        card = Image.new("RGBA", (card_width, card_height))
        paper = ImageDraw.Draw(card)
        paper.rounded_rectangle((0, 0, card_width - 1, card_height - 1), radius=max(3, small // 65),
                                fill="#FFF8EA", outline="#B6A694", width=max(1, small // 180))
        paper.rectangle((0, 0, max(3, card_width // 20), card_height - 1), fill=spec.accent)
        for font_size in range(preferred_size, 7, -1):
            label_font = ImageFont.load_default(size=font_size)
            sample = max(1, label_font.getlength("Observe the light") / 17)
            caption = fill(label, width=max(5, int(card_width * .71 / sample)))
            left, top, right, bottom = paper.multiline_textbbox((0, 0), caption, font=label_font, spacing=3)
            if right - left <= card_width * .86 and bottom - top <= card_height * .78:
                break
        paper.multiline_text((card_width * .53, card_height / 2), caption,
                             font=label_font, fill="#242C34", align="center", anchor="mm", spacing=3)
        path = output.with_name(f"collage-card-{index}.png")
        card.save(path)
        x = width * .07 + cell_width * (index % columns + .5)
        y = height * .37 + cell_height * (index // columns + .5)
        entry = spec.beats[index].seconds if index < len(spec.beats) else duration * .07 + index * duration * .50 / len(labels)
        animation = motion.fly_in(entry, x, y, width, height, "L" if index % 2 else "R",
                                  spin=7, dur=min(.65, duration * .23))
        layers.append(motion.Layer(path, animation, sway=.4))
    writer = _frames(output, (width, height), fps)
    try:
        for index in range(ceil(duration * fps)):
            if cancel.is_set():
                raise RecipeError("Collage animation cancelled.")
            frame = background.copy()
            for layer in layers:
                layer.draw(frame, index / fps)
            writer.send(frame.convert("RGB").tobytes())
    finally:
        writer.close()
