"""Creative strategy comparison and approval-bound scene production."""

from itertools import product
from pathlib import Path
from threading import Event
from time import monotonic

from video_os.core.archive import digest
from video_os.core.audio import mix_audio, timeline_length
from video_os.core.engine_runtime import EngineArtifact, EngineRuntime
from video_os.core.inventory import creative_guidance, readiness
from video_os.core.ir import CameraInstruction, CameraKeyframe
from video_os.core.manifest import CompatibilityLevel, EngineManifest
from video_os.core.preview_render import render_scenes
from video_os.core.recipes import Recipe, RecipeError
from video_os.core.registry import RegistryError
from video_os.core.scene_art import SceneGraphic
from video_os.core.scene_engines import ART, COMPOSE, MIME, ORBIT, SCENE_BINDINGS, render_scene_art

GENERATED = "generated:"
BINDINGS = frozenset({*SCENE_BINDINGS, COMPOSE})
METHOD_CAPABILITIES = {"card": "scene_composition", "diagram": "infographic_generation",
                       "wireframe": "scientific_visualization", "uploaded": "timeline_editing",
                       "chart": "data_visualization", "character": "2d_character_animation",
                       "vinyl": "paper_cut_visuals", "collage": "paper_cut_visuals",
                       "orbit": "3d_environment_generation", "motion_title": "kinetic_typography",
                       "geometry": "scientific_visualization", "art_motion": "kinetic_typography",
                       "drawn_story": "image_animation", "cartoon": "character_acting", "scenic_route": "map_animation",
                       "painted": "image_animation", "styx3d": "3d_character_animation"}


def intermediate_specs(hybrid):
    return {f"{stage}.{task.get('expected_output', 'png')}": MIME[task.get("expected_output", "png")]
            for stage, task in (hybrid or {}).get("tasks", {}).items()}


