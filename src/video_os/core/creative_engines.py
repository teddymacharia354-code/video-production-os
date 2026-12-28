"""Application-owned silent scene adapters for specific upstream entrypoints."""
from base64 import b64decode, b64encode
from importlib.util import module_from_spec, spec_from_file_location
import io
import json
from math import ceil

from PIL import Image, ImageDraw, ImageFont

from video_os.core.recipes import RecipeError


def render_browser(engine, graphic, task, output, cancel):
    from playwright.sync_api import sync_playwright
    from video_os.core.scene_engines import _browser_assets, _frames

    root, browser_path = _browser_assets(engine, engine)
    width, height = map(int, task["resolution"].split("x"))
    duration, fps = task["duration"], task["fps"]
    origin = "https://scene-runtime.invalid/"
    plate_blob = None
    if task.get("source_image_path"):
        with Image.open(task["source_image_path"]) as source:
            source.thumbnail((1440, 1440))
            plate = io.BytesIO()
            source.convert("RGB").save(plate, format="PNG")
        plate_blob = plate.getvalue()
    software_gl = engine in {"cartoon-shorts-kit", "claude-animation-base", "styx-3d-stickman"}
    args = (["--use-gl=angle", "--use-angle=swiftshader", "--enable-unsafe-swiftshader",
             "--single-process", "--disable-gpu-sandbox"] if software_gl else ["--disable-gpu"])

    def intercept(route):
        uri = route.request.url
        path = (root / uri.removeprefix(origin).split("?", 1)[0]).resolve()
        if uri == origin + "plate.png" and plate_blob:
            route.fulfill(body=plate_blob, content_type="image/png")
        elif uri == origin + "stage.html":
            route.fulfill(body='<!doctype html><body style="margin:0;overflow:hidden"><div id="root"></div></body>', content_type="text/html")
        elif uri.startswith(origin) and path.is_relative_to(root.resolve()) and path.is_file():
            route.fulfill(path=path)
        else:
            route.abort()

    params = {"width": width, "height": height, "fps": fps, "duration": duration,
              "frames": ceil(duration * fps), "graphic": graphic.model_dump(), "profile": task.get("character_profile")}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=browser_path, args=args, timeout=15000)
        try:
            page = browser.new_page(viewport={"width": width, "height": height})
            page.route("**/*", intercept)
            if engine == "huashu-art-motion":
                scenes = [graphic.title, *graphic.labels[:3]]
                reveals = [0.] + [duration * (i + 1) / (len(scenes) + .45) for i in range(len(scenes) - 1)]
                if graphic.beats:
                    reveals = [0.] + [(graphic.beats[i].seconds if i < len(graphic.beats) else v)
                                      for i, v in enumerate(reveals[1:])]
                cues = [{"at": t, "kind": "card", "text": label, "data": {"icon": "clock"}}
                        for t, label in zip(reveals, scenes, strict=True)]
                if graphic.chart:
                    point = graphic.chart[0]
                    cues[-1] = {"at": reveals[-1], "kind": "number", "text": point.label,
                                "data": {"value": point.value, "suffix": graphic.units}}
                clip = {"grammar": "t2_keynote_ui", "duration": duration, "width": width, "height": height, "fps": fps,
                        "theme": {"name": "navy", "accent": graphic.accent}, "cues": cues}
                page.add_init_script("window.CLIP_SPEC = " + json.dumps(clip))
                page.goto(origin + "clip.html?render=1", wait_until="domcontentloaded")
                page.wait_for_function("window.__ready || window.__bootFailed", timeout=15000)
                if page.evaluate("Boolean(window.__bootFailed)"):
                    raise RecipeError("The pinned Huashu Keynote grammar could not boot.")
                seek = lambda n: page.evaluate("t => window.renderFrame(t)", n / fps)
            elif engine == "claude-animation-base":
                page.add_init_script("window.productionScene = " + json.dumps(params))
                page.goto(origin + "index.html?render=1", wait_until="domcontentloaded")
                page.wait_for_function("() => window.ready && typeof window.videoOsFrame === 'function'", timeout=20000)
                seek = lambda n: page.evaluate("t => window.videoOsFrame(t)", n / fps)
            else:
                page.goto(origin + "stage.html", wait_until="domcontentloaded")
                page.add_script_tag(path=str(root / "scene.js"))
                page.evaluate("params => window.videoOsInit(params)", params)
                page.wait_for_function("() => typeof window.videoOsFrame === 'function'", timeout=15000)
                seek = lambda n: page.evaluate("n => window.videoOsFrame(n)", n)
            writer = _frames(output, (width, height), fps)
            try:
                for frame in range(ceil(duration * fps)):
                    if cancel.is_set():
                        raise RecipeError("Scene render cancelled.")
                    data = seek(frame)
                    if engine == "story-to-handdrawn-video":
                        page.wait_for_function("f => Number(document.querySelector('[data-video-os-frame]')?.dataset.videoOsFrame) === f",
                                               arg=frame, timeout=4000)
                        if frame == ceil(duration * fps) - 1:
                            visible_plate = page.evaluate("""() => Array.from(document.querySelectorAll('img')).some(img => {
                                const box = img.getBoundingClientRect();
                                return img.complete && img.naturalWidth > 0 && box.height > 20 && box.width > 20 &&
                                       box.bottom <= innerHeight + 1 && box.right <= innerWidth + 1;
                            })""")
                            if not visible_plate:
                                raise RecipeError("The final hand-drawn illustration is missing or out of frame.")
                    image_bytes = (b64decode(data.partition(",")[2]) if isinstance(data, str) and data.startswith("data:image/")
                                   else page.screenshot(type="jpeg", quality=92, timeout=8000))
                    with Image.open(io.BytesIO(image_bytes)) as shot:
                        image = shot.convert("RGB")
                        if image.size != (width, height):
                            image = image.resize((width, height), Image.Resampling.LANCZOS)
                        writer.send(image.tobytes())
            finally:
                writer.close()
        finally:
            browser.close()


