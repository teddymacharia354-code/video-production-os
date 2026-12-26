"""Constraint-based engine discovery for the Production Director.

Queries the registry by capabilities, I/O formats, hardware, licence and evidence.
Unknown information lowers confidence and is reported as missing information; it
is never silently assumed to be satisfied.
"""

from __future__ import annotations

from typing import Optional

from pydantic import BaseModel, Field

from video_os.core.manifest import (
    CommercialUse,
    EngineManifest,
    EngineType,
    EvidenceLevel,
    LifecycleStatus,
)
from video_os.core.registry import EngineRegistry

_EVIDENCE_SCORE = {
    EvidenceLevel.UNVERIFIED: 0.0,
    EvidenceLevel.REPOSITORY_CONFIRMED: 0.2,
    EvidenceLevel.DOCUMENTATION_CONFIRMED: 0.4,
    EvidenceLevel.LICENCE_CONFIRMED: 0.6,
    EvidenceLevel.INSTALLATION_TESTED: 0.75,
    EvidenceLevel.INTEGRATION_TESTED: 0.9,
    EvidenceLevel.BENCHMARKED: 1.0,
}


class EngineRequirements(BaseModel):
    capabilities_all: list[str] = Field(default_factory=list)
    capabilities_any: list[str] = Field(default_factory=list)
    accepts_any_inputs: list[str] = Field(default_factory=list)
    outputs_any: list[str] = Field(default_factory=list)
    outputs_all: list[str] = Field(default_factory=list)
    cpu_only: bool = False
    gpu_required: Optional[bool] = None
    max_ram_gb_min: Optional[float] = None
    max_vram_gb_min: Optional[float] = None
    commercial_use_ok: bool = True
    require_verified_licence: bool = False
    lifecycle_in: list[LifecycleStatus] = Field(default_factory=list)
    min_evidence: Optional[EvidenceLevel] = None
    primary_types: list[EngineType] = Field(default_factory=list)
    installed_only: bool = False
    integration_tested_only: bool = False
    exclude_engines: list[str] = Field(default_factory=list)
    include_mock: bool = True
    text: Optional[str] = None


class EngineCandidate(BaseModel):
    engine_id: str
    name: str
    primary_type: str
    lifecycle_status: str
    evidence_level: str
    licence: str
    commercial_use: str
    installed: bool
    integration_tested: bool
    adapter_status: str
    hardware: dict
    matched: list[str] = Field(default_factory=list)
    missing_information: list[str] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    confidence: float
    score: float
    excluded_reason: Optional[str] = None


_EVIDENCE_INDEX = {lvl: i for i, lvl in enumerate([
    EvidenceLevel.UNVERIFIED, EvidenceLevel.REPOSITORY_CONFIRMED, EvidenceLevel.DOCUMENTATION_CONFIRMED,
    EvidenceLevel.LICENCE_CONFIRMED, EvidenceLevel.INSTALLATION_TESTED, EvidenceLevel.INTEGRATION_TESTED,
    EvidenceLevel.BENCHMARKED,
])}


