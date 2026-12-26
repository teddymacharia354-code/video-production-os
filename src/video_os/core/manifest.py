"""Versioned Engine Manifest (schema 1.0) for the engine catalogue.

The manifest records what a project is, what it is documented to do, how much of
that has been verified, and how it can be wired into production. Evidence,
licensing and lifecycle are separate fields and are validated independently.
"""

from __future__ import annotations

import re
from datetime import datetime, timezone
from enum import Enum
from typing import Any, Literal, Optional

from pydantic import BaseModel, Field, field_validator, model_validator

from video_os.core import formats as fmt

ENGINE_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_\-]{1,63}$")
CAPABILITY_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_]{1,63}$")
COMMIT_RE = re.compile(r"^[0-9a-f]{7,40}$")


class LifecycleStatus(str, Enum):
    DISCOVERED = "discovered"
    RESEARCH_PENDING = "research_pending"
    EVIDENCE_VERIFIED = "evidence_verified"
    APPROVED_FOR_TESTING = "approved_for_testing"
    INSTALLATION_PENDING = "installation_pending"
    INSTALLED = "installed"
    INTEGRATION_PENDING = "integration_pending"
    INTEGRATED = "integrated"
    BENCHMARKED = "benchmarked"
    REJECTED = "rejected"
    DEPRECATED = "deprecated"


INSTALLED_LIFECYCLES = {
    LifecycleStatus.INSTALLED,
    LifecycleStatus.INTEGRATION_PENDING,
    LifecycleStatus.INTEGRATED,
    LifecycleStatus.BENCHMARKED,
}


class EvidenceLevel(str, Enum):
    UNVERIFIED = "unverified"
    REPOSITORY_CONFIRMED = "repository_confirmed"
    DOCUMENTATION_CONFIRMED = "documentation_confirmed"
    LICENCE_CONFIRMED = "licence_confirmed"
    INSTALLATION_TESTED = "installation_tested"
    INTEGRATION_TESTED = "integration_tested"
    BENCHMARKED = "benchmarked"


EVIDENCE_ORDER: list[EvidenceLevel] = [
    EvidenceLevel.UNVERIFIED,
    EvidenceLevel.REPOSITORY_CONFIRMED,
    EvidenceLevel.DOCUMENTATION_CONFIRMED,
    EvidenceLevel.LICENCE_CONFIRMED,
    EvidenceLevel.INSTALLATION_TESTED,
    EvidenceLevel.INTEGRATION_TESTED,
    EvidenceLevel.BENCHMARKED,
]

_EVIDENCE_REQUIRED_FLAGS: dict[EvidenceLevel, set[str]] = {
    EvidenceLevel.UNVERIFIED: set(),
    EvidenceLevel.REPOSITORY_CONFIRMED: {"repository_verified"},
    EvidenceLevel.DOCUMENTATION_CONFIRMED: {"repository_verified", "documentation_reviewed"},
    EvidenceLevel.LICENCE_CONFIRMED: {"repository_verified", "documentation_reviewed", "licence_verified"},
    EvidenceLevel.INSTALLATION_TESTED: {
        "repository_verified", "documentation_reviewed", "licence_verified", "implementation_tested",
    },
    EvidenceLevel.INTEGRATION_TESTED: {
        "repository_verified", "documentation_reviewed", "licence_verified",
        "implementation_tested", "integration_tested",
    },
    EvidenceLevel.BENCHMARKED: {
        "repository_verified", "documentation_reviewed", "licence_verified",
        "implementation_tested", "integration_tested", "benchmarked",
    },
}


class EngineType(str, Enum):
    PRODUCTION_ENGINE = "production_engine"
    ANIMATION_ENGINE = "animation_engine"
    CHARACTER_ANIMATION = "character_animation"
    SCENE_3D_ENGINE = "3d_scene_engine"
    EXPLAINER_ENGINE = "explainer_engine"
    MOTION_GRAPHICS = "motion_graphics"
    IMAGE_STORY_ENGINE = "image_story_engine"
    VIDEO_EDITOR = "video_editor"
    COMPOSITION_ENGINE = "composition_engine"
    ORCHESTRATION_ENGINE = "orchestration_engine"
    PRODUCTION_SKILL = "production_skill"
    RENDERING_FRAMEWORK = "rendering_framework"
    MEDIA_INFRASTRUCTURE = "media_infrastructure"