def render_map(graphic, task, output, cancel):
    """Use pinned Map Shorts projection and offline Natural Earth land polygons."""
    from video_os.core.scene_engines import _browser_assets, _frames

    root, _ = _browser_assets("map-shorts", "map-shorts")
    loader = spec_from_file_location("video_os_pinned_map_geo", root / "geo.py")
    geo = module_from_spec(loader)
    loader.loader.exec_module(geo)
    width, height = map(int, task["resolution"].split("x"))
    fps, duration = task["fps"], task["duration"]
    route = [tuple(map(float, geo.merc(p.longitude, p.latitude))) for p in graphic.route]
    left, right = min(x for x, _ in route), max(x for x, _ in route)
    top, bottom = min(y for _, y in route), max(y for _, y in route)
    extent = max(right - left, bottom - top, .012)
    center = ((left + right) / 2, (top + bottom) / 2)
    features = json.loads((root / "natural-earth-land.geojson").read_text())["features"]
    shapes = []
    for item in features:
        geometry = item["geometry"]
        polygons = geometry["coordinates"] if geometry["type"] == "MultiPolygon" else [geometry["coordinates"]]
        for polygon in polygons:
            flat = polygon[0]
            mx, my = geo.merc([p[0] for p in flat], [p[1] for p in flat])
            if min(mx) <= center[0] + extent * 4 and max(mx) >= center[0] - extent * 4 and (
                    min(my) <= center[1] + extent * 4 and max(my) >= center[1] - extent * 4):
                shapes.append(list(zip(mx, my)))
    small = min(width, height)
    heading = ImageFont.load_default(size=max(15, int(small * .05)))
    label = ImageFont.load_default(size=max(11, int(small * .033)))
    footer = ImageFont.load_default(size=max(9, int(small * .029)))
    from math import hypot
    lengths = [hypot(b[0] - a[0], b[1] - a[1]) for a, b in zip(route, route[1:])]
    writer = _frames(output, (width, height), fps)
    try:
        for frame in range(ceil(fps * duration)):
            if cancel.is_set():
                raise RecipeError("Scenic route cancelled.")
            t = min(1., frame / max(1, ceil(duration * fps) - 1))
            progress = min(1., max(0., (t - .08) / .77))
            progress = progress ** 2 * (3 - 2 * progress)
            extent_px = small / (extent * (1.53 + .38 * (1 - t)))
            project = lambda p: (width * .5 + (p[0] - center[0]) * extent_px,
                                 height * .54 + (p[1] - center[1]) * extent_px)
            scene = Image.new("RGB", (width, height), "#132C3D")
            draw = ImageDraw.Draw(scene)
            for land in shapes:
                draw.polygon([project(p) for p in land], fill="#385950", outline="#629189", width=1)
            draw.line([project(p) for p in route], fill="#92AAA2", width=1)
            distance = sum(lengths) * progress
            travelled = [route[0]]
            for i, segment in enumerate(lengths):
                if distance < segment:
                    a, b = route[i], route[i + 1]
                    fraction = distance / segment
                    travelled.append(tuple(x + (y - x) * fraction for x, y in zip(a, b)))
                    break
                travelled.append(route[i + 1])
                distance -= segment
            draw.line([project(p) for p in travelled], fill=graphic.accent, width=max(2, small // 120))
            x, y = project(travelled[-1])
            draw.ellipse((x-5, y-5, x+5, y+5), fill=graphic.accent, outline="#101D26", width=2)
            for i, (p, place) in enumerate(zip(route, graphic.route)):
                if i in {0, len(route)-1} or t > i / len(route):
                    a, b = project(p)
                    draw.text((a+8, b+3), place.label, fill="#F5F0D9", font=label, stroke_width=2, stroke_fill="#17333C")
            draw.rectangle((0, 0, width, int(small * .16)), fill="#102432")
            draw.text((small*.05, small*.046), graphic.title[:60], font=heading, fill="#EAF6EC")
            draw.text((small*.04, height-small*.07), "Natural Earth · schematic route", font=footer, fill="#D1E8DF")
            writer.send(scene.tobytes())
    finally:
        writer.close()
