"""Record a completed worker qualification in the existing registry and compatibility ledger."""

import json
from pathlib import Path
import sys

from video_os.config import Settings
from video_os.container import Container
from video_os.core.archive import digest
from video_os.core.scene_engines import (ART, BLENDER, CHART, COMPOSE, HYPERFRAMES, MANIM, ORBIT, REMOTION,
                                         SCENE_BINDINGS, STICKMAN, VINYL, VOX)
from video_os.core.scene_engines import ART_MOTION, CARTOON, DRAWN, MAP, PAINTED, STYX

if len(sys.argv) != 2:
    raise SystemExit("Usage: record-qualification.py PATH_TO_QUALIFICATION_JOB_JSON")

path = Path(sys.argv[1])
job = json.loads(path.read_text())
plan, result = job["plan"], job["result"]
qa = result.get("qa") or {}
artifact = result.get("artifact") or {}
if (job["status"] != "COMPLETED" or not job["approved"] or not qa.get("passed")
        or not qa.get("cloud_instance_id") or not all(qa["checks"].values())
        or digest(path.with_name("verified.mp4")) != artifact.get("sha256")):
    raise SystemExit("Qualification lacks an approved worker run and verified export.")

bindings = {
    CHART: ("matplotlib-animation-v1", ["data_visualization", "scientific_visualization", "rendering", "mp4_output"],
            ["Matplotlib 3.10.8", "NumPy", "FFmpeg"], "Application-owned animated horizontal bar-chart adapter."),
    STICKMAN: ("stickman-scene-v1", ["2d_character_animation", "stickman_animation", "character_acting", "rendering", "mp4_output"],
               ["Pinned Stickman Canvas engine files", "Playwright Chromium", "Node", "FFmpeg"],
               "Silent 2D scenes with a consistent included rig, bounded actions, sets and camera directions."),
    VINYL: ("paper-vinyl-scene-v1", ["music_video_visuals", "3d_environment_generation", "rendering", "mp4_output"],
            ["Pinned Paper Vinyl Three.js player", "Playwright Chromium with SwiftShader", "Node", "FFmpeg"],
            "Original Three.js mechanical world driven by supplied beat cues. The Blender and custom-world paths are separate."),
    VOX: ("vox-local-motion-v1", ["infographic_generation", "paper_cut_visuals", "image_animation", "rendering", "mp4_output"],
          ["Pinned Vox Director motion.py", "Pillow", "FFmpeg"],
          "The local keyframed paper-collage renderer. Atlas Cloud and external image/video models are separate."),
    HYPERFRAMES: ("hyperframes-motion-title-v1", ["kinetic_typography", "scene_composition", "rendering", "mp4_output"],
                  ["HyperFrames Core 0.10.75 runtime", "GSAP", "Chromium", "FFmpeg"],
                  "Pinned offline HyperFrames timeline and deterministic render-seek for structured graphic scenes."),
    REMOTION: ("remotion-motion-title-v1", ["kinetic_typography", "scene_composition", "rendering", "mp4_output"],
               ["Remotion 4.0.551", "Remotion Player", "React", "Chromium", "FFmpeg"],
               "Pinned Remotion player evaluates React frame compositions. Usage depends on licence eligibility."),
    ORBIT: ("orbital-visualizer-v1", ["3d_environment_generation", "scientific_visualization", "rendering", "mp4_output"],
            ["NumPy", "FFmpeg", "Kaggle PyTorch CUDA where independently qualified"],
            "Procedural original orbital scenes. The qualification in this record exercises NumPy CPU."),
    BLENDER: ("blender-cycles-orbit-v1", ["3d_environment_generation", "keyframe_animation", "rendering", "mp4_output"],
              ["Blender 4.5.3", "FFmpeg", "SHA-256-pinned bpy wheel"],
              "Headless Blender Cycles CPU orbit scenes. The worker uses a bounded set of native frames and interpolates the export timeline."),
    MANIM: ("manim-cairo-geometry-v1", ["scientific_visualization", "keyframe_animation", "rendering", "mp4_output"],
            ["Manim CE 0.22.1", "ManimPango", "Cairo", "Pango", "PyAV"],
            "Pinned Manim CE Cairo renderer with an application-owned right-triangle geometry scene."),
    ART_MOTION: ("huashu-keynote-clip-v1", ["kinetic_typography", "scene_composition", "rendering", "mp4_output"],
                 ["Pinned Huashu clip runtime and fonts", "Chromium", "FFmpeg"],
                 "Silent Keynote UI grammar with approved cue times and optional animated numeric reveal."),
    DRAWN: ("handdrawn-layer-reveal-v1", ["image_animation", "scene_composition", "rendering", "mp4_output"],
            ["Pinned drawing-plate scene renderer", "Remotion Player", "Chromium", "FFmpeg"],
            "Layered ink-to-colour reveal using a supplied illustration. Shared composition owns transitions and audio."),
    CARTOON: ("cartoon-native-rig-v1", ["3d_character_animation", "character_acting", "keyframe_animation", "rendering", "mp4_output"],
              ["Pinned Cartoon Shorts Kit geometry", "Three.js", "Chromium SwiftShader", "FFmpeg"],
              "Procedural cartoon rig with stable wardrobe, proportions, seeded linework, locomotion and reactions."),
    PAINTED: ("claude-animation-painted-v1", ["image_animation", "keyframe_animation", "rendering", "mp4_output"],
              ["Pinned ClaudeAnimationBase paper and brush runtime", "p5.js", "p5.brush", "Chromium SwiftShader"],
              "Original bounded painted landscape and animated lantern. The upstream mascot and example media are excluded."),
    MAP: ("map-shorts-scenic-route-v1", ["map_animation", "scientific_visualization", "rendering", "mp4_output"],
          ["Pinned Map Shorts Web Mercator", "Natural Earth 5.1.2", "Pillow", "NumPy"],
          "Offline schematic coastline and animated route with original art direction. No elevation or road routing."),
    STYX: ("styx-actor-stage-v1", ["3d_character_animation", "character_acting", "keyframe_animation", "rendering", "mp4_output"],
           ["Pinned Styx native runtime", "Three.js", "Chromium SwiftShader"],
           "Native Styx animated actor in an original procedural scene. Third-party props and upstream sample footage are excluded."),
}
stages = {s.get("engine"): s for s in qa["stage_timings"]}
qualified = {engine: definition for engine, definition in bindings.items() if engine in stages}
if not qualified or set(qa["executed_engines"]) - {ART, COMPOSE, *qualified}:
    raise SystemExit("Unexpected qualification bindings.")
