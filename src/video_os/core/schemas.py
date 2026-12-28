"""Pydantic schemas for channels, briefs, scenes, plans, decisions and reports."""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Any, Optional

from pydantic import BaseModel, Field, field_validator

from video_os.core.manifest import CompatibilityLevel


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def new_id(prefix: str) -> str:
    import uuid

    return f"{prefix}_{uuid.uuid4().hex[:12]}"


class ResourceRequirement(BaseModel):
    """Legacy planning resource block (kept for the channel/planning schemas)."""
    cpu_cores: int = 2
    ram_gb: float = 4.0
    gpu_required: bool = False
    vram_gb: float = 0.0
    gpu_type: Optional[str] = None
    os: str = "linux"
    storage_gb: float = 10.0
    network_required: bool = False
    max_runtime_minutes: Optional[int] = None
    dependencies: list[str] = Field(default_factory=list)
    estimated_runtime_minutes_for_60s_video: float = 3.0


# --------------------------------------------------------------------------- channel

class OutputDefaults(BaseModel):
    resolution: str = "1280x720"
    aspect_ratio: str = "16:9"
    fps: int = 24
    format: str = "mp4"
    video_codec: str = "libx264"
    audio_codec: str = "aac"
    audio_bitrate: str = "128k"
    video_bitrate: Optional[str] = None


class DurationTarget(BaseModel):
    min_seconds: float = 20.0
    target_seconds: float = 45.0
    max_seconds: float = 90.0


class VoiceProfile(BaseModel):
    provider: Optional[str] = None            # None -> platform default provider
    voice_id: str = "default"
    language: str = "en"
    speed: float = 1.0
    pitch: float = 0.0
    style: Optional[str] = None


class StyleMixPolicy(BaseModel):
    allowed_family_pairs: list[list[str]] = Field(default_factory=list)
    allow_unlisted_mixes: bool = False


class CharacterIdentity(BaseModel):
    name: str = Field(min_length=1, max_length=64)
    seed: int = Field(default=1, ge=0, le=2**31 - 1)
    coat: str = Field(default="#327270", pattern=r"^#[a-fA-F0-9]{6}$")
    trim: str = Field(default="#F5E1B1", pattern=r"^#[a-fA-F0-9]{6}$")
    headwear: str = Field(default="#B84C34", pattern=r"^#[a-fA-F0-9]{6}$")
    proportions: float = Field(default=1, ge=.8, le=1.2)
    reference_assets: list[str] = Field(default_factory=list, max_length=8)


class QARequirements(BaseModel):
    min_duration_seconds: float = 1.0
    max_duration_seconds: Optional[float] = None
    min_resolution: str = "640x360"
    aspect_ratio: Optional[str] = None
    expected_fps: Optional[int] = None
    require_audio: bool = False
    audio_sync_tolerance_seconds: float = 0.5
    allow_black_frames: bool = False
    black_frame_ratio_limit: float = 0.02
    require_project_files: bool = True
    require_contact_sheet: bool = True
    video_codec: Optional[str] = None


class PublishingPreferences(BaseModel):
    captions_default: bool = False
    title_template: str = "{title}"
    description_template: str = ""
    tags: list[str] = Field(default_factory=list)
    visibility: str = "private"
    auto_publish: bool = False


class ChannelProfile(BaseModel):
    channel_id: str
    name: str
    niche: str = ""
    target_audience: str = ""
    language: str = "en"
    target_geography: str = ""
    branding: str = ""
    content_strategy: str = ""
    monetization_goals: str = ""
    script_style: str = ""
    tone: str = ""
    visual_identity: str = ""
    preferred_styles: list[str] = Field(default_factory=list)
    disallowed_styles: list[str] = Field(default_factory=list)
    style_mix_policy: StyleMixPolicy = Field(default_factory=StyleMixPolicy)
    character_references: list[str] = Field(default_factory=list)
    character_profiles: dict[str, CharacterIdentity] = Field(default_factory=dict, max_length=32)
    environment_references: list[str] = Field(default_factory=list)
    narration_voice_profile: VoiceProfile = Field(default_factory=VoiceProfile)
    pronunciation_rules: dict[str, str] = Field(default_factory=dict)
    content_restrictions: list[str] = Field(default_factory=list)
    preferred_engines: list[str] = Field(default_factory=list)
    disallowed_engines: list[str] = Field(default_factory=list)
    approved_engines: Optional[list[str]] = None   # None = any production-approved engine
    default_output: OutputDefaults = Field(default_factory=OutputDefaults)
    video_duration_target: DurationTarget = Field(default_factory=DurationTarget)
    budget_per_video_usd: float = 5.0
    monthly_budget_usd: float = 50.0
    auto_approve_within_budget: bool = False
    qa_requirements: QARequirements = Field(default_factory=QARequirements)
    publishing: PublishingPreferences = Field(default_factory=PublishingPreferences)
    is_template: bool = False

    @field_validator("channel_id")
    @classmethod
    def _check_channel_id(cls, v: str) -> str:
        import re

        if not re.match(r"^[a-z0-9][a-z0-9_\-]{1,63}$", v):
            raise ValueError("channel_id must be lowercase letters, digits, '_' or '-'")
        return v