class CompatibilityLevel(str, Enum):
    DIRECT = "direct"
    ADAPTER_REQUIRED = "adapter_required"
    CONVERSION_REQUIRED = "conversion_required"
    CUSTOM_INTEGRATION_REQUIRED = "custom_integration_required"
    INCOMPATIBLE = "incompatible"
    UNKNOWN = "unknown"


class AdapterStatus(str, Enum):
    NOT_STARTED = "not_started"
    PLANNED = "planned"
    IN_PROGRESS = "in_progress"
    READY = "ready"
    INSTALLED = "installed"


class CommercialUse(str, Enum):
    ALLOWED = "allowed"
    RESTRICTED = "restricted"
    PROHIBITED = "prohibited"
    UNKNOWN = "unknown"


# Normalised licence identifiers. Anything else is rejected as an invalid licence state.
ALLOWED_LICENCES: set[str] = {
    "unknown", "MIT", "Apache-2.0", "AGPL-3.0", "GPL-3.0", "LGPL-3.0", "BSD-2-Clause", "BSD-3-Clause",
    "MPL-2.0", "ISC", "Unlicense", "CC0-1.0", "CC-BY-4.0", "CC-BY-SA-4.0", "CC-BY-NC-4.0", "Proprietary", "Other",
}
_LICENCE_ALIASES: dict[str, str] = {
    "mit": "MIT", "mit license": "MIT",
    "apache-2.0": "Apache-2.0", "apache license 2.0": "Apache-2.0", "apache 2.0": "Apache-2.0",
    "agpl-3.0": "AGPL-3.0", "agpl-3.0-only": "AGPL-3.0", "agpl-3.0-or-later": "AGPL-3.0",
    "gpl-3.0": "GPL-3.0", "gpl-3.0-only": "GPL-3.0", "lgpl-3.0": "LGPL-3.0",
    "bsd-2-clause": "BSD-2-Clause", "bsd-3-clause": "BSD-3-Clause", "mpl-2.0": "MPL-2.0",
    "isc": "ISC", "unlicense": "Unlicense", "cc0-1.0": "CC0-1.0", "proprietary": "Proprietary",
    "other": "Other", "noassertion": "unknown", "none": "unknown", "": "unknown",
}


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


# --------------------------------------------------------------------------- blocks

class EvidenceSource(BaseModel):
    type: Literal["github_repo_api", "readme", "license_file", "manual", "test_run", "benchmark", "documentation"]
    url: Optional[str] = None
    checked_at: Optional[datetime] = None
    note: str = ""


def derive_evidence_level(flags: dict[str, bool]) -> EvidenceLevel:
    """Highest evidence level fully supported by the tracked flags."""
    achieved = EvidenceLevel.UNVERIFIED
    enabled = {k for k, v in flags.items() if v}
    for level in EVIDENCE_ORDER:
        if _EVIDENCE_REQUIRED_FLAGS[level] <= enabled:
            achieved = level
    return achieved


class EvidenceBlock(BaseModel):
    repository_verified: bool = False
    documentation_reviewed: bool = False
    licence_verified: bool = False
    implementation_tested: bool = False
    integration_tested: bool = False
    benchmarked: bool = False
    evidence_level: EvidenceLevel = EvidenceLevel.UNVERIFIED
    sources: list[EvidenceSource] = Field(default_factory=list)

    def derived_level(self) -> EvidenceLevel:
        flags = self.model_dump(include={
            "repository_verified", "documentation_reviewed", "licence_verified",
            "implementation_tested", "integration_tested", "benchmarked",
        })
        return derive_evidence_level(flags)

    @model_validator(mode="after")
    def _check_level(self) -> "EvidenceBlock":
        expected = self.derived_level()
        if self.evidence_level != expected:
            raise ValueError(
                f"evidence_level '{self.evidence_level.value}' does not match the tracked flags "
                f"(derived: '{expected.value}'); evidence levels must not be conflated"
            )
        return self


