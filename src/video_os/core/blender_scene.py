"""A bounded Blender Cycles stage for app-authored product or orbital geometry."""
from fractions import Fraction
from hashlib import file_digest
import json
from math import ceil, cos, pi, sin
import os
from pathlib import Path
import re
import subprocess
import sys
from time import monotonic, sleep
from zipfile import BadZipFile, ZipFile

from video_os.core.recipes import RecipeError

WHEEL_NAME = "bpy-4.5.3-cp311-cp311-manylinux_2_28_x86_64.whl"
WHEEL_URL = ("https://files.pythonhosted.org/packages/94/7d/d37940096b04c2229447af5a24dbf2d73514e306a8512319f40fd2de46ca/"
             + WHEEL_NAME)
WHEEL_SHA256 = "8badbbeacce3317ca45c0963aa660f2587e2b3b707f618f9ea9af217e4049ec7"
WHEEL_KEY = "runtime/engines/blender/" + WHEEL_SHA256 + "/" + WHEEL_NAME


def isolate_blender(task, output, cancel):
    cache = output.parents[3] / "blender-runtime"
    package_path = cache / "packages"
    if not (package_path / ".ready").is_file():
        cache.mkdir(mode=0o700, exist_ok=True)
        wheel = Path(task["runtime_wheel"])
        assets = Path(os.environ.get("VIDEO_OS_SCENE_ASSETS", "/opt/video-os-worker/scene-assets"))
        try:
            with wheel.open("rb") as content:
                if file_digest(content, "sha256").hexdigest() != WHEEL_SHA256:
                    raise RecipeError("Blender wheel failed SHA-256 validation.")
            dependencies = sorted((assets / "blender-deps").glob("*.whl"))
            if not dependencies:
                raise RecipeError("The worker does not have the pinned Blender dependencies.")
            for source in [*dependencies, wheel]:
                with ZipFile(source) as package:
                    for member in package.infolist():
                        if cancel.is_set():
                            raise RecipeError("Blender installation cancelled.")
                        if not (package_path / member.filename).resolve().is_relative_to(package_path):
                            raise RecipeError("Blender wheel contains an invalid package path.")
                        package.extract(member, package_path)
            (package_path / ".ready").touch()
        except (OSError, BadZipFile) as error:
            raise RecipeError("The temporary worker could not install the pinned Blender runtime.") from error
    params = output.with_suffix(".scene.json")
    params.write_text(json.dumps({"resolution": task["resolution"], "fps": task["fps"],
                                  "duration": task["duration"], "accent": task["graphic"]["accent"]}))
    env = {"PATH": os.defpath, "HOME": str(output.parent), "TMPDIR": str(output.parent),
           "PYTHONPATH": str(package_path), "OPENBLAS_NUM_THREADS": "1", "PYTHONDONTWRITEBYTECODE": "1",
           "LD_LIBRARY_PATH": "/opt/video-os-worker/scene-assets/browser-lib"}
    with output.with_suffix(".blender.log").open("wb") as log:
        command = [sys.executable, str(Path(__file__).resolve()), str(params), str(output)]
        process = subprocess.Popen(command, env=env, stdout=log, stderr=subprocess.STDOUT)
        deadline = monotonic() + 240
        while process.poll() is None:
            if cancel.is_set() or monotonic() > deadline:
                process.kill()
                process.wait()
                raise RecipeError("Blender render timed out or was cancelled.")
            sleep(.25)
    if process.returncode:
        message = output.with_suffix(".blender.log").read_text(errors="replace").splitlines()
        kind = next((x.split(":")[0] for x in reversed(message) if x.startswith(("ImportError", "ModuleNotFoundError", "RuntimeError", "TypeError"))), "render")
        missing = next((match[1] for line in message
                        if (match := re.search(r"(lib[A-Za-z0-9_.+-]+\.so(?:\.[0-9]+)*): cannot open shared object", line))), None)
        if missing:
            print(f"Blender dependency unavailable: {missing}", flush=True)
        else:
            frames = [match[1] for line in message if (match := re.search(r'blender_scene\.py", line ([0-9]+)', line))]
            print(f"Blender process exit {process.returncode}, {kind}, adapter frames {','.join(frames)}", flush=True)
        raise RecipeError("Blender " + kind + " failed on the isolated worker.")


