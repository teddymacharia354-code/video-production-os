"""Directional, rule-based, evidence-aware compatibility service.

Compatibility answers: "can output from `source` feed input to `target`?"
Rules consider declared output/input formats, registered adapters, evidence level,
licence restrictions and optional production requirements (commercial use, alpha).
It is never inferred from a shared language or from using FFmpeg.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from pydantic import BaseModel, Field
from sqlalchemy import select

from video_os.core import formats as fmt
from video_os.core.adapters import AdapterDefinition, AdapterRegistry
from video_os.core.manifest import (
    CommercialUse,
    CompatibilityLevel,
    EngineManifest,
)
from video_os.db import CompatibilityTestRow


class CompatibilityContext(BaseModel):
    commercial_use: bool = True
    require_alpha: bool = False


class CompatibilityResult(BaseModel):
    source_engine_id: str
    target_engine_id: str
    compatibility: CompatibilityLevel
    raw_format_compatibility: CompatibilityLevel
    reason: str
    required_adapter: Optional[str] = None
    evidence_level: str = "unverified"          # unverified | repository_only | documented | tested
    test_status: str = "not_tested"             # not_tested | passed | failed
    limitations: list[str] = Field(default_factory=list)
    checked_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class _Transfer:
    def __init__(self, level: CompatibilityLevel, reason: str, required_adapter: Optional[str] = None,
                 limitations: Optional[list[str]] = None, via_direct: bool = False):
        self.level = level
        self.reason = reason
        self.required_adapter = required_adapter
        self.limitations = limitations or []
        self.via_direct = via_direct


def _describe_pair(source_name: str, target_name: str) -> str:
    return f"{source_name} -> {target_name}"


def analyse_transfer(
    source_outputs: list[str],
    target_inputs: list[str],
    adapters: list[AdapterDefinition],
    source_name: str = "source",
    target_name: str = "target",
) -> _Transfer:
    """Format/adapter part of compatibility. Directional: source outputs -> target inputs."""
    if not source_outputs or not target_inputs:
        missing = []
        if not source_outputs:
            missing.append(f"{source_name} declares no outputs")
        if not target_inputs:
            missing.append(f"{target_name} declares no inputs")
        return _Transfer(
            CompatibilityLevel.UNKNOWN,
            "I/O not documented: " + "; ".join(missing),
            limitations=["Declare inputs/outputs with evidence before relying on this pair."],
        )

    direct_pairs = [
        (out, inp) for out in source_outputs for inp in target_inputs if fmt.is_direct(out, inp)
    ]
    if direct_pairs:
        described = ", ".join(f"{o} -> {i}" for o, i in direct_pairs[:4])
        return _Transfer(
            CompatibilityLevel.DIRECT,
            f"Direct acceptance: {described} ({_describe_pair(source_name, target_name)})",
            via_direct=True,
        )

    available: list[AdapterDefinition] = []
    unavailable: list[AdapterDefinition] = []
    for adapter in adapters:
        out_match = set(adapter.from_formats) & set(source_outputs)
        in_match = set(adapter.accepts_as) & set(target_inputs)
        if out_match and in_match:
            (available if adapter.status == "available" else unavailable).append(adapter)

    if available:
        # Prefer deterministic conversions over bridges; keep the adapter id that provides the path.
        available.sort(key=lambda a: (0 if a.kind == "conversion" else 1, a.adapter_id))
        chosen = available[0]
        level = (
            CompatibilityLevel.CONVERSION_REQUIRED if chosen.kind == "conversion"
            else CompatibilityLevel.ADAPTER_REQUIRED
        )
        return _Transfer(
            level,
            f"No direct format match. Adapter '{chosen.adapter_id}' ({chosen.kind}) is available to bridge "
            f"{source_name} outputs [{', '.join(source_outputs)}] to {target_name} inputs [{', '.join(target_inputs)}].",
            required_adapter=chosen.adapter_id,
        )

    if unavailable:
        unavailable.sort(key=lambda a: (0 if a.status == "planned" else 1, a.adapter_id))
        chosen = unavailable[0]
        return _Transfer(
            CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED,
            f"No direct format match. Adapter '{chosen.adapter_id}' is {chosen.status}; "
            f"custom integration is required to bridge {source_name} to {target_name}.",
            required_adapter=chosen.adapter_id,
            limitations=[f"Adapter '{chosen.adapter_id}' status: {chosen.status}."],
        )

    return _Transfer(
        CompatibilityLevel.INCOMPATIBLE,
        f"No compatible path from {source_name} outputs [{', '.join(source_outputs)}] "
        f"to {target_name} inputs [{', '.join(target_inputs)}]: no direct acceptance and no registered adapter.",
    )


class CompatibilityService:
    def __init__(self, adapters: AdapterRegistry, session_factory=None):
        self.adapters = adapters
        self._sf = session_factory

    # ------------------------------------------------------------------ engine pair
    def evaluate(
        self,
        source: EngineManifest,
        target: EngineManifest,
        context: Optional[CompatibilityContext] = None,
    ) -> CompatibilityResult:
        ctx = context or CompatibilityContext()
        limitations: list[str] = []

        licence = self._licence_check(source, target, ctx, limitations)
        if licence is not None and licence[0] == CompatibilityLevel.INCOMPATIBLE:
            return CompatibilityResult(
                source_engine_id=source.engine_id,
                target_engine_id=target.engine_id,
                compatibility=CompatibilityLevel.INCOMPATIBLE,
                raw_format_compatibility=CompatibilityLevel.INCOMPATIBLE,
                reason=licence[1],
                limitations=limitations,
                evidence_level=self._evidence_label(source, target),
                test_status=self._test_status(source.engine_id, target.engine_id),
            )

        transfer = self._engine_transfer(source, target)
        raw_level = transfer.level
        level = raw_level
        reasons = [transfer.reason]
        required_adapter = transfer.required_adapter
        limitations.extend(transfer.limitations)

        # A declaration may describe a restriction, but cannot establish direct format acceptance.
        declared = source.explicit_compatibility.get(target.engine_id) or target.explicit_compatibility.get(source.engine_id)
        if declared is not None:
            if declared == CompatibilityLevel.DIRECT and raw_level != CompatibilityLevel.DIRECT:
                limitations.append("A direct declaration conflicts with the computed format path")
            else:
                level = declared
                reasons.append(f"explicit compatibility declared: {declared.value}")

        if target.engine_id in source.incompatible_with or source.engine_id in target.incompatible_with:
            level = CompatibilityLevel.INCOMPATIBLE
            reasons.append("an engine explicitly declares this pair incompatible")

        # Production requirement: alpha/transparency.
        if ctx.require_alpha and level != CompatibilityLevel.INCOMPATIBLE:
            alpha = source.alpha_support is True or "transparent_video" in source.outputs
            if not alpha:
                level = CompatibilityLevel.INCOMPATIBLE
                reasons.append(f"{source.engine_id} provides no verified alpha/transparent output")

        # Evidence: declared I/O is not trusted unless the repository was reviewed or verified.
        source_ev = source.evidence.repository_verified or source.evidence.documentation_reviewed
        target_ev = target.evidence.repository_verified or target.evidence.documentation_reviewed
        if level != CompatibilityLevel.INCOMPATIBLE and not (source_ev and target_ev):
            level = CompatibilityLevel.UNKNOWN
            reasons.append("evidence for one or both engines is unverified; I/O is not confirmed")

        # Licence uncertainty downgrades the result in commercial mode.
        if licence is not None and licence[0] == CompatibilityLevel.UNKNOWN and level != CompatibilityLevel.INCOMPATIBLE:
            level = CompatibilityLevel.UNKNOWN
            reasons.append(licence[1])

        test_status = self._test_status(source.engine_id, target.engine_id)
        if test_status == "passed" and level not in {CompatibilityLevel.INCOMPATIBLE, CompatibilityLevel.UNKNOWN}:
            limitations.append("pair passed an integration test (direction-specific)")
        return CompatibilityResult(
            source_engine_id=source.engine_id,
            target_engine_id=target.engine_id,
            compatibility=level,
            raw_format_compatibility=raw_level,
            reason="; ".join(r for r in reasons if r),
            required_adapter=required_adapter,
            evidence_level=self._evidence_label(source, target),
            test_status=test_status,
            limitations=limitations,
        )

    def _engine_transfer(self, source: EngineManifest, target: EngineManifest) -> _Transfer:
        return analyse_transfer(
            source.outputs, target.inputs, self.adapters.list(),
            source_name=source.engine_id, target_name=target.engine_id,
        )

    @staticmethod
    def _licence_check(
        source: EngineManifest, target: EngineManifest, ctx: CompatibilityContext, limitations: list[str]
    ) -> Optional[tuple[CompatibilityLevel, str]]:
        if not ctx.commercial_use:
            return None
        for e in (source, target):
            cu = e.licensing.commercial_use
            if cu == CommercialUse.PROHIBITED:
                return (
                    CompatibilityLevel.INCOMPATIBLE,
                    f"{e.engine_id} licence ({e.licensing.repository_license}) prohibits commercial use",
                )
            if cu == CommercialUse.RESTRICTED:
                limitations.append(
                    f"{e.engine_id} licence ({e.licensing.repository_license}) has commercial-use conditions; "
                    "legal review is required"
                )
        unknown = [
            e.engine_id for e in (source, target)
            if e.licensing.commercial_use == CommercialUse.UNKNOWN or e.licensing.repository_license == "unknown"
        ]
        if unknown:
            return (
                CompatibilityLevel.UNKNOWN,
                f"licence not verified for commercial use: {', '.join(unknown)}",
            )
        return None

    @staticmethod
    def _evidence_label(source: EngineManifest, target: EngineManifest) -> str:
        both_docs = source.evidence.documentation_reviewed and target.evidence.documentation_reviewed
        both_repo = source.evidence.repository_verified and target.evidence.repository_verified
        if both_docs:
            return "documented"
        if both_repo:
            return "repository_only"
        return "unverified"

    def _test_status(self, source_id: str, target_id: str) -> str:
        if self._sf is None:
            return "not_tested"
        with self._sf() as session:
            row = session.execute(
                select(CompatibilityTestRow)
                .where(CompatibilityTestRow.source_engine_id == source_id,
                       CompatibilityTestRow.target_engine_id == target_id)
                .order_by(CompatibilityTestRow.id.desc())
            ).scalars().first()
            return "not_tested" if row is None else ("passed" if row.passed else "failed")

    def record_test(self, source_engine_id: str, target_engine_id: str, passed: bool,
                    environment: str = "local", notes: str = "") -> None:
        if self._sf is None:
            raise RuntimeError("no database configured for compatibility test records")
        with self._sf() as session:
            session.add(CompatibilityTestRow(
                source_engine_id=source_engine_id, target_engine_id=target_engine_id,
                passed=passed, environment=environment, notes=notes,
            ))
            session.commit()

    # ------------------------------------------------------------------ format bridge (for recipes/services)
    def bridge_formats(
        self,
        source_outputs: list[str],
        target_inputs: list[str],
        source_name: str = "stage",
        target_name: str = "next_stage",
    ) -> _Transfer:
        return analyse_transfer(source_outputs, target_inputs, self.adapters.list(),
                                source_name=source_name, target_name=target_name)

    # ------------------------------------------------------------------ matrix / report
    def matrix(self, engines: list[EngineManifest], context: Optional[CompatibilityContext] = None) -> list[CompatibilityResult]:
        out: list[CompatibilityResult] = []
        for a in engines:
            for b in engines:
                if a.engine_id == b.engine_id:
                    continue
                out.append(self.evaluate(a, b, context))
        return out

    def report_for(self, engine_id: str, engines: list[EngineManifest],
                   context: Optional[CompatibilityContext] = None) -> dict[str, Any]:
        by_id = {e.engine_id: e for e in engines}
        if engine_id not in by_id:
            raise KeyError(f"unknown engine '{engine_id}'")
        outgoing = [self.evaluate(by_id[engine_id], e, context).model_dump(mode="json")
                    for e in engines if e.engine_id != engine_id]
        incoming = [self.evaluate(e, by_id[engine_id], context).model_dump(mode="json")
                    for e in engines if e.engine_id != engine_id]
        return {
            "engine_id": engine_id,
            "legend": {
                "direct": "output format is accepted by the target without changes",
                "adapter_required": "a registered bridge adapter is available",
                "conversion_required": "a registered conversion adapter is available",
                "custom_integration_required": "no available adapter; custom code is needed",
                "incompatible": "no compatible path, or blocked by licence/alpha rules",
                "unknown": "I/O or licence evidence is not confirmed",
            },
            "outgoing": outgoing,
            "incoming": incoming,
        }