class RepositoryInfo(BaseModel):
    url: Optional[str] = None
    default_branch: Optional[str] = None
    commit: Optional[str] = None
    last_checked: Optional[datetime] = None
    exists: Optional[bool] = None
    archived: Optional[bool] = None
    fork: Optional[bool] = None
    upstream_url: Optional[str] = None
    last_push_at: Optional[datetime] = None
    stars: Optional[int] = None
    documentation_url: Optional[str] = None

    @field_validator("url", "upstream_url", "documentation_url")
    @classmethod
    def _check_url(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not (v.startswith("https://") or v.startswith("http://")):
            raise ValueError("URL must start with http:// or https://")
        return v

    @field_validator("commit")
    @classmethod
    def _check_commit(cls, v: Optional[str]) -> Optional[str]:
        if v is not None and not COMMIT_RE.match(v):
            raise ValueError("commit must be a 7-40 character lowercase hex hash")
        return v

    @field_validator("stars")
    @classmethod
    def _check_stars(cls, v: Optional[int]) -> Optional[int]:
        if v is not None and v < 0:
            raise ValueError("stars must be >= 0")
        return v


class EngineClassification(BaseModel):
    primary_type: EngineType
    secondary_types: list[EngineType] = Field(default_factory=list)

    @model_validator(mode="after")
    def _no_dup(self) -> "EngineClassification":
        if len(set(self.secondary_types)) != len(self.secondary_types):
            raise ValueError("secondary_types must be unique")
        if self.primary_type in self.secondary_types:
            raise ValueError("primary_type must not also be listed in secondary_types")
        return self


class HardwareInfo(BaseModel):
    cpu: Optional[str] = None
    ram_gb_min: Optional[float] = None
    gpu_required: Optional[bool] = None
    gpu_vram_gb_min: Optional[float] = None
    storage_gb_estimate: Optional[float] = None
    notes: list[str] = Field(default_factory=list)

    @field_validator("ram_gb_min", "gpu_vram_gb_min", "storage_gb_estimate")
    @classmethod
    def _non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError("hardware values must be >= 0")
        return v


class AudioInfo(BaseModel):
    native_tts: Optional[bool] = None
    tts_bypassable: Optional[bool] = None
    external_audio_supported: Optional[bool] = None
    audio_export: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    @field_validator("audio_export")
    @classmethod
    def _check_exports(cls, v: list[str]) -> list[str]:
        known = {"mp3", "wav", "aac", "mp4", "m4a", "flac", "ogg"}
        bad = [x for x in v if x not in known]
        if bad:
            raise ValueError(f"unknown audio_export format(s): {bad}")
        return v


class LicensingInfo(BaseModel):
    repository_license: str = "unknown"
    commercial_use: CommercialUse = CommercialUse.UNKNOWN
    licence_source: Optional[str] = None
    licence_verified_at: Optional[datetime] = None
    asset_licences_reviewed: bool = False
    notes: list[str] = Field(default_factory=list)

    @field_validator("repository_license", mode="before")
    @classmethod
    def _normalise_license(cls, v: Any) -> str:
        if v is None:
            return "unknown"
        raw = str(v).strip()
        if raw in ALLOWED_LICENCES:
            return raw
        alias = _LICENCE_ALIASES.get(raw.lower())
        if alias is not None:
            return alias
        raise ValueError(
            f"invalid licence state '{raw}'; expected one of {sorted(ALLOWED_LICENCES)} (case-sensitive SPDX id)"
        )

    @model_validator(mode="after")
    def _check_consistency(self) -> "LicensingInfo":
        if self.repository_license == "unknown":
            if self.commercial_use != CommercialUse.UNKNOWN:
                raise ValueError("commercial_use must be 'unknown' when repository_license is 'unknown'")
            if self.licence_verified_at is not None:
                raise ValueError("licence_verified_at must be empty when repository_license is 'unknown'")
        if self.commercial_use != CommercialUse.UNKNOWN and self.repository_license == "unknown":
            raise ValueError("commercial_use cannot be known without a known repository_license")
        return self


class IntegrationInfo(BaseModel):
    adapter_status: AdapterStatus = AdapterStatus.NOT_STARTED
    adapter_id: Optional[str] = None
    limitations: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)