class HybridPlanner:
    bindings = BINDINGS

    def __init__(self, registry, compatibility, graph, recipes):
        self.registry, self.compatibility, self.graph, self.recipes = registry, compatibility, graph, recipes

    def design(self, channel, request, scenes, feedback=(), target="bounded_cpu"):
        graph_caps = set()
        scene_choices = []
        manifests_by_id = {engine.engine_id: engine for engine in self.registry.list()}
        compositor = self.registry.get(COMPOSE)
        self._require(compositor, channel, target)
        blockers = {engine_id: self._exclusion(manifest, channel, target)
                    for engine_id, manifest in manifests_by_id.items()}
        for engine_id in SCENE_BINDINGS.keys() & manifests_by_id.keys():
            if blockers[engine_id] is not None:
                continue
            transfer = self.compatibility.evaluate(manifests_by_id[engine_id], compositor)
            if transfer.compatibility != CompatibilityLevel.DIRECT or transfer.test_status == "failed":
                blockers[engine_id] = "no acceptable direct handoff to the compositor"
        available = {engine for engine, problem in blockers.items() if problem is None}
        for incoming, scene in zip(request.scenes, scenes, strict=True):
            graphic = incoming.graphic
            unknown = self.registry.taxonomy.validate_ids(incoming.capability_hints)
            if unknown:
                raise RecipeError(f"{scene.scene_id} has unknown capability hints: {', '.join(unknown)}.")
            graph_caps.update(incoming.capability_hints)
            if incoming.locked_engine:
                try:
                    locked = self.registry.get(incoming.locked_engine)
                except RegistryError:
                    raise RecipeError(f"{scene.scene_id} locks an engine absent from the catalogue.") from None
                self._require(locked, channel, target)
            methods = SceneGraphic.methods(graphic) if graphic else ["uploaded"]
            if graphic and len(graphic.labels) < 2:
                methods = [method for method in methods if method != "diagram"]
            if not methods:
                raise RecipeError("A requested flow diagram needs two or more labels.")
            if graphic:
                try:
                    for method in methods:
                        graphic.validate_method(method, incoming.seconds)
                except ValueError as error:
                    raise RecipeError(str(error)) from None
            engines = {
                method: [engine_id for engine_id, binding in SCENE_BINDINGS.items()
                         if method in binding.methods and incoming.seconds <= binding.max_seconds
                         and (request.compute != "kaggle_gpu" or method != "orbit" or engine_id == ORBIT)]
                if graphic else [COMPOSE]
                for method in methods
            }
            options = [self._score(method, incoming, channel, feedback, engine_id)
                       for method in methods for engine_id in engines[method]
                       if engine_id in available and (not incoming.locked_engine or engine_id == incoming.locked_engine)]
            if not options:
                eligible = {engine_id for ids in engines.values() for engine_id in ids}
                if len(eligible) == 1:
                    engine_id = next(iter(eligible))
                    if reason := blockers.get(engine_id):
                        raise RecipeError(f"{manifests_by_id[engine_id].name}: {reason}.")
                raise RecipeError(f"{scene.scene_id} has no approved binding for the requested method, engine, duration and compute target.")
            options.sort(key=lambda choice: (-choice["score"], choice["method"], choice["engine"]))
            graph_caps.update(METHOD_CAPABILITIES[method] for method in methods)
            scene_choices.append((scene, options))

        graph_engines, graph_source = self.graph.capability_engines(sorted(graph_caps))
        candidates = [{"id": m.engine_id, "name": m.name, "readiness": readiness(m, self.bindings),
                       "matched": sorted(graph_caps.intersection(m.capabilities)), "licence": m.licensing.repository_license,
                       "blocked": blockers[m.engine_id],
                       "benchmark_samples": [
                           {"scenario": run.scenario, "stage_seconds": run.render_time_seconds,
                            "environment": run.environment, "commit": run.commit}
                           for run in m.benchmarks[-3:] if run.render_time_seconds is not None
                       ]}
                      for m in manifests_by_id.values() if (graph_caps.intersection(m.capabilities) or m.engine_id in graph_engines)
                      and not m.engine_id.startswith("mock_")]
        # Retain only the eight strongest prefixes and present up to three distinct complete strategies.
        beam = [(0.0, [])]
        for _, options in scene_choices:
            beam = sorted(((score + candidate["score"], [*picks, candidate])
                           for (score, picks), candidate in product(beam, options)),
                          key=lambda choice: -choice[0])[:8]
        strategies = [{"index": index, "predicted_score": round(total / len(scenes), 2),
                       "scenes": [{"scene_id": scene.scene_id, **choice}
                                  for (scene, _), choice in zip(scene_choices, choices, strict=True)]}
                      for index, (total, choices) in enumerate(beam[:3])]
        if request.strategy_index >= len(strategies):
            raise RecipeError("That alternative is no longer available. Compare the current strategies first.")
        selected = strategies[request.strategy_index]
        stage_specs, tasks = [], {}
        last_worker_stage = None
        manifests = {}
        manifests[COMPOSE] = compositor.model_dump(mode="json")
        supplied = {"image" if layer.kind == "image" else "video" for scene in scenes for layer in scene.layers
                    if not layer.asset.uri.startswith(GENERATED)}
        required = set(supplied)
        for (scene, _), incoming, choice in zip(scene_choices, request.scenes, selected["scenes"], strict=True):
            if not incoming.graphic:
                continue
            artist = manifests_by_id[choice["engine"]]
            binding = SCENE_BINDINGS[artist.engine_id]
            stage_id = f"art-{scene.scene_id}"
            wait_for = [last_worker_stage] if binding.runtime != "any" and last_worker_stage else []
            stage_specs.append({"stage_id": stage_id, "engine_id": artist.engine_id, "mode": "parallel",
                                "inputs": ["storyboard"], "outputs": [binding.output], "wait_for": wait_for})
            if binding.runtime != "any":
                last_worker_stage = stage_id
            generated = next(layer for layer in scene.layers if layer.asset.uri == GENERATED + scene.scene_id)
            generated.kind = "video" if binding.output == "mp4" else "image"
            generated.asset.mime_type = MIME[binding.output]
            generated.asset.source_engine_id = artist.engine_id
            if not incoming.camera and choice["method"] in {"card", "diagram", "chart", "collage", "motion_title", "art_motion", "drawn_story", "scenic_route"}:
                # Keep labels inside the frame. Charts and collages already animate their contents.
                scene.camera = CameraInstruction(keyframes=[CameraKeyframe(time_seconds=0, x=.5, y=.5, zoom=1)])
            required.add(generated.kind)
            tasks[stage_id] = {
                "scene_id": scene.scene_id, "method": choice["method"], "graphic": incoming.graphic.model_dump(),
                "resolution": scene.resolution, "purpose": incoming.purpose, "fps": scene.fps,
                "duration": scene.duration_seconds, "engine_id": artist.engine_id,
                "upstream_commit": binding.commit,
                "capability_hints": incoming.capability_hints, "locked_engine": incoming.locked_engine,
                "quality": "Decodable scene artifact at the approved resolution.",
                "expected_output": binding.output, "fallback": "Operator review and a newly approved alternative.",
                "inputs": [{"kind": "structured graphic", "source": "approved scene specification"}],
                "transition": scene.transition.model_dump() if scene.transition else None,
                "source_image": incoming.graphic.source_image,
                "character_profile": (channel.character_profiles[incoming.character_id].model_dump()
                                      if incoming.character_id else None),
            }
            manifests[artist.engine_id] = artist.model_dump(mode="json")
        stage_specs.append({"stage_id": "compose", "engine_id": COMPOSE, "outputs": ["mp4"],
                            "inputs": sorted(required), "external_inputs": sorted(supplied),
                            "wait_for": list(tasks)})
        recipe = Recipe(recipe_id="directed-scene-edit", name="Directed scene production", video_type="custom",
                        tts={"mode": "disabled"}, captions_available=True,
                        stages=stage_specs, resource_requirements={"render_target": target
                            if target == "ec2_cpu" else "local_cpu", "ram_gb_min": 2})
        validation = self.recipes.validator.validate(recipe)
        if not validation.valid:
            raise RecipeError("The proposed recipe failed compatibility validation: " + " | ".join(validation.errors))
        guidance = creative_guidance(self.registry.settings)
        return {
            "creative_brief": {
                "audience": channel.target_audience, "visual_direction": channel.visual_identity,
                "narrative_style": channel.script_style or channel.tone, "concept": request.brief,
                "beats": [scene.title for scene in scenes], "aspect_ratio": scenes[0].aspect_ratio,
                "scene_requirements": [{"scene_id": scene.scene_id, "purpose": incoming.purpose,
                                        "capability_hints": incoming.capability_hints, "locked_engine": incoming.locked_engine}
                                       for scene, incoming in zip(scenes, request.scenes, strict=True)],
                "duration_seconds": timeline_length(scenes), "consistency": "Reuse channel visual identity and approved scene palettes.",
                "audio": {
                    "voice": "uploaded narration" if request.narration else "optional synthesis" if request.voice_lines else "none",
                    "music": [{"role": t.role, "offset_seconds": t.offset_seconds, "volume": t.volume}
                              for t in request.soundtracks if t.role in {"music", "instrumental", "vocals"}],
                    "effects": [t.offset_seconds for t in request.soundtracks if t.role == "sfx"],
                },
            },
            "strategy": selected, "alternatives": strategies, "candidates": candidates, "graph_source": graph_source,
            "creative_references": {engine: guidance[engine] for engine in manifests if engine in guidance},
            "recipe": recipe.model_dump(mode="json"), "tasks": tasks,
            "engine_manifests": manifests,
            "scoring": (
                "Predicted score, not an observed quality rating. Base 50, capability fit up to 28, narrative purpose up to 14, "
                "channel preference up to 5, historical human feedback up to 5, and Director recommendation up to 9. Available bindings, licence, target, "
                "direct transfer and channel policy are hard gates."
            ),
        }

    def _require(self, manifest, channel, target="bounded_cpu"):
        if reason := self._exclusion(manifest, channel, target):
            raise RecipeError(f"{manifest.name}: {reason}")

    def _exclusion(self, manifest, channel, target="bounded_cpu"):
        if manifest.engine_id.startswith("mock_"):
            return "mock fixture"
        if manifest.licensing.commercial_use.value not in {"allowed", "restricted"}:
            return "commercial usage rights are unconfirmed or prohibited"
        if reason := self.registry.exclude_reason(manifest, channel):
            return reason
        if manifest.engine_id not in self.bindings:
            return "no production binding in this deployment"
        if not manifest.evidence.integration_tested:
            return "missing integration evidence"
        if binding := SCENE_BINDINGS.get(manifest.engine_id):
            if binding.runtime not in {"any", target}:
                return "requires a temporary EC2 CPU worker"
            if binding.commit and binding.commit != manifest.repository.commit:
                return "upstream revision does not match the deployed binding"
        return None

    @staticmethod
    def _score(method, incoming, channel, feedback, engine):
        labels = incoming.graphic.labels if incoming.graphic else []
        fit = {"diagram": 26 if len(labels) >= 2 else 4, "wireframe": 20, "card": 18, "uploaded": 28,
               "chart": 28, "character": 28, "vinyl": 28, "collage": 27,
               "orbit": 28, "motion_title": 27, "geometry": 28, "art_motion": 28, "drawn_story": 28,
               "cartoon": 28, "scenic_route": 28, "painted": 27, "styx3d": 28}[method]
        if method == "wireframe" and any(x in incoming.beat.casefold() for x in ("cube", "3d", "volume", "geometry", "rotation")):
            fit = 28
        purpose = {
            "diagram": {"explanation", "object_focus"}, "wireframe": {"object_focus", "explanation"},
            "card": {"establishing", "emotional", "tension"}, "uploaded": {incoming.purpose},
            "chart": {"explanation", "object_focus"},
            "character": {"character_reaction", "tension", "emotional", "establishing"},
            "vinyl": {"establishing", "object_focus", "emotional"},
            "collage": {"explanation", "object_focus", "emotional"},
            "orbit": {"establishing", "explanation", "object_focus"},
            "motion_title": {"establishing", "emotional", "tension"},
            "geometry": {"explanation", "object_focus"},
            "art_motion": {"explanation", "object_focus"}, "drawn_story": {"emotional", "establishing"},
            "cartoon": {"character_reaction", "tension", "establishing"}, "scenic_route": {"establishing", "explanation"},
            "painted": {"emotional", "establishing"}, "styx3d": {"character_reaction", "tension", "establishing"},
        }
        storytelling = 14 if incoming.purpose in purpose[method] else 6
        preference = 5 if engine in channel.preferred_engines else 0
        recommendation = (9 - 3 * incoming.suggested_engines.index(engine)) if engine in incoming.suggested_engines else 0
        ratings = [row["rating"] for row in feedback if method in row.get("methods", [])]
        learning = round((sum(ratings) / len(ratings) - 3) * 2.5, 2) if ratings else 0
        return {
            "method": method, "engine": engine, "score": 50 + fit + storytelling + preference + learning + recommendation,
            "factors": {"capability_fit": fit, "story_purpose": storytelling, "channel_preference": preference,
                        "feedback_adjustment": learning, "feedback_samples": len(ratings),
                        "director_recommendation": recommendation},
            "evidence": "Measured production approval applies to the engine binding. The creative choice is predicted.",
        }


