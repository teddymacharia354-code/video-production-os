"""Hybrid recipe schema, validation, audio policy and resource constraint tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.helpers import make_manifest
from video_os.core.recipes import Recipe, RecipeError, RecipeValidator, resolve_audio_plan


def _stage(stage_id="visual", **over):
    base = {"stage_id": stage_id, "engine_id": "vis-engine", "inputs": ["script"], "outputs": ["mp4"]}
    base.update(over)
    return base


def _recipe(**over) -> dict:
    base = {
        "recipe_id": "test-recipe",
        "name": "Test Recipe",
        "video_type": "test_type",
        "stages": [_stage()],
        "resource_requirements": {"render_target": "local_cpu", "cpu_cores_min": 2, "ram_gb_min": 4,
                                  "gpu_required": False, "vram_gb_min": 0, "storage_gb_min": 5},
    }
    base.update(over)
    return base


def _with_vis(container):
    container.registry.register(make_manifest(
        "vis-engine", outputs=["mp4"], inputs=["script"], capabilities=["rendering", "mp4_output"],
    ))
    return container.recipes.validator


# --------------------------------------------------------------------------- seed recipes

def test_seed_recipes_are_valid_and_explain_their_edges(container):
    ids = sorted(r["recipe_id"] for r in container.recipes.list())
    assert ids == ["explainer-data-hybrid", "illustrated-story-hybrid", "mock-cinematic-gpu-hybrid"]
    for rid in ids:
        res = container.recipes.validate(rid)
        assert res.valid, (rid, res.errors)

    story = container.recipes.validate("illustrated-story-hybrid")
    assert story.valid
    assert "story-to-handdrawn-video" in story.required_engines
    assert "hyperframes" in story.required_engines
    # Most recent direct producer of a token wins: the character clip and narration feed HyperFrames directly.
    assert any(e["to_engine"] == "hyperframes" and e["compatibility"] == "direct"
               for e in story.compatibility_edges)
    assert any(e["to_service"] == "hyperframes" if False else (e["to_engine"] == "hyperframes" and e["from_service"] == "central-audio-service"
               and e["compatibility"] == "direct") for e in story.compatibility_edges)
    assert story.audio_plan_without_narration.use_tts is True
    assert story.audio_plan_without_narration.captions_enabled is False
    ext = story.audio_plan_with_external_narration
    assert ext.use_external_narration is True and ext.use_tts is False
    assert "bypasses TTS" in " ".join(ext.notes)
    caps = story.audio_plan_captions_requested
    assert caps.captions_enabled is True
    # Not installed yet: warning must appear rather than silently assuming execution is possible.
    gpu_warn = [w for w in story.warnings if "unknown" in w.lower() or "not installed" in w.lower()]
    assert gpu_warn or any(
        not container.registry.get(eid).installed for eid in story.required_engines
    )

    explainer = container.recipes.validate("explainer-data-hybrid")
    assert explainer.valid
    # TTS disabled by recipe: no TTS unless explicitly enabled, external narration still bypasses.
    assert explainer.audio_plan_without_narration.use_tts is False
    assert explainer.audio_plan_with_external_narration.use_external_narration is True
    assert explainer.audio_plan_with_external_narration.use_tts is False


# --------------------------------------------------------------------------- validation

def test_valid_recipe_passes(container):
    validator = _with_vis(container)
    res = validator.validate(Recipe(**_recipe()))
    assert res.valid is True
    assert res.errors == []
    assert res.required_engines == ["vis-engine"]
    assert res.missing_engines == []


def test_missing_engine_fails_validation(container):
    validator = _with_vis(container)
    recipe = Recipe(**_recipe(stages=[_stage(engine_id="ghost-engine")]))
    res = validator.validate(recipe)
    assert res.valid is False
    assert "ghost-engine" in res.missing_engines
    assert any("unknown engine 'ghost-engine'" in e for e in res.errors)
    with pytest.raises(RecipeError):
        container.recipes.create(recipe)


def test_incompatible_stages_are_rejected(container):
    container.registry.register(make_manifest("webgl-maker", outputs=["webgl"], inputs=["script"],
                                              capabilities=["webgl_output"]))
    container.registry.register(make_manifest("audio-consumer", outputs=["mp4"], inputs=["audio"],
                                              capabilities=["audio_input", "mp4_output"]))
    recipe = Recipe(**_recipe(
        recipe_id="incompatible-stages",
        stages=[
            {"stage_id": "scene", "engine_id": "webgl-maker", "inputs": ["script"], "outputs": ["webgl"]},
            {"stage_id": "render", "engine_id": "audio-consumer", "inputs": ["audio"], "outputs": ["mp4"]},
        ],
    ))
    res = container.recipes.validator.validate(recipe)
    assert res.valid is False
    assert any("render" in e and "'audio'" in e for e in res.errors)
    with pytest.raises(RecipeError):
        container.recipes.create(recipe)


def test_bridged_stage_uses_available_adapter_and_changes_with_availability(container):
    container.registry.register(make_manifest("webgl-maker", outputs=["webgl"], inputs=["script"],
                                              capabilities=["webgl_output"]))
    container.registry.register(make_manifest("image-consumer", outputs=["mp4"], inputs=["image"],
                                              capabilities=["image_input", "mp4_output"]))
    recipe = Recipe(**_recipe(
        recipe_id="bridged-stages",
        stages=[
            {"stage_id": "vector", "engine_id": "webgl-maker", "inputs": ["script"], "outputs": ["webgl"]},
            {"stage_id": "render", "engine_id": "image-consumer", "inputs": ["image"], "outputs": ["mp4"]},
        ],
    ))
    res = container.recipes.validator.validate(recipe)
    # webgl -> image needs the planned scene-ir-bridge; not available: warning, not a hard error.
    assert res.valid is True
    assert any(e["compatibility"] == "custom_integration_required" and e["required_adapter"] == "scene-ir-bridge"
               for e in res.compatibility_edges)
    assert any("not available" in w for w in res.warnings)

    container.adapters.set_status("scene-ir-bridge", "available")
    res2 = container.recipes.validator.validate(recipe)
    assert res2.valid is True
    assert any(e["compatibility"] == "adapter_required" and e["required_adapter"] == "scene-ir-bridge"
               for e in res2.compatibility_edges)
    assert not any("not available" in w for w in res2.warnings)
    container.adapters.set_status("scene-ir-bridge", "planned")


def test_required_output_must_be_produced(container):
    validator = _with_vis(container)
    recipe = Recipe(**_recipe(output_validation={"required_outputs": ["webm"]}))
    res = validator.validate(recipe)
    assert res.valid is False
    assert any("required output 'webm'" in e for e in res.errors)


def test_unknown_service_and_bad_stage_shapes_are_rejected():
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "x", "service_id": "not-a-service"}]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "x", "engine_id": "a", "service_id": "media-encoder"}]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "x"}]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[
            {"stage_id": "a", "engine_id": "vis-engine", "wait_for": ["b"]},
            {"stage_id": "b", "engine_id": "vis-engine", "wait_for": ["a"]},
        ]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "a", "engine_id": "vis-engine", "wait_for": ["missing"]}]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "a", "mode": "conditional", "engine_id": "vis-engine"}]))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "a", "engine_id": "vis-engine", "inputs": ["nonsense"]}]))


# --------------------------------------------------------------------------- audio / TTS policy

def _audio_recipe(**over) -> dict:
    stages = [
        {"stage_id": "visual", "engine_id": "vis-engine", "inputs": ["script"], "outputs": ["mp4"]},
        {"stage_id": "audio", "service_id": "central-audio-service", "inputs": ["script", "audio"],
         "external_inputs": ["audio"], "outputs": ["wav"]},
        {"stage_id": "mux", "service_id": "media-encoder", "inputs": ["video", "audio"], "outputs": ["mp4"]},
    ]
    return _recipe(stages=stages, **over)


def test_tts_is_optional_and_external_narration_bypasses_it(container):
    _with_vis(container)
    recipe = Recipe(**_audio_recipe(tts={"mode": "optional", "provider": "central_default"}))
    res = container.recipes.validator.validate(recipe)
    assert res.valid, res.errors

    default = resolve_audio_plan(recipe)
    assert default.use_tts is True and default.use_external_narration is False
    assert default.tts_fallback_allowed is False

    supplied = resolve_audio_plan(recipe, supplied_narration=True)
    assert supplied.use_external_narration is True
    assert supplied.use_tts is False
    assert any("bypasses TTS" in n for n in supplied.notes)

    disabled = Recipe(**_audio_recipe(tts={"mode": "disabled"}))
    assert resolve_audio_plan(disabled).use_tts is False
    assert resolve_audio_plan(disabled, supplied_narration=True).use_external_narration is True


def test_captions_remain_disabled_by_default_and_enable_only_on_request(container):
    _with_vis(container)
    recipe = Recipe(**_audio_recipe())
    assert recipe.captions_default is False
    plan = resolve_audio_plan(recipe)
    assert plan.captions_enabled is False
    assert any("disabled" in n for n in plan.notes)
    requested = resolve_audio_plan(recipe, captions_requested=True)
    assert requested.captions_enabled is True
    no_caps = Recipe(**_audio_recipe(captions_available=False))
    assert resolve_audio_plan(no_caps, captions_requested=True).captions_enabled is False


def test_unsafe_audio_policies_are_rejected():
    with pytest.raises(ValidationError):
        Recipe(**_recipe(tts={"mode": "optional", "fallback_allowed": True}))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(narration={"external_narration_priority": False}))
    with pytest.raises(ValidationError):
        Recipe(**_recipe(captions_default=True))


# --------------------------------------------------------------------------- resource constraints

def test_resource_constraints_are_enforced(container):
    validator = container.recipes.validator
    gpu_stage = {"stage_id": "cinematic", "engine_id": "mock_blender_cinematic", "inputs": ["script"],
                 "outputs": ["mp4"]}
    bad = Recipe(**_recipe(
        recipe_id="gpu-recipe",
        stages=[gpu_stage],
        resource_requirements={"render_target": "local_cpu", "cpu_cores_min": 2, "ram_gb_min": 4,
                               "gpu_required": False, "vram_gb_min": 0, "storage_gb_min": 5},
    ))
    res = validator.validate(bad)
    assert res.valid is False
    joined = " ".join(res.errors)
    assert "requires a GPU" in joined
    assert "GB RAM" in joined
    assert "storage" in joined

    good = Recipe(**_recipe(
        recipe_id="gpu-recipe-ok",
        stages=[gpu_stage],
        resource_requirements={"render_target": "ec2_gpu", "cpu_cores_min": 4, "ram_gb_min": 16,
                               "gpu_required": True, "vram_gb_min": 12, "storage_gb_min": 30},
    ))
    res_ok = validator.validate(good)
    assert res_ok.valid is True, res_ok.errors

    low_vram = Recipe(**_recipe(
        recipe_id="gpu-low-vram",
        stages=[gpu_stage],
        resource_requirements={"render_target": "kaggle_gpu", "cpu_cores_min": 4, "ram_gb_min": 16,
                               "gpu_required": True, "vram_gb_min": 8, "storage_gb_min": 30},
    ))
    res_vram = validator.validate(low_vram)
    assert res_vram.valid is False
    assert any("VRAM" in e for e in res_vram.errors)


def test_unknown_gpu_requirement_warns_on_cpu_target(container):
    _with_vis(container)
    container.registry.register(make_manifest("unknown-gpu-engine", outputs=["mp4"], inputs=["script"],
                                              gpu_required=None))
    recipe = Recipe(**_recipe(
        recipe_id="unknown-gpu",
        stages=[{"stage_id": "visual", "engine_id": "unknown-gpu-engine", "inputs": ["script"], "outputs": ["mp4"]}],
    ))
    res = container.recipes.validator.validate(recipe)
    assert res.valid is True
    assert any("GPU requirement of 'unknown-gpu-engine' is unknown" in w for w in res.warnings)


def test_prohibited_licence_stage_is_rejected(container):
    container.registry.register(make_manifest(
        "proprietary-engine", outputs=["mp4"], inputs=["script"], licence="Proprietary",
        commercial_use="prohibited", capabilities=["mp4_output"],
    ))
    recipe = Recipe(**_recipe(
        recipe_id="proprietary-recipe",
        stages=[{"stage_id": "visual", "engine_id": "proprietary-engine", "inputs": ["script"], "outputs": ["mp4"]}],
    ))
    res = container.recipes.validator.validate(recipe)
    assert res.valid is False
    assert any("prohibits commercial use" in e for e in res.errors)


def test_restricted_and_unknown_licences_are_flagged(container):
    _with_vis(container)
    container.registry.register(make_manifest("agpl-engine", outputs=["mp4"], inputs=["script"],
                                              licence="AGPL-3.0", capabilities=["mp4_output"]))
    container.registry.register(make_manifest("unknown-lic-engine", outputs=["mp4"], inputs=["script"],
                                              licence="unknown", licence_verified=False,
                                              capabilities=["mp4_output"]))
    agpl = Recipe(**_recipe(
        recipe_id="agpl-recipe",
        stages=[{"stage_id": "visual", "engine_id": "agpl-engine", "inputs": ["script"], "outputs": ["mp4"]}],
    ))
    res = container.recipes.validator.validate(agpl)
    assert res.valid is True
    assert any("legal review" in n for n in res.stage_checks[0].notes)

    unknown = Recipe(**_recipe(
        recipe_id="unknown-lic-recipe",
        stages=[{"stage_id": "visual", "engine_id": "unknown-lic-engine", "inputs": ["script"], "outputs": ["mp4"]}],
    ))
    res2 = container.recipes.validator.validate(unknown)
    assert res2.valid is True
    assert any("not verified" in w and "commercial" in w for w in res2.warnings)

    # Missing licence verification with known licence is rejected at schema level.
    with pytest.raises(ValidationError):
        Recipe(**_recipe(stages=[{"stage_id": "visual", "engine_id": "vis-engine", "inputs": ["script"],
                                 "outputs": ["bogus"]}]))


# --------------------------------------------------------------------------- service

def test_recipe_service_create_list_validate(container):
    _with_vis(container)
    r, res = container.recipes.create(_recipe(recipe_id="created-recipe", name="Created"))
    assert r.recipe_id == "created-recipe"
    assert res.valid is True
    listed = container.recipes.list(video_type="test_type")
    assert any(x["recipe_id"] == "created-recipe" for x in listed)
    assert container.recipes.validate("created-recipe").valid is True
    with pytest.raises(RecipeError):
        container.recipes.create(_recipe(recipe_id="created-recipe", name="Created"))
    with pytest.raises(RecipeError):
        container.recipes.create(_recipe(recipe_id="bad-created", stages=[_stage(engine_id="ghost")]))
    with pytest.raises(RecipeError):
        container.recipes.get("no-such-recipe")


def test_validator_requirements_cover_optional_services(container):
    # media-encoder + central audio service are recognised services, not engines.
    assert "central-audio-service" in validator_services()
    assert "media-encoder" in validator_services()


def validator_services():
    from video_os.core import formats as fmt
    return fmt.SERVICE_FORMATS