for engine in qualified:
    if stages[engine].get("upstream_commit") != SCENE_BINDINGS[engine].commit:
        raise SystemExit(f"Qualification lacks the pinned execution evidence for {engine}.")
if COMPOSE not in qa["executed_engines"]:
    raise SystemExit("Qualification lacks a verified FFmpeg handoff.")

settings = Settings.from_env()
if not settings.secure_deployment or not settings.db_url or not settings.db_url.startswith("postgresql"):
    raise SystemExit("This promotion requires the configured secure PostgreSQL deployment.")
if settings.aws_mode != "real":
    raise SystemExit("This promotion requires the configured live compute provider.")
container = Container(settings)
if not container.production.compute or plan["runtime_key"] != container.production.compute.runtime_key:
    raise SystemExit("The qualified bundle is not the configured release runtime.")

job_note = f"EC2 qualification job {job['id']}, verified result SHA-256 {artifact['sha256']}"
for engine_id, (adapter, capabilities, dependencies, limitation) in qualified.items():
    current = container.registry.get(engine_id)
    if any(job_note in source.note for source in current.evidence.sources) and current.production_approved:
        continue
    manifest = current.as_dict()
    manifest["repository"]["commit"] = SCENE_BINDINGS[engine_id].commit
    manifest.update(lifecycle_status="benchmarked", installed=True, available_for_selection=True,
                    production_approved=True, inputs=["storyboard"], outputs=["mp4"],
                    capabilities=capabilities, dependencies=dependencies)
    manifest["evidence"].update(implementation_tested=True, integration_tested=True, benchmarked=True,
                                evidence_level="benchmarked")
    manifest["evidence"]["sources"].append({"type": "test_run", "note": job_note})
    manifest["hardware"].update(gpu_required=False, ram_gb_min=max(manifest["hardware"].get("ram_gb_min") or 0, .6),
                                gpu_vram_gb_min=0)
    manifest["integration"].update(adapter_status="installed", adapter_id=adapter, limitations=[limitation])
    manifest["benchmarks"].append({
        "benchmark_id": "qualification-" + job["id"] + "-" + engine_id,
        "commit": SCENE_BINDINGS[engine_id].commit,
        "scenario": job["title"],
        "environment": "ec2_cpu",
        "hardware_environment": "t3.small isolated worker",
        "render_time_seconds": stages[engine_id]["seconds"],
        "notes": ["Measured individual stage time within a completed hybrid run. " + job_note],
    })
    container.registry.register(manifest, source="qualified-runtime", allow_approved=True, replace=True)

for engine_id in ({ART} & set(stages)) | set(qualified):
    if container.compatibility.evaluate(container.registry.get(engine_id), container.registry.get(COMPOSE)).test_status != "passed":
        container.compatibility.record_test(engine_id, COMPOSE, True, environment="ec2_cpu", notes=job_note)
print("Recorded", len(qualified), "qualified external scene bindings and verified handoffs.")
