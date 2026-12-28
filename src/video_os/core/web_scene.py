"""Render structured motion graphics with pinned upstream browser runtimes."""
from io import BytesIO
from math import ceil

from PIL import Image

from video_os.core.recipes import RecipeError

HYPERFRAMES = "hyperframes"
REMOTION = "remotion-runtime"


HYPERFRAME_HTML = """
<!doctype html><html><head><meta charset="utf-8"><style>
*{box-sizing:border-box}body{margin:0;background:#141c28;color:#f2f8ff;font-family:Arial,sans-serif}
#motion{position:absolute;inset:0;padding:7vh 9vw;display:flex;flex-direction:column;justify-content:center;
background:radial-gradient(ellipse at top right,#284552,#141c28 70%);gap:2.4vh;overflow:hidden}
#rule{height:5px;width:20vw;background:var(--accent);transform-origin:left}
h1{font-size:8vh;line-height:1.05;margin:0;max-width:84vw;overflow-wrap:anywhere}
#labels{display:flex;flex-wrap:wrap;gap:1.4vh}.chip{background:#304357;padding:1.3vh 1.9vw;
font-size:3.8vh;border-radius:8px;border:1px solid var(--accent);max-width:80vw;overflow-wrap:anywhere}
</style></head><body><main id="motion" data-composition-id="motion" data-start="0">
<div id="rule"></div><h1></h1><div id="labels"></div></main></body></html>"""


def _mount_hyperframes(page, root, spec):
    page.set_content(HYPERFRAME_HTML)
    page.add_script_tag(path=str(root / "gsap.min.js"))
    page.evaluate("""(o) => {
      const root=document.getElementById('motion');
      root.dataset.width=o.width; root.dataset.height=o.height; root.dataset.duration=o.duration;
      root.style.setProperty('--accent',o.accent);
      root.querySelector('h1').textContent=o.title;
      for(const label of o.labels.slice(0,5)){
        const chip=document.createElement('div'); chip.className='chip';chip.textContent=label;
        root.querySelector('#labels').append(chip);
      }
      const gsap=window.gsap,t=gsap.timeline({paused:true});
      t.fromTo(root.querySelector('#rule'),{scaleX:.03},{scaleX:1,duration:Math.min(.62,o.duration*.45)},0);
      t.fromTo(root.querySelector('h1'),{x:28,opacity:.1},{x:0,opacity:1,duration:Math.min(.75,o.duration*.62)},0);
      const chips=[...root.querySelectorAll('.chip')];
      chips.forEach((el,i)=>t.fromTo(el,{y:24,opacity:0},{y:0,opacity:1,ease:'power2.out',duration:Math.min(.55,o.duration*.36)},
        Math.min(o.duration*.49,.2+i*.15)));
      t.to({}, {duration:o.duration},0);
      window.__timelines={motion:t};
    }""", spec)
    page.add_script_tag(path=str(root / "hyperframe.runtime.iife.js"))
    page.wait_for_function("window.__renderReady && typeof window.__player?.renderSeek === 'function'", timeout=10000)
    return lambda index: page.evaluate("t => window.__player.renderSeek(t)", index / spec["fps"])


def _mount_remotion(page, root, spec):
    page.set_content('<!doctype html><html><body style="margin:0;background:#101b27"><div id="root"></div></body></html>')
    page.add_script_tag(path=str(root / "scene.js"))
    page.evaluate("o => window.videoOsInstall(o)", spec)
    page.wait_for_function("typeof window.videoOsSeek === 'function'", timeout=10000)

    def seek(index):
        page.evaluate("f => window.videoOsSeek(f)", index)
        page.wait_for_function("f => Number(document.querySelector('[data-video-os-frame]')?.dataset.videoOsFrame) === f",
                               arg=index, timeout=5000)
    return seek


def render_motion_title(engine, spec, task, output, cancelled):
    from playwright.sync_api import sync_playwright
    from video_os.core.scene_engines import _browser_assets, _frames

    root, executable = _browser_assets(engine, engine)
    width, height = map(int, task["resolution"].split("x"))
    fps, duration = task["fps"], task["duration"]
    params = {"width": width, "height": height, "fps": fps, "duration": duration,
              "frames": ceil(duration * fps), **spec.model_dump(include={"title", "accent", "labels"})}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(executable_path=executable, timeout=15000, args=["--disable-gpu"])
        try:
            page = browser.new_page(viewport={"width": width, "height": height}, device_scale_factor=1)
            page.route("**/*", lambda route: route.abort())
            seek = _mount_hyperframes(page, root, params) if engine == HYPERFRAMES else _mount_remotion(page, root, params)
            writer = _frames(output, (width, height), fps)
            try:
                for index in range(params["frames"]):
                    if cancelled.is_set():
                        raise RecipeError("The browser scene was cancelled.")
                    seek(index)
                    png = page.screenshot(type="jpeg", quality=94, timeout=8000)
                    with Image.open(BytesIO(png)) as frame:
                        writer.send(frame.convert("RGB").tobytes())
            finally:
                writer.close()
        finally:
            browser.close()