class BenchmarkRecord(BaseModel):
    """Standard benchmark record. Null values mean 'not measured' and are allowed."""

    benchmark_id: Optional[str] = None
    engine_id: Optional[str] = None
    engine_version: Optional[str] = None
    commit: Optional[str] = None
    scenario: str = ""
    environment: Literal["local_cpu", "ec2_cpu", "ec2_gpu", "kaggle_gpu", "other"] = "local_cpu"
    hardware_environment: str = ""
    input_dimensions: Optional[str] = None
    output_dimensions: Optional[str] = None
    media_duration_seconds: Optional[float] = None
    fps: Optional[float] = None
    render_time_seconds: Optional[float] = None
    peak_ram_mb: Optional[float] = None
    cpu_utilization_pct: Optional[float] = None
    gpu_utilization_pct: Optional[float] = None
    vram_mb: Optional[float] = None
    disk_usage_mb: Optional[float] = None
    failure_rate: Optional[float] = None
    quality_assessment: Optional[str] = None
    estimated_cost_usd: Optional[float] = None
    measured_at: Optional[datetime] = None
    notes: list[str] = Field(default_factory=list)

    @field_validator(
        "media_duration_seconds", "fps", "render_time_seconds", "peak_ram_mb", "vram_mb",
        "disk_usage_mb", "estimated_cost_usd",
    )
    @classmethod
    def _non_negative(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError("benchmark values must be >= 0")
        return v

    @field_validator("cpu_utilization_pct", "gpu_utilization_pct", "failure_rate")
    @classmethod
    def _pct(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and not (0 <= v <= 100):
            raise ValueError("percentage values must be between 0 and 100")
        return v


# --------------------------------------------------------------------------- manifest

class EngineManifest(BaseModel):
    model_config = {"extra": "forbid"}

    schema_version: Literal["1.0"] = "1.0"
    engine_id: str
    name: str = Field(min_length=1)
    description: str = ""

    repository: RepositoryInfo = Field(default_factory=RepositoryInfo)
    classification: EngineClassification
    lifecycle_status: LifecycleStatus = LifecycleStatus.DISCOVERED
    evidence: EvidenceBlock = Field(default_factory=EvidenceBlock)

    capabilities: list[str] = Field(default_factory=list)
    inputs: list[str] = Field(default_factory=list)
    outputs: list[str] = Field(default_factory=list)
    dependencies: list[str] = Field(default_factory=list)

    hardware: HardwareInfo = Field(default_factory=HardwareInfo)
    audio: AudioInfo = Field(default_factory=AudioInfo)
    licensing: LicensingInfo = Field(default_factory=LicensingInfo)
    integration: IntegrationInfo = Field(default_factory=IntegrationInfo)
    benchmarks: list[BenchmarkRecord] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    # Execution readiness (kept separate from evidence and lifecycle).
    installed: bool = False
    available_for_selection: bool = False
    production_approved: bool = False

    # Optional metadata used by selection, recipes and the dashboard.
    aliases: list[str] = Field(default_factory=list)
    tags: list[str] = Field(default_factory=list)
    aspect_ratios: list[str] = Field(default_factory=list)
    frame_rates: list[int] = Field(default_factory=list)
    alpha_support: Optional[bool] = None
    editable_output: Optional[bool] = None
    visual_family: Optional[str] = None
    supported_styles: list[str] = Field(default_factory=list)
    estimated_cost_usd_per_minute: Optional[float] = None
    estimated_runtime_minutes: Optional[float] = None
    explicit_compatibility: dict[str, CompatibilityLevel] = Field(default_factory=dict)
    incompatible_with: list[str] = Field(default_factory=list)
    adapter: Optional[str] = None
    spec_path: Optional[str] = None
    resources_path: Optional[str] = None

    # ------------------------------------------------------------------ validators
    @field_validator("engine_id")
    @classmethod
    def _check_engine_id(cls, v: str) -> str:
        if not ENGINE_ID_RE.match(v):
            raise ValueError("engine_id must be 2-64 chars of lowercase letters, digits, '_' or '-'")
        return v

    @field_validator("capabilities")
    @classmethod
    def _check_capabilities(cls, v: list[str]) -> list[str]:
        bad = [c for c in v if not CAPABILITY_ID_RE.match(c)]
        if bad:
            raise ValueError(f"capability ids must be lowercase snake_case: {bad}")
        if len(set(v)) != len(v):
            raise ValueError("capabilities must not contain duplicates")
        return v

    @field_validator("inputs")
    @classmethod
    def _check_inputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_input_tokens(v)
        if bad:
            raise ValueError(f"unknown input format token(s): {bad}; allowed: {sorted(fmt.INPUT_FORMATS)}")
        if len(set(v)) != len(v):
            raise ValueError("inputs must not contain duplicates")
        return v

    @field_validator("outputs")
    @classmethod
    def _check_outputs(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_output_tokens(v)
        if bad:
            raise ValueError(f"unknown output format token(s): {bad}; allowed: {sorted(fmt.OUTPUT_FORMATS)}")
        if len(set(v)) != len(v):
            raise ValueError("outputs must not contain duplicates")
        return v

    @field_validator("frame_rates")
    @classmethod
    def _check_fps(cls, v: list[int]) -> list[int]:
        if any(f <= 0 for f in v):
            raise ValueError("frame rates must be positive")
        return v

    @field_validator("aspect_ratios")
    @classmethod
    def _check_aspects(cls, v: list[str]) -> list[str]:
        for a in v:
            parts = a.split(":")
            if len(parts) != 2 or not all(p.isdigit() and int(p) > 0 for p in parts):
                raise ValueError(f"invalid aspect ratio '{a}', expected like '16:9'")
        return v

    @field_validator("estimated_cost_usd_per_minute", "estimated_runtime_minutes")
    @classmethod
    def _non_negative_optional(cls, v: Optional[float]) -> Optional[float]:
        if v is not None and v < 0:
            raise ValueError("values must be >= 0")
        return v

    @model_validator(mode="after")
    def _check_states(self) -> "EngineManifest":
        ev = self.evidence
        lc = self.lifecycle_status

        # Evidence and licence cross-checks.
        if ev.licence_verified:
            if self.licensing.repository_license == "unknown":
                raise ValueError("evidence.licence_verified requires a known repository_license")
            if not self.licensing.licence_source or self.licensing.licence_verified_at is None:
                raise ValueError("licence_verified requires licence_source and licence_verified_at")
        elif self.licensing.repository_license != "unknown":
            raise ValueError(
                "a known repository_license requires evidence.licence_verified=true; "
                "use repository_license 'unknown' when the licence is not verified"
            )

        # Lifecycle can only claim what the evidence supports.
        if lc == LifecycleStatus.EVIDENCE_VERIFIED and not (ev.repository_verified and ev.documentation_reviewed):
            raise ValueError("lifecycle_status 'evidence_verified' requires repository_verified and documentation_reviewed")
        if lc == LifecycleStatus.APPROVED_FOR_TESTING and not ev.repository_verified:
            raise ValueError("lifecycle_status 'approved_for_testing' requires repository_verified")
        if lc == LifecycleStatus.INTEGRATED and not ev.integration_tested:
            raise ValueError("lifecycle_status 'integrated' requires evidence.integration_tested")
        if lc == LifecycleStatus.BENCHMARKED and not ev.benchmarked:
            raise ValueError("lifecycle_status 'benchmarked' requires evidence.benchmarked")
        if lc == LifecycleStatus.INTEGRATED and self.integration.adapter_status not in {AdapterStatus.READY, AdapterStatus.INSTALLED}:
            raise ValueError("lifecycle_status 'integrated' requires integration.adapter_status 'ready' or 'installed'")

        # installed flag mirrors lifecycle.
        if lc in INSTALLED_LIFECYCLES:
            self.installed = True
        elif self.installed:
            raise ValueError(
                "installed=true requires lifecycle_status in installed/integration_pending/integrated/benchmarked"
            )
        if self.available_for_selection and not self.installed:
            raise ValueError("available_for_selection requires installed=true")
        if self.production_approved:
            if not (self.installed and self.available_for_selection):
                raise ValueError("production_approved requires installed=true and available_for_selection=true")
            if not ev.integration_tested:
                raise ValueError("production_approved requires evidence.integration_tested=true")
            if not ev.implementation_tested:
                raise ValueError("production_approved requires evidence.implementation_tested=true")

        # Install/integration consistency.
        if lc in {LifecycleStatus.INSTALLED, LifecycleStatus.INTEGRATION_PENDING, LifecycleStatus.INTEGRATED, LifecycleStatus.BENCHMARKED}:
            if self.integration.adapter_status == AdapterStatus.NOT_STARTED and not self.evidence.implementation_tested:
                raise ValueError("installed lifecycle requires an adapter status or implementation test evidence")
        return self

    # ------------------------------------------------------------------ helpers
    def level1_compact(self) -> dict[str, Any]:
        """Compact registry entry (Level 1 knowledge) used for catalogue browsing and selection."""
        return {
            "engine_id": self.engine_id,
            "name": self.name,
            "primary_type": self.classification.primary_type.value,
            "secondary_types": [t.value for t in self.classification.secondary_types],
            "lifecycle_status": self.lifecycle_status.value,
            "capabilities": self.capabilities,
            "inputs": self.inputs,
            "outputs": self.outputs,
            "evidence_level": self.evidence.evidence_level.value,
            "licence": self.licensing.repository_license,
            "commercial_use": self.licensing.commercial_use.value,
            "installed": self.installed,
            "available_for_selection": self.available_for_selection,
            "production_approved": self.production_approved,
            "adapter_status": self.integration.adapter_status.value,
            "integration_tested": self.evidence.integration_tested,
            "gpu_required": self.hardware.gpu_required,
            "vram_gb_min": self.hardware.gpu_vram_gb_min,
            "ram_gb_min": self.hardware.ram_gb_min,
        }

    def as_dict(self) -> dict[str, Any]:
        return self.model_dump(mode="json")