def render(settings, output):
    import bpy
    from mathutils import Vector

    bpy.ops.wm.read_factory_settings(use_empty=True)
    scene = bpy.context.scene
    width, height = map(int, settings["resolution"].split("x"))
    fps = settings["fps"]
    duration = settings["duration"]
    output_frames = ceil(fps * duration)
    frames = min(15, max(2, output_frames))
    scale = min(1, 640 / max(width, height))
    raster_width, raster_height = [max(2, round(length * scale / 2) * 2) for length in (width, height)]
    scene.render.engine = "CYCLES"
    scene.cycles.device = "CPU"
    scene.cycles.samples = 5
    scene.cycles.use_denoising = False
    scene.render.resolution_x, scene.render.resolution_y, scene.render.resolution_percentage = raster_width, raster_height, 100
    scene.render.threads_mode, scene.render.threads, scene.render.fps = "FIXED", 2, fps
    scene.frame_start, scene.frame_end = 1, frames
    scene.world = bpy.data.worlds.new("Stage atmosphere")
    scene.world.color = (.12, .14, .21)

    def material(name, color, metallic, roughness):
        result = bpy.data.materials.new(name)
        result.use_nodes = True
        surface = result.node_tree.nodes.get("Principled BSDF")
        surface.inputs["Base Color"].default_value = (*color, 1)
        surface.inputs["Metallic"].default_value = metallic
        surface.inputs["Roughness"].default_value = roughness
        return result

    accent = tuple(int(settings["accent"][i:i+2],16)/255 for i in (1,3,5))
    earth = material("Faceted surface", tuple(v*.55 for v in accent), .28, .29)
    metal = material("Orbit ring", (1,.56,.19), .76, .22)
    floor = material("Stage floor", (.045,.052,.078), .12, .7)
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=1.02, location=(0,0,1.43))
    planet = bpy.context.object
    planet.data.materials.append(earth)
    bpy.ops.mesh.primitive_torus_add(major_radius=1.54, minor_radius=.045, major_segments=48, minor_segments=12,
                                   location=(0,0,1.43), rotation=(.27,.56,.22))
    ring = bpy.context.object
    ring.data.materials.append(metal)
    bpy.ops.mesh.primitive_plane_add(size=200)
    bpy.context.object.data.materials.append(floor)

    def look(node, target):
        node.rotation_euler = (Vector(target) - node.location).to_track_quat("-Z","Y").to_euler()

    bpy.ops.object.camera_add()
    camera = bpy.context.object
    scene.camera = camera
    camera.data.lens = 45
    camera_frames = [(1, 0), (frames, 1)] if frames == 2 else [(1, 0), (max(2, frames // 2), .5), (frames, 1)]
    for frame, t in camera_frames:
        angle = .76 + t * 1.22
        camera.location = (5.8*cos(angle), 5.8*sin(angle), 3.5 - .25*t)
        look(camera, (0,0,1.38))
        camera.keyframe_insert("location", frame=frame)
        camera.keyframe_insert("rotation_euler", frame=frame)
        planet.rotation_euler.z = t * pi
        planet.keyframe_insert("rotation_euler", frame=frame)
    for location,power,color,size in [((-.6,2.8,5.5),500,(.7,.83,1),4), ((-3,-2,3.4),330,(1,.68,.42),3)]:
        bpy.ops.object.light_add(type="AREA", location=location)
        light = bpy.context.object
        light.data.energy, light.data.color, light.data.shape, light.data.size = power, color, "DISK", size
        look(light,(0,0,1.1))

    scene.render.image_settings.file_format = "PNG"
    scene.render.filepath = str(Path(output).with_suffix("")) + "-bpy-"
    bpy.ops.render.render(animation=True)
    import imageio_ffmpeg
    source_rate = Fraction(frames, 1) / Fraction(str(duration)).limit_denominator(10000)
    filters = (f"tpad=stop_mode=clone:stop_duration={duration:.3f},"
               f"framerate=fps={fps}:interp_start=0:interp_end=255:scene=100,scale={width}:{height}:flags=lanczos")
    subprocess.run([imageio_ffmpeg.get_ffmpeg_exe(), "-nostdin", "-loglevel", "error", "-y", "-framerate", str(source_rate),
                    "-i", scene.render.filepath + "%04d.png", "-vf", filters, "-frames:v", str(output_frames),
                    "-an", "-c:v", "libx264", "-preset", "veryfast",
                    "-threads", "2", "-pix_fmt", "yuv420p", "-movflags", "+faststart", str(output)], check=True)


if __name__ == "__main__":
    render(json.loads(Path(sys.argv[1]).read_text()), Path(sys.argv[2]))