# --------------------------------------------------------------------------- brief / scenes

class VideoBrief(BaseModel):
    idea: str
    channel_id: str
    title: Optional[str] = None
    script: Optional[str] = None
    narration_file: Optional[str] = None      # externally supplied voiceover -> skip TTS
    captions_requested: bool = False
    duration_seconds: Optional[float] = None
    aspect_ratio: Optional[str] = None
    resolution: Optional[str] = None
    scene_count: Optional[int] = None
    required_engines: list[str] = Field(default_factory=list)
    forbidden_engines: list[str] = Field(default_factory=list)
    style_hints: list[str] = Field(default_factory=list)
    visual_purpose_hints: list[str] = Field(default_factory=list)
    force_style_mix: list[str] = Field(default_factory=list)   # visual families to force-mix (for testing rejection)
    budget_cap_usd: Optional[float] = None
    allow_gpu: bool = True
    priority: int = 5
    notes: str = ""


class SceneSpec(BaseModel):
    scene_id: str
    index: int
    narration: str = ""
    description: str = ""
    visual_purpose: str = "explanation"     # establishing | character_reaction | explanation | ...
    required_capabilities: list[str] = Field(default_factory=list)
    duration_seconds: Optional[float] = None
    preferred_styles: list[str] = Field(default_factory=list)
    gpu_heavy: bool = False


class SceneBreakdown(BaseModel):
    title: str
    concept: str
    script: str
    scenes: list[SceneSpec]
    audience: str = ""
    visual_direction: str = ""
    llm_usage: dict[str, Any] = Field(default_factory=dict)


# --------------------------------------------------------------------------- decisions / plan

class EngineScore(BaseModel):
    engine_id: str
    total: float
    capability_match: float
    style_fit: float
    reliability: float
    cost_penalty: float
    channel_preference: float
    capped_gpu: bool = False
    breakdown: dict[str, Any] = Field(default_factory=dict)


class SceneAssignment(BaseModel):
    scene_id: str
    visual_purpose: str
    engine_id: str
    input_kind: str = "still_image"        # what the engine produces for this scene
    bridge: CompatibilityLevel = CompatibilityLevel.DIRECT
    reason: str = ""
    score: float = 0.0
    alternatives: list[EngineScore] = Field(default_factory=list)


class RejectedCombination(BaseModel):
    engines: list[str]
    reason: str
    level: CompatibilityLevel = CompatibilityLevel.INCOMPATIBLE


class PairCompatibility(BaseModel):
    engine_a: str
    engine_b: str
    level: CompatibilityLevel
    bridge: str
    reason: str


class RecipeDecision(BaseModel):
    is_hybrid: bool
    engines: list[str]
    scene_assignments: list[SceneAssignment]
    composition_strategy: str
    compatibility_matrix: list[PairCompatibility] = Field(default_factory=list)
    rejected_combinations: list[RejectedCombination] = Field(default_factory=list)
    hybrid_benefit: float = 0.0
    hybrid_complexity: float = 0.0
    rationale: list[str] = Field(default_factory=list)
    alternatives_by_scene: dict[str, list[EngineScore]] = Field(default_factory=dict)
    candidate_engines: list[str] = Field(default_factory=list)
    excluded_engines: dict[str, str] = Field(default_factory=dict)


class CostEstimateLine(BaseModel):
    category: str
    item: str
    quantity: float
    unit: str
    unit_price_usd: float
    amount_usd: float
    basis: str = "estimated"


class TTSSetting(BaseModel):
    mode: str = "tts"                          # tts | external_file | none
    provider: Optional[str] = None
    voice_profile: VoiceProfile = Field(default_factory=VoiceProfile)
    external_file: Optional[str] = None
    pronunciation_rules: dict[str, str] = Field(default_factory=dict)
    captions: bool = False
    estimated_characters: int = 0


class ExecutionEstimate(BaseModel):
    target: str = "local"
    target_reason: str = ""
    cpu_cores: int = 2
    ram_gb: float = 4.0
    gpu_required: bool = False
    vram_gb: float = 0.0
    estimated_runtime_minutes: float = 2.0
    available: bool = True
    unavailable_reasons: dict[str, str] = Field(default_factory=dict)


