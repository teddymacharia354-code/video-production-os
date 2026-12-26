"""Hybrid production recipes: schema, validation and persistence.

A recipe describes ordered or parallel stages. Engine stages name catalogue
engines; service stages name platform services (central-audio-service, media-encoder).
Validation checks engine existence, stage compatibility (directional), resource
constraints, narration/TTS/caption rules and stateful evidence/licence gaps.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator
from sqlalchemy import select

from video_os.config import Settings
from video_os.core import formats as fmt
from video_os.core.compatibility import CompatibilityContext, CompatibilityService
from video_os.core.manifest import CompatibilityLevel, EngineManifest
from video_os.core.registry import EngineRegistry
from video_os.db import RecipeRow

RECIPE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,79}$")
STAGE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,63}$")

_LEVEL_RANK = {
    CompatibilityLevel.DIRECT: 0,
    CompatibilityLevel.CONVERSION_REQUIRED: 1,
    CompatibilityLevel.ADAPTER_REQUIRED: 2,
    CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED: 3,
    CompatibilityLevel.UNKNOWN: 4,
    CompatibilityLevel.INCOMPATIBLE: 5,
}


class StageMode(str, Enum):
    SEQUENTIAL = "sequential"
    PARALLEL = "parallel"
    CONDITIONAL = "conditional"


class RecipeStage(BaseModel):
    stage_id: str
    description: str = ""
    mode: StageMode = StageMode.SEQUENTIAL
    condition: Optional[str] = None
    engine_id: Optional[str] = None
    service_id: Optional[str] = None
    inputs: list[str] = Field(default_factory=list)
    external_inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    wait_for: list[str] = Field(default_factory=list)
    optional: bool = False

    @field_validator("stage_id")
    @classmethod
    def _check_stage_id(cls, v: str) -> str:
        if not STAGE_ID_RE.match(v):
            raise ValueError("stage_id must be lowercase letters, digits, '_' or '-'")
        return v

    @field_validator("inputs")
    @classmethod
    def _check_inputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_input_tokens(v)
        if bad:
            raise ValueError(f"unknown input token(s): {bad}")
        return v

    @field_validator("external_inputs")
    @classmethod
    def _check_external_inputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_input_tokens(v)
        if bad:
            raise ValueError(f"unknown external input token(s): {bad}")
        return v

    @field_validator("outputs")
    @classmethod
    def _check_outputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_output_tokens(v)
        if bad:
            raise ValueError(f"unknown output token(s): {bad}")
        return v

    @model_validator(mode="after")
    def _check_target(self) -> "RecipeStage":
        if bool(self.engine_id) == bool(self.service_id):
            raise ValueError(f"stage '{self.stage_id}' must set exactly one of engine_id or service_id")
        if self.service_id and self.service_id not in fmt.SERVICE_FORMATS:
            raise ValueError(
                f"stage '{self.stage_id}' references unknown service '{self.service_id}'; "
                f"known: {sorted(fmt.SERVICE_FORMATS)}"
            )
        if self.mode == StageMode.CONDITIONAL and not self.condition:
            raise ValueError(f"conditional stage '{self.stage_id}' requires a condition")
        if self.stage_id in self.wait_for:
            raise ValueError(f"stage '{self.stage_id}' cannot wait for itself")
        return self

    @property
    def target_name(self) -> str:
        return self.engine_id or self.service_id or ""


class TTSConfig(BaseModel):
    mode: Literal["optional", "disabled", "required"] = "optional"
    provider: Optional[str] = None
    fallback_allowed: bool = False

    @field_validator("fallback_allowed")
    @classmethod
    def _no_silent_fallback(cls, v: bool) -> bool:
        if v:
            raise ValueError("silent fallback to another TTS provider is not allowed; fallback_allowed must be false")
        return v


class NarrationPolicy(BaseModel):
    external_narration_priority: bool = True

    @field_validator("external_narration_priority")
    @classmethod
    def _external_first(cls, v: bool) -> bool:
        if not v:
            raise ValueError("user-supplied narration must always take priority over TTS")
        return v


class ResourceRequirements(BaseModel):
    render_target: Literal["local_cpu", "ec2_cpu", "ec2_gpu", "kaggle_gpu"] = "local_cpu"
    cpu_cores_min: int = Field(default=2, ge=1)
    ram_gb_min: float = Field(default=4.0, ge=0)
    gpu_required: bool = False
    vram_gb_min: float = Field(default=0.0, ge=0)
    storage_gb_min: float = Field(default=5.0, ge=0)


GPU_TARGETS = {"ec2_gpu", "kaggle_gpu"}


class FailurePolicy(BaseModel):
    on_failure: Literal["abort", "retry_stage", "skip_optional"] = "abort"
    max_retries: int = Field(default=1, ge=0, le=5)


class OutputValidation(BaseModel):
    required_outputs: list[str] = Field(default_factory=lambda: ["mp4"])
    required_qa_checks: list[str] = Field(default_factory=lambda: ["file_exists", "video_probe", "duration_match"])
    require_non_empty: bool = True

    @field_validator("required_outputs")
    @classmethod
    def _check_outputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_output_tokens(v)
        if bad:
            raise ValueError(f"unknown required output token(s): {bad}")
        return v


class Recipe(BaseModel):
    model_config = {"extra": "forbid"}

    schema_version: Literal["1.0"] = "1.0"
    recipe_id: str
    name: str = Field(min_length=1)
    video_type: str = Field(min_length=1)
    description: str = ""
    stages: list[RecipeStage] = Field(min_length=1)
    tts: TTSConfig = Field(default_factory=TTSConfig)
    narration: NarrationPolicy = Field(default_factory=NarrationPolicy)
    captions_available: bool = True
    captions_default: bool = False
    approval_required: bool = True
    estimated_cost: Optional[float] = Field(default=None, ge=0)
    estimated_duration_seconds: Optional[float] = Field(default=None, gt=0)
    resource_requirements: ResourceRequirements = Field(default_factory=ResourceRequirements)
    failure_policy: FailurePolicy = Field(default_factory=FailurePolicy)
    output_validation: OutputValidation = Field(default_factory=OutputValidation)
    notes: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)

    @field_validator("recipe_id")
    @classmethod
    def _check_recipe_id(cls, v: str) -> str:
        if not RECIPE_ID_RE.match(v):
            raise ValueError("recipe_id must be lowercase letters, digits, '_' or '-'")
        return v

    @field_validator("captions_default")
    @classmethod
    def _captions_default_off(cls, v: bool) -> bool:
        if v:
            raise ValueError("captions must stay disabled by default; enable them explicitly per job/channel")
        return v

    @model_validator(mode="after")
    def _check_stages(self) -> "Recipe":
        ids = [s.stage_id for s in self.stages]
        if len(set(ids)) != len(ids):
            raise ValueError("stage_id values must be unique")
        known = set(ids)
        for s in self.stages:
            for dep in s.wait_for:
                if dep not in known:
                    raise ValueError(f"stage '{s.stage_id}' waits for unknown stage '{dep}'")
            declared = set(s.outputs or []) if s.outputs else set()
            if declared and s.service_id is None and set(s.outputs) - set(fmt.OUTPUT_FORMATS):
                raise ValueError(f"stage '{s.stage_id}' has invalid outputs")
        # Cycle detection on wait_for graph.
        graph = {s.stage_id: list(s.wait_for) for s in self.stages}
        visiting: set[str] = set()
        visited: set[str] = set()

        def visit(node: str) -> None:
            if node in visited:
                return
            if node in visiting:
                raise ValueError(f"wait_for cycle detected at stage '{node}'")
            visiting.add(node)
            for dep in graph[node]:
                visit(dep)
            visiting.discard(node)
            visited.add(node)

        for sid in graph:
            visit(sid)
        return self


class AudioPlan(BaseModel):
    use_tts: bool
    use_external_narration: bool
    tts_provider: Optional[str] = None
    tts_fallback_allowed: bool = False
    captions_enabled: bool = False
    notes: list[str] = Field(default_factory=list)


def resolve_audio_plan(recipe: Recipe, supplied_narration: bool = False,
                       captions_requested: bool = False) -> AudioPlan:
    """Deterministic audio decision: external narration first, TTS optional, captions opt-in."""
    notes: list[str] = []
    audio_stage = next((s for s in recipe.stages if s.service_id == "central-audio-service"), None)
    if supplied_narration:
        use_external, use_tts = True, False
        notes.append("user-supplied narration bypasses TTS")
    else:
        use_external = False
        use_tts = audio_stage is not None and recipe.tts.mode != "disabled"
        if audio_stage is None:
            notes.append("recipe has no audio stage; video is silent unless narration is supplied externally")
        elif recipe.tts.mode == "disabled":
            notes.append("TTS is disabled by the recipe; supply narration externally or the video will be silent")
        elif use_tts:
            notes.append("narration requested and no external narration supplied; central TTS will be used")
    captions_enabled = bool(captions_requested) and recipe.captions_available
    if captions_requested and not recipe.captions_available:
        notes.append("captions were requested but this recipe does not allow captions")
    if not captions_enabled:
        notes.append("captions are disabled (not requested)")
    return AudioPlan(
        use_tts=use_tts,
        use_external_narration=use_external,
        tts_provider=recipe.tts.provider,
        tts_fallback_allowed=False,
        captions_enabled=captions_enabled,
        notes=notes,
    )


class StageCheck(BaseModel):
    stage_id: str
    target: str
    effective_inputs: list[str] = Field(default_factory=list)
    effective_outputs: list[str] = Field(default_factory=list)
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class RecipeValidationResult(BaseModel):
    recipe_id: str
    valid: bool
    errors: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    stage_checks: list[StageCheck] = Field(default_factory=list)
    compatibility_edges: list[dict[str, Any]] = Field(default_factory=list)
    required_engines: list[str] = Field(default_factory=list)
    missing_engines: list[str] = Field(default_factory=list)
    audio_plan_without_narration: AudioPlan
    audio_plan_with_external_narration: AudioPlan
    audio_plan_captions_requested: AudioPlan


class RecipeValidator:
    def __init__(self, registry: EngineRegistry, compatibility: CompatibilityService):
        self.registry = registry
        self.compatibility = compatibility

    # ------------------------------------------------------------------ helpers
    def _engine(self, engine_id: str) -> Optional[EngineManifest]:
        try:
            return self.registry.get(engine_id)
        except Exception:
            return None

    @staticmethod
    def effective_inputs(stage: RecipeStage, engine: Optional[EngineManifest]) -> list[str]:
        if stage.inputs:
            return list(stage.inputs)
        if engine is not None:
            return list(engine.inputs)
        spec = fmt.SERVICE_FORMATS[stage.service_id or ""]
        return list(spec["inputs"])  # type: ignore[arg-type]

    @staticmethod
    def effective_outputs(stage: RecipeStage, engine: Optional[EngineManifest]) -> list[str]:
        if stage.outputs:
            return list(stage.outputs)
        if engine is not None:
            return list(engine.outputs)
        spec = fmt.SERVICE_FORMATS[stage.service_id or ""]
        return list(spec["outputs"])  # type: ignore[arg-type]

    @staticmethod
    def _order(stages: list[RecipeStage]) -> list[RecipeStage]:
        """Stable topological order honouring wait_for while keeping declared order when possible."""
        by_id = {s.stage_id: s for s in stages}
        ordered: list[RecipeStage] = []
        placed: set[str] = set()
        remaining = list(stages)
        while remaining:
            progressed = False
            for s in list(remaining):
                if all(dep in placed for dep in s.wait_for):
                    ordered.append(s)
                    placed.add(s.stage_id)
                    remaining.remove(s)
                    progressed = True
                    break
            if not progressed:  # pragma: no cover - cycle already rejected by model
                raise ValueError("cannot order stages: wait_for cycle")
        return ordered

    def _licence_notes(self, engine: EngineManifest, errors: list[str], warnings: list[str], notes: list[str]) -> None:
        cu = engine.licensing.commercial_use
        if cu.value == "prohibited":
            errors.append(
                f"engine '{engine.engine_id}' licence ({engine.licensing.repository_license}) prohibits commercial use"
            )
        elif cu.value == "restricted":
            notes.append(
                f"engine '{engine.engine_id}' licence ({engine.licensing.repository_license}) has commercial-use "
                "conditions; legal review is required"
            )
        elif cu.value == "unknown":
            warnings.append(
                f"licence/commercial-use status of '{engine.engine_id}' is not verified; do not assume commercial rights"
            )

    def _resource_checks(self, recipe: Recipe, engine: EngineManifest, stage: RecipeStage,
                         errors: list[str], warnings: list[str], notes: list[str]) -> None:
        rr = recipe.resource_requirements
        hw = engine.hardware
        gpu_target = rr.render_target in GPU_TARGETS
        if hw.gpu_required is True:
            if not rr.gpu_required or not gpu_target:
                errors.append(
                    f"resource constraint violated: stage '{stage.stage_id}' engine '{engine.engine_id}' requires a GPU "
                    f"but the recipe declares render_target={rr.render_target}, gpu_required={rr.gpu_required}"
                )
            elif hw.gpu_vram_gb_min is not None and rr.vram_gb_min < hw.gpu_vram_gb_min:
                errors.append(
                    f"resource constraint violated: stage '{stage.stage_id}' engine '{engine.engine_id}' needs at least "
                    f"{hw.gpu_vram_gb_min} GB VRAM but recipe declares {rr.vram_gb_min} GB"
                )
        elif hw.gpu_required is None and not gpu_target:
            warnings.append(
                f"GPU requirement of '{engine.engine_id}' is unknown; confirm before running stage "
                f"'{stage.stage_id}' on {rr.render_target}"
            )
        if hw.ram_gb_min is not None and rr.ram_gb_min < hw.ram_gb_min:
            errors.append(
                f"resource constraint violated: stage '{stage.stage_id}' engine '{engine.engine_id}' needs at least "
                f"{hw.ram_gb_min} GB RAM but recipe declares {rr.ram_gb_min} GB"
            )
        if hw.storage_gb_estimate is not None and rr.storage_gb_min < hw.storage_gb_estimate:
            errors.append(
                f"resource constraint violated: stage '{stage.stage_id}' engine '{engine.engine_id}' estimates "
                f"{hw.storage_gb_estimate} GB storage but recipe declares {rr.storage_gb_min} GB"
            )
        if hw.gpu_required is True and gpu_target:
            notes.append(f"stage '{stage.stage_id}' requires a GPU; recipe target is {rr.render_target}")

    # ------------------------------------------------------------------ validate
    def validate(self, recipe: Recipe) -> RecipeValidationResult:
        errors: list[str] = []
        warnings: list[str] = []
        stage_checks: list[StageCheck] = []
        edges: list[dict[str, Any]] = []
        missing_engines: list[str] = []
        required_engines: list[str] = []
        stages = recipe.stages
        ordered = self._order(stages)

        engines: dict[str, EngineManifest] = {}
        for s in ordered:
            if s.engine_id:
                if s.engine_id not in required_engines:
                    required_engines.append(s.engine_id)
                eng = self._engine(s.engine_id)
                if eng is None:
                    if s.engine_id not in missing_engines:
                        missing_engines.append(s.engine_id)
                    errors.append(f"stage '{s.stage_id}' references unknown engine '{s.engine_id}'")
                else:
                    engines[s.stage_id] = eng

        producers: list[tuple[RecipeStage, list[str]]] = []
        seen_licence: set[str] = set()

        for stage in ordered:
            eng = engines.get(stage.stage_id)
            inputs = self.effective_inputs(stage, eng)
            outputs = self.effective_outputs(stage, eng)
            check = StageCheck(stage_id=stage.stage_id, target=stage.target_name,
                               effective_inputs=inputs, effective_outputs=outputs)
            if eng is not None:
                if eng.engine_id not in seen_licence:
                    self._licence_notes(eng, check.errors, check.warnings, check.notes)
                    seen_licence.add(eng.engine_id)
                self._resource_checks(recipe, eng, stage, check.errors, check.warnings, check.notes)
                if not (eng.evidence.repository_verified or eng.evidence.documentation_reviewed):
                    check.warnings.append(
                        f"evidence for '{eng.engine_id}' is unverified; stage inputs/outputs are not confirmed"
                    )

            for token in inputs:
                if token in fmt.EXTERNAL_INPUTS or token in stage.external_inputs:
                    check.notes.append(f"input '{token}' is supplied externally (user/Director)")
                    continue
                best = None  # (rank, level, prev_stage, transfer)
                for prev_stage, prev_outputs in producers:
                    transfer = self.compatibility.bridge_formats(
                        prev_outputs, [token],
                        source_name=prev_stage.target_name, target_name=stage.target_name,
                    )
                    if transfer.level == CompatibilityLevel.INCOMPATIBLE:
                        continue
                    rank = _LEVEL_RANK[transfer.level]
                    if best is None or rank <= best[0]:
                        best = (rank, transfer.level, prev_stage, transfer)
                if best is None:
                    check.errors.append(
                        f"stage '{stage.stage_id}' requires input '{token}', but no earlier stage produces an "
                        "accepted format for it"
                    )
                    continue
                _, level, prev_stage, transfer = best
                edge = {
                    "from_stage": prev_stage.stage_id,
                    "from_engine": prev_stage.engine_id,
                    "from_service": prev_stage.service_id,
                    "to_stage": stage.stage_id,
                    "to_engine": stage.engine_id,
                    "to_service": stage.service_id,
                    "via_input": token,
                    "compatibility": level.value,
                    "required_adapter": transfer.required_adapter,
                    "reason": transfer.reason,
                }
                edges.append(edge)
                if level == CompatibilityLevel.INCOMPATIBLE:
                    check.errors.append(
                        f"incompatible stages: '{prev_stage.stage_id}' ({prev_stage.target_name}) -> "
                        f"'{stage.stage_id}' ({stage.target_name}) for input '{token}': {transfer.reason}"
                    )
                elif level == CompatibilityLevel.UNKNOWN:
                    check.warnings.append(
                        f"compatibility between '{prev_stage.stage_id}' and '{stage.stage_id}' is unverified: "
                        f"{transfer.reason}"
                    )
                elif level == CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED:
                    check.warnings.append(
                        f"adapter '{transfer.required_adapter}' between '{prev_stage.stage_id}' and "
                        f"'{stage.stage_id}' is not available; custom integration required"
                    )
                elif level in {CompatibilityLevel.CONVERSION_REQUIRED, CompatibilityLevel.ADAPTER_REQUIRED}:
                    check.notes.append(
                        f"'{prev_stage.stage_id}' -> '{stage.stage_id}' needs adapter '{transfer.required_adapter}' "
                        f"({level.value})"
                    )
                else:
                    check.notes.append(
                        f"'{prev_stage.stage_id}' -> '{stage.stage_id}' is direct for input '{token}'"
                    )

            # Engine-stage licence rules, even when the stage consumes only external input.
            if eng is not None and eng.licensing.commercial_use.value == "prohibited":
                msg = (f"stage '{stage.stage_id}' engine '{eng.engine_id}' licence "
                       f"({eng.licensing.repository_license}) prohibits commercial use")
                if msg not in check.errors:
                    check.errors.append(msg)

            stage_checks.append(check)
            errors.extend(check.errors)
            warnings.extend(check.warnings)
            producers.append((stage, outputs))

        if recipe.output_validation.required_outputs:
            all_outputs = {t for s in stages for t in self.effective_outputs(s, engines.get(s.stage_id))}
            for req in recipe.output_validation.required_outputs:
                if req not in all_outputs:
                    errors.append(f"required output '{req}' is not produced by any stage")

        unique_errors: list[str] = []
        for err in errors:
            if err not in unique_errors:
                unique_errors.append(err)
        unique_warnings: list[str] = []
        for w in warnings:
            if w not in unique_warnings:
                unique_warnings.append(w)

        plan_no_narr = resolve_audio_plan(recipe, supplied_narration=False, captions_requested=False)
        plan_ext = resolve_audio_plan(recipe, supplied_narration=True, captions_requested=False)
        plan_caps = resolve_audio_plan(recipe, supplied_narration=False, captions_requested=True)
        if recipe.tts.mode == "required" and not plan_no_narr.use_tts:
            unique_errors.append("recipe requires TTS but no audio stage or TTS configuration can provide it")

        return RecipeValidationResult(
            recipe_id=recipe.recipe_id,
            valid=not unique_errors,
            errors=unique_errors,
            warnings=unique_warnings,
            stage_checks=stage_checks,
            compatibility_edges=edges,
            required_engines=required_engines,
            missing_engines=missing_engines,
            audio_plan_without_narration=plan_no_narr,
            audio_plan_with_external_narration=plan_ext,
            audio_plan_captions_requested=plan_caps,
        )


class RecipeError(Exception):
    pass


class RecipeService:
    def __init__(self, session_factory, settings: Settings, registry: EngineRegistry,
                 compatibility: CompatibilityService):
        self._sf = session_factory
        self.settings = settings
        self.registry = registry
        self.compatibility = compatibility
        self.validator = RecipeValidator(registry, compatibility)

    def load_seed(self, reset: bool = False) -> int:
        count = 0
        folder = Path(self.settings.resolve_seed("recipes"))
        if not folder.exists():
            return 0
        for path in sorted(folder.glob("*.json")):
            recipe = Recipe(**json.loads(path.read_text(encoding="utf-8")))
            with self._sf() as session:
                existing = session.get(RecipeRow, recipe.recipe_id)
                if existing is not None and not reset:
                    continue
                result = self.validator.validate(recipe)
                payload = recipe.model_dump(mode="json")
                payload["validation"] = result.model_dump(mode="json")
                if existing is None:
                    session.add(RecipeRow(recipe_id=recipe.recipe_id, payload=payload,
                                          video_type=recipe.video_type, valid=result.valid))
                else:
                    existing.payload = payload
                    existing.video_type = recipe.video_type
                    existing.valid = result.valid
                session.commit()
                count += 1
        return count

    def create(self, recipe: Recipe | dict, actor: str = "user") -> tuple[Recipe, RecipeValidationResult]:
        r = recipe if isinstance(recipe, Recipe) else Recipe(**recipe)
        result = self.validator.validate(r)
        if not result.valid:
            raise RecipeError("invalid recipe: " + "; ".join(result.errors))
        payload = r.model_dump(mode="json")
        payload["validation"] = result.model_dump(mode="json")
        with self._sf() as session:
            existing = session.get(RecipeRow, r.recipe_id)
            if existing is not None:
                raise RecipeError(f"recipe '{r.recipe_id}' already exists")
            session.add(RecipeRow(recipe_id=r.recipe_id, payload=payload, video_type=r.video_type,
                                  valid=result.valid))
            session.commit()
        return r, result

    def _row_payload(self, row: RecipeRow) -> dict:
        payload = dict(row.payload)
        payload.pop("validation", None)
        return payload

    def get(self, recipe_id: str) -> Recipe:
        with self._sf() as session:
            row = session.get(RecipeRow, recipe_id)
            if row is None:
                raise RecipeError(f"unknown recipe '{recipe_id}'")
            return Recipe(**self._row_payload(row))

    def list(self, video_type: Optional[str] = None, valid_only: bool = False) -> list[dict]:
        with self._sf() as session:
            stmt = select(RecipeRow).order_by(RecipeRow.recipe_id)
            if video_type:
                stmt = stmt.where(RecipeRow.video_type == video_type)
            if valid_only:
                stmt = stmt.where(RecipeRow.valid.is_(True))
            rows = session.execute(stmt).scalars().all()
            out = []
            for r in rows:
                recipe = Recipe(**self._row_payload(r))
                out.append({
                    "recipe_id": recipe.recipe_id,
                    "name": recipe.name,
                    "video_type": recipe.video_type,
                    "description": recipe.description,
                    "valid": r.valid,
                    "stages": [s.model_dump(mode="json") for s in recipe.stages],
                    "engines": [s.engine_id for s in recipe.stages if s.engine_id],
                    "services": [s.service_id for s in recipe.stages if s.service_id],
                    "approval_required": recipe.approval_required,
                    "estimated_cost": recipe.estimated_cost,
                    "estimated_duration_seconds": recipe.estimated_duration_seconds,
                    "tts_mode": recipe.tts.mode,
                    "captions_available": recipe.captions_available,
                    "captions_default": recipe.captions_default,
                    "resource_requirements": recipe.resource_requirements.model_dump(mode="json"),
                    "tags": recipe.tags,
                })
            return out

    def all(self) -> list[Recipe]:
        with self._sf() as session:
            rows = session.execute(select(RecipeRow).order_by(RecipeRow.recipe_id)).scalars().all()
            return [Recipe(**self._row_payload(r)) for r in rows]

    def validate(self, recipe_id: str) -> RecipeValidationResult:
        return self.validator.validate(self.get(recipe_id))

    def refresh_validation(self) -> dict[str, dict]:
        """Re-validate all stored recipes (for example after an adapter or engine changes)."""
        out: dict[str, dict] = {}
        with self._sf() as session:
            rows = session.execute(select(RecipeRow)).scalars().all()
            for row in rows:
                recipe = Recipe(**self._row_payload(row))
                result = self.validator.validate(recipe)
                payload = dict(row.payload)
                payload["validation"] = result.model_dump(mode="json")
                row.payload = payload
                row.valid = result.valid
                out[recipe.recipe_id] = result.model_dump(mode="json")
            session.commit()
        return out

    def audio_plan(self, recipe_id: str, supplied_narration: bool = False,
                   captions_requested: bool = False) -> AudioPlan:
        return resolve_audio_plan(self.get(recipe_id), supplied_narration, captions_requested)