def execute_approved_recipe(plan, scenes, output, work, narration, tracks, progress=lambda *_: None, checkpoint=None):
    """Use the same runner and artifacts for the cloud worker and bounded development mode."""
    hybrid = plan.get("hybrid")
    if not hybrid:
        audio = mix_audio(narration, tracks, timeline_length(scenes), work / "mix.wav")
        return render_scenes(scenes, [scene.layers[0].asset.uri for scene in scenes], output,
                             audio_path=audio, work_dir=work / "segments", captions=plan.get("captions") or []), []

    class Snapshot:
        def get(self, engine_id):
            return EngineManifest.model_validate(hybrid["engine_manifests"][engine_id])

    timings, result = [], {}

    def artwork(stage, destination, _artifacts, context, cancel):
        start = monotonic()
        task = context["tasks"][stage.stage_id]
        output_format = task.get("expected_output", "png")
        name = f"scene.{output_format}"
        remote = plan.get("remote_scenes", {}).get(stage.stage_id)
        restored = plan.get("restored_scenes", {}).get(stage.stage_id)
        if remote:
            import shutil

            if remote["receipt"]["sha256"] != digest(remote["path"]):
                raise RecipeError("Remote scene checksum mismatch.")
            shutil.copyfile(remote["path"], destination / name)
        elif restored:
            import shutil

            if digest(restored["path"]) != restored["sha256"]:
                raise RecipeError("Cached scene checksum mismatch.")
            shutil.copyfile(restored["path"], destination / name)
        else:
            render_scene_art(stage.engine_id, task, destination / name, cancel)
        if checkpoint:
            checkpoint(stage.stage_id, destination / name, output_format)
        timings.append({"stage": stage.stage_id, "scene_id": task["scene_id"], "engine": stage.engine_id,
                        "format": output_format, "upstream_commit": task.get("upstream_commit"),
                        "remote": remote.get("receipt") if remote else None, "reused_checkpoint": bool(restored),
                        "seconds": monotonic() - start})
        return [{"path": name, "format": output_format}]

    def compose(stage, destination, artifacts, context, _cancel):
        start = monotonic()
        by_scene = {context["tasks"][asset.path.parent.parent.name]["scene_id"]: asset for asset in artifacts
                    if asset.path.parent.parent.name in context["tasks"]}
        for scene in scenes:
            for layer in scene.layers:
                if layer.asset and layer.asset.uri == GENERATED + scene.scene_id:
                    asset = by_scene[scene.scene_id]
                    layer.asset.uri, layer.asset.checksum_sha256 = str(asset.path), asset.sha256
        audio = mix_audio(narration, tracks, timeline_length(scenes), destination / "mix.wav")
        result.update(render_scenes(
            scenes, [scene.layers[0].asset.uri for scene in scenes], output,
            audio_path=audio, work_dir=destination / "segments", captions=plan.get("captions") or [],
        ))
        local_output = destination / "result.mp4"
        local_output.hardlink_to(output)
        timings.append({"stage": stage.stage_id, "engine": COMPOSE, "seconds": monotonic() - start})
        return [{"path": "result.mp4", "format": "mp4"}]

    runtime = EngineRuntime(work, Snapshot(), work / "hybrid", workers=2,
                            bindings={**dict.fromkeys(SCENE_BINDINGS, artwork), COMPOSE: compose})
    import json
    storyboard = work / "approved-artwork.json"
    storyboard.write_text(json.dumps(hybrid["tasks"]), encoding="utf-8")
    inputs = [EngineArtifact(storyboard, "storyboard", digest(storyboard))]
    sources = {"image/png": "png", "image/jpeg": "jpeg", "video/mp4": "mp4"}
    known = set()
    for scene in scenes:
        for layer in scene.layers:
            if layer.asset and not layer.asset.uri.startswith(GENERATED) and layer.asset.uri not in known:
                path = Path(layer.asset.uri)
                inputs.append(EngineArtifact(path, sources[layer.asset.mime_type], digest(path)))
                known.add(layer.asset.uri)
    completed = runtime.run(Recipe.model_validate(hybrid["recipe"]), inputs, {"tasks": hybrid["tasks"]},
                            approved=True, cancel=Event(), event=progress)
    generated = [{"name": f"{stage_id}.{assets[0].format}", "path": assets[0].path, "sha256": assets[0].sha256,
                  "mime": MIME[assets[0].format], "stage": stage_id, "scene_id": hybrid["tasks"][stage_id]["scene_id"],
                  "engine": hybrid["tasks"][stage_id].get("engine_id", ART),
                  "upstream_commit": hybrid["tasks"][stage_id].get("upstream_commit")}
                 for stage_id, assets in completed.items() if stage_id in hybrid["tasks"]]
    result.update(executed_engines=sorted({stage["engine"] for stage in timings}),
                  stage_timings=sorted(timings, key=lambda stage: stage["stage"]),
                  generated_assets=[{key: value for key, value in item.items() if key != "path"} for item in generated])
    return result, generated