class EngineQueryService:
    def __init__(self, registry: EngineRegistry):
        self.registry = registry

    def search(self, req: EngineRequirements | dict) -> dict:
        if isinstance(req, dict):
            req = EngineRequirements(**req)
        candidates: list[EngineCandidate] = []
        for engine in self.registry.list():
            c = self._evaluate(engine, req)
            if c.excluded_reason is None:
                candidates.append(c)
        candidates.sort(key=lambda c: (-c.score, -c.confidence, c.engine_id))
        return {
            "requirements": req.model_dump(mode="json"),
            "count": len(candidates),
            "candidates": [c.model_dump(mode="json") for c in candidates],
        }

    def query_engines(self, req: EngineRequirements | dict) -> list[EngineCandidate]:
        return [EngineCandidate(**c) for c in self.search(req)["candidates"]]

    # ------------------------------------------------------------------
    def _evaluate(self, e: EngineManifest, req: EngineRequirements) -> EngineCandidate:
        matched: list[str] = []
        missing: list[str] = []
        limitations: list[str] = list(e.integration.limitations)
        warnings: list[str] = []
        exclusion: Optional[str] = None

        def exclude(reason: str) -> None:
            nonlocal exclusion
            if exclusion is None:
                exclusion = reason

        if req.exclude_engines and e.engine_id in req.exclude_engines:
            exclude("excluded by request")
        if not req.include_mock and e.engine_id.startswith("mock_"):
            exclude("mock engine excluded")
        if req.lifecycle_in and e.lifecycle_status not in req.lifecycle_in:
            exclude(f"lifecycle status is '{e.lifecycle_status.value}'")
        if not req.lifecycle_in and e.lifecycle_status in {LifecycleStatus.REJECTED, LifecycleStatus.DEPRECATED}:
            exclude(f"lifecycle status is '{e.lifecycle_status.value}'")
        if req.primary_types and e.classification.primary_type not in req.primary_types:
            exclude("primary type does not match")
        if req.min_evidence is not None and _EVIDENCE_INDEX[e.evidence.evidence_level] < _EVIDENCE_INDEX[req.min_evidence]:
            exclude(f"evidence level '{e.evidence.evidence_level.value}' is below '{req.min_evidence.value}'")
        if req.installed_only and not e.installed:
            exclude("not installed")
        if req.integration_tested_only and not e.evidence.integration_tested:
            exclude("not integration-tested")

        # Capabilities (required).
        missing_caps = [c for c in req.capabilities_all if c not in e.capabilities]
        if missing_caps:
            exclude(f"missing required capabilities: {missing_caps}")
        else:
            matched.extend(req.capabilities_all)
        if req.capabilities_any:
            any_hit = [c for c in req.capabilities_any if c in e.capabilities]
            if not any_hit:
                exclude(f"none of the any-capabilities matched: {req.capabilities_any}")
            else:
                matched.extend(any_hit)

        # I/O.
        if req.accepts_any_inputs:
            if not e.inputs:
                missing.append("input formats are not documented")
                warnings.append("cannot confirm accepted inputs")
            elif not set(req.accepts_any_inputs) & set(e.inputs):
                exclude(f"accepts none of {req.accepts_any_inputs}")
            else:
                matched.extend(sorted(set(req.accepts_any_inputs) & set(e.inputs)))
        if req.outputs_any:
            if not e.outputs:
                missing.append("output formats are not documented")
                warnings.append("cannot confirm exported outputs")
            elif not set(req.outputs_any) & set(e.outputs):
                exclude(f"produces none of {req.outputs_any}")
            else:
                matched.extend(sorted(set(req.outputs_any) & set(e.outputs)))
        if req.outputs_all:
            lacking = [o for o in req.outputs_all if o not in e.outputs]
            if lacking:
                exclude(f"does not declare outputs: {lacking}")
            else:
                matched.extend(req.outputs_all)

        # Hardware.
        hw = e.hardware
        if req.cpu_only:
            if hw.gpu_required is True:
                exclude("requires a GPU")
            elif hw.gpu_required is None:
                missing.append("GPU requirement not documented")
                warnings.append("cannot confirm CPU-only execution")
        if req.gpu_required is not None:
            if hw.gpu_required is None:
                missing.append("GPU requirement not documented")
            elif hw.gpu_required != req.gpu_required:
                exclude(f"gpu_required is {hw.gpu_required}")
        if req.max_ram_gb_min is not None:
            if hw.ram_gb_min is None:
                missing.append("RAM requirement not documented")
            elif hw.ram_gb_min > req.max_ram_gb_min:
                exclude(f"requires {hw.ram_gb_min} GB RAM")
        if req.max_vram_gb_min is not None:
            if hw.gpu_vram_gb_min is None:
                if hw.gpu_required is True:
                    missing.append("VRAM requirement not documented")
            elif hw.gpu_vram_gb_min > req.max_vram_gb_min:
                exclude(f"requires {hw.gpu_vram_gb_min} GB VRAM")

        # Licence.
        if req.commercial_use_ok:
            cu = e.licensing.commercial_use
            if cu == CommercialUse.PROHIBITED:
                exclude("licence prohibits commercial use")
            elif cu == CommercialUse.UNKNOWN:
                missing.append("licence/commercial-use status not verified")
                warnings.append("commercial rights must not be assumed")
                if req.require_verified_licence:
                    exclude("licence not verified")
            elif cu == CommercialUse.RESTRICTED:
                limitations.append(
                    f"licence {e.licensing.repository_license} has commercial-use conditions; legal review required"
                )
        if req.require_verified_licence and not e.evidence.licence_verified:
            exclude("licence not verified")

        # Text filter.
        if req.text:
            q = req.text.lower()
            hay = " ".join([e.engine_id, e.name, e.description, *e.capabilities, *e.aliases, *e.tags]).lower()
            if q not in hay:
                exclude("does not match text filter")
            else:
                matched.append(f"text:{q}")

        # Unknown information in other important fields also lowers confidence.
        if e.hardware.gpu_required is None and "GPU requirement not documented" not in missing:
            missing.append("GPU requirement not documented")
        if not e.licensing.asset_licences_reviewed:
            missing.append("third-party asset licences not reviewed")
        if e.capabilities == [] and (req.capabilities_all or req.capabilities_any):
            missing.append("capabilities not documented")

        evidence_score = _EVIDENCE_SCORE[e.evidence.evidence_level]
        readiness = (1.0 if e.installed else 0.0) * 0.5 + (1.0 if e.evidence.integration_tested else 0.0) * 0.5
        specificity = 0.0
        requested = len(req.capabilities_all) + len(req.capabilities_any) + len(req.outputs_any) + len(req.outputs_all)
        if requested:
            hits = len([m for m in matched if not m.startswith("text:")])
            specificity = min(1.0, hits / requested)
        completeness = max(0.0, 1.0 - 0.12 * len([m for m in missing if not m.startswith("third-party")]))
        confidence = round(max(0.0, min(1.0, 0.4 * evidence_score + 0.25 * readiness + 0.35 * completeness)), 4)
        score = round(0.45 * evidence_score + 0.2 * readiness + 0.25 * specificity + 0.2 * completeness, 4)

        return EngineCandidate(
            engine_id=e.engine_id,
            name=e.name,
            primary_type=e.classification.primary_type.value,
            lifecycle_status=e.lifecycle_status.value,
            evidence_level=e.evidence.evidence_level.value,
            licence=e.licensing.repository_license,
            commercial_use=e.licensing.commercial_use.value,
            installed=e.installed,
            integration_tested=e.evidence.integration_tested,
            adapter_status=e.integration.adapter_status.value,
            hardware=e.hardware.model_dump(mode="json"),
            matched=matched,
            missing_information=missing,
            limitations=limitations,
            warnings=warnings,
            confidence=confidence,
            score=score,
            excluded_reason=exclusion,
        )