class ProductionPlan(BaseModel):
    plan_id: str = Field(default_factory=lambda: new_id("plan"))
    job_id: Optional[str] = None
    created_at: datetime = Field(default_factory=utcnow)
    title: str
    concept: str
    channel_id: str
    audience: str = ""
    visual_direction: str = ""
    script: str = ""
    scene_breakdown: list[SceneSpec] = Field(default_factory=list)
    engines: list[str] = Field(default_factory=list)
    reason_per_engine: dict[str, str] = Field(default_factory=dict)
    decision: RecipeDecision
    hybrid_strategy: str = ""
    tts: TTSSetting = Field(default_factory=TTSSetting)
    reserved_external_narration: Optional[str] = None
    expected_duration_seconds: float = 30.0
    resolution: str = "1280x720"
    aspect_ratio: str = "16:9"
    fps: int = 24
    output_format: str = "mp4"
    resource_requirements: ResourceRequirement = Field(default_factory=ResourceRequirement)
    execution: ExecutionEstimate = Field(default_factory=ExecutionEstimate)
    estimated_cost_usd: float = 0.0
    cost_lines: list[CostEstimateLine] = Field(default_factory=list)
    estimated_runtime_minutes: float = 2.0
    qa_requirements: QARequirements = Field(default_factory=QARequirements)
    risks: list[str] = Field(default_factory=list)
    requires_approval: bool = True
    approval_reasons: list[str] = Field(default_factory=list)
    scene_ir: list[dict[str, Any]] = Field(default_factory=list)
    analysis: dict[str, Any] = Field(default_factory=dict)

    def summarize(self) -> dict[str, Any]:
        return {
            "plan_id": self.plan_id,
            "title": self.title,
            "channel_id": self.channel_id,
            "engines": self.engines,
            "hybrid": self.decision.is_hybrid,
            "scene_assignments": {
                a.scene_id: a.engine_id for a in self.decision.scene_assignments
            },
            "estimated_cost_usd": self.estimated_cost_usd,
            "estimated_runtime_minutes": self.estimated_runtime_minutes,
            "execution": self.execution.model_dump(),
            "requires_approval": self.requires_approval,
            "approval_reasons": self.approval_reasons,
            "tts_mode": self.tts.mode,
            "rejected_combinations": [r.model_dump() for r in self.decision.rejected_combinations],
        }


# --------------------------------------------------------------------------- jobs

class JobStatus(str, Enum):
    CREATED = "CREATED"
    VALIDATING = "VALIDATING"
    PLANNING = "PLANNING"
    AWAITING_APPROVAL = "AWAITING_APPROVAL"
    QUEUED = "QUEUED"
    PROVISIONING = "PROVISIONING"
    RUNNING = "RUNNING"
    UPLOADING = "UPLOADING"
    VERIFYING = "VERIFYING"
    QA = "QA"
    COMPLETED = "COMPLETED"
    FAILED = "FAILED"
    CANCELLED = "CANCELLED"
    PAUSED = "PAUSED"


TERMINAL_STATUSES = {JobStatus.COMPLETED, JobStatus.FAILED, JobStatus.CANCELLED}

ALLOWED_TRANSITIONS: dict[JobStatus, set[JobStatus]] = {
    JobStatus.CREATED: {JobStatus.VALIDATING, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.VALIDATING: {JobStatus.PLANNING, JobStatus.FAILED, JobStatus.CANCELLED, JobStatus.PAUSED},
    JobStatus.PLANNING: {JobStatus.AWAITING_APPROVAL, JobStatus.QUEUED, JobStatus.FAILED, JobStatus.CANCELLED},
    JobStatus.AWAITING_APPROVAL: {JobStatus.QUEUED, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.QUEUED: {JobStatus.PROVISIONING, JobStatus.CANCELLED, JobStatus.PAUSED, JobStatus.FAILED},
    JobStatus.PROVISIONING: {JobStatus.RUNNING, JobStatus.FAILED, JobStatus.PAUSED, JobStatus.CANCELLED},
    JobStatus.RUNNING: {JobStatus.UPLOADING, JobStatus.FAILED, JobStatus.PAUSED, JobStatus.CANCELLED},
    JobStatus.UPLOADING: {JobStatus.VERIFYING, JobStatus.FAILED, JobStatus.PAUSED},
    JobStatus.VERIFYING: {JobStatus.QA, JobStatus.FAILED, JobStatus.PAUSED},
    JobStatus.QA: {JobStatus.COMPLETED, JobStatus.FAILED},
    JobStatus.PAUSED: {JobStatus.QUEUED, JobStatus.CANCELLED, JobStatus.FAILED},
    JobStatus.FAILED: {JobStatus.QUEUED},      # explicit retry only
    JobStatus.CANCELLED: set(),
    JobStatus.COMPLETED: set(),
}

VALID_STATUS_VALUES = [s.value for s in JobStatus]


def now_iso() -> str:
    return utcnow().isoformat()
