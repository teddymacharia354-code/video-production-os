"""Central Engine Registry.

Stores validated v1.0 manifests and enforces separate evidence, lifecycle and
readiness states. Registration never approves an engine for production.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select

from video_os.config import Settings
from video_os.core.manifest import (
    derive_evidence_level,
    AdapterStatus,
    EngineManifest,
    EngineType,
    EvidenceBlock,
    EvidenceLevel,
    EvidenceSource,
    LifecycleStatus,
)
from video_os.core.schemas import ChannelProfile
from video_os.core.taxonomy import CapabilityCatalogue, UnknownCapabilitiesError
from video_os.db import BenchmarkRow, EngineRow, LifecycleEventRow

__all__ = [
    "EngineRegistry", "RegistryError", "ManifestValidationError", "UnknownCapabilitiesError",
]


class RegistryError(Exception):
    pass


class ManifestValidationError(RegistryError):
    pass


LIFECYCLE_TRANSITIONS: dict[LifecycleStatus, set[LifecycleStatus]] = {
    LifecycleStatus.DISCOVERED: {LifecycleStatus.RESEARCH_PENDING, LifecycleStatus.EVIDENCE_VERIFIED, LifecycleStatus.REJECTED},
    LifecycleStatus.RESEARCH_PENDING: {LifecycleStatus.EVIDENCE_VERIFIED, LifecycleStatus.REJECTED},
    LifecycleStatus.EVIDENCE_VERIFIED: {
        LifecycleStatus.APPROVED_FOR_TESTING, LifecycleStatus.INSTALLATION_PENDING,
        LifecycleStatus.REJECTED, LifecycleStatus.DEPRECATED,
    },
    LifecycleStatus.APPROVED_FOR_TESTING: {LifecycleStatus.INSTALLATION_PENDING, LifecycleStatus.INSTALLED, LifecycleStatus.REJECTED},
    LifecycleStatus.INSTALLATION_PENDING: {LifecycleStatus.INSTALLED, LifecycleStatus.REJECTED},
    LifecycleStatus.INSTALLED: {LifecycleStatus.INTEGRATION_PENDING, LifecycleStatus.REJECTED, LifecycleStatus.DEPRECATED},
    LifecycleStatus.INTEGRATION_PENDING: {LifecycleStatus.INTEGRATED, LifecycleStatus.REJECTED},
    LifecycleStatus.INTEGRATED: {LifecycleStatus.BENCHMARKED, LifecycleStatus.DEPRECATED},
    LifecycleStatus.BENCHMARKED: {LifecycleStatus.DEPRECATED},
    LifecycleStatus.REJECTED: {LifecycleStatus.DISCOVERED, LifecycleStatus.RESEARCH_PENDING},
    LifecycleStatus.DEPRECATED: {LifecycleStatus.RESEARCH_PENDING},
}


class EngineRegistry:
    def __init__(self, session_factory, settings: Settings, taxonomy: Optional[CapabilityCatalogue] = None):
        self._sf = session_factory
        self.settings = settings
        self.taxonomy = taxonomy or CapabilityCatalogue.load(settings)

    # ------------------------------------------------------------------ seeding
    def load_seed(self, include_mock: bool = True, reset: bool = False) -> dict[str, int]:
        """Load the canonical catalogue and (optionally) built-in mock engines.

        Existing rows are kept unless reset=True, so operator state changes survive restarts.
        """
        counts = {"catalogue": 0, "mock": 0, "skipped": 0}
        for section, filename, allow_approved in (
            ("catalogue", "catalogue.json", False),
            ("mock", "mock_engines.json", True),
        ):
            if section == "mock" and not include_mock:
                continue
            path = self.settings.resolve_seed("engines", filename)
            if not path.exists():
                continue
            raw_rows = json.loads(path.read_text(encoding="utf-8"))
            for raw in raw_rows:
                m = self._validate(EngineManifest(**raw))
                counts[section] += 1
                if self._maybe_store(m, source=section, allow_approved=allow_approved, replace=reset):
                    self._seed_manifest_benchmarks(m)
                else:
                    counts["skipped"] += 1
        return counts

    def _seed_manifest_benchmarks(self, m: EngineManifest) -> None:
        if not m.benchmarks:
            return
        with self._sf() as session:
            for rec in m.benchmarks:
                bid = rec.benchmark_id or f"bench_{m.engine_id}_{rec.environment}"
                if session.execute(select(BenchmarkRow).where(BenchmarkRow.benchmark_id == bid)).scalars().first():
                    continue
                data = rec.model_dump(mode="json")
                data["engine_id"] = m.engine_id
                data["benchmark_id"] = bid
                session.add(BenchmarkRow(benchmark_id=bid, engine_id=m.engine_id,
                                         environment=rec.environment, payload=data))
            session.commit()

    def _validate(self, manifest: EngineManifest) -> EngineManifest:
        unknown = self.taxonomy.validate_ids(manifest.capabilities)
        if unknown:
            raise ManifestValidationError(
                f"engine '{manifest.engine_id}' uses unknown capabilities: {sorted(unknown)}. "
                "Add them to the capability catalogue first."
            )
        return manifest

    def _maybe_store(self, manifest: EngineManifest, source: str, allow_approved: bool, replace: bool) -> bool:
        with self._sf() as session:
            existing = session.get(EngineRow, manifest.engine_id)
            if existing is not None and not replace:
                return False
            payload = manifest.as_dict()
            if not allow_approved:
                payload["production_approved"] = False
            if existing is None:
                session.add(EngineRow(engine_id=manifest.engine_id, payload=payload, source=source))
            else:
                existing.payload = payload
                existing.source = source
            session.commit()
            return True

    # ------------------------------------------------------------------ CRUD
    def _to_model(self, row: EngineRow) -> EngineManifest:
        if not self.settings.secure_deployment or not row.engine_id.startswith("mock_"):
            return EngineManifest(**row.payload)
        payload = {**row.payload, "lifecycle_status": "discovered", "installed": False,
                   "available_for_selection": False, "production_approved": False}
        payload["evidence"] = {}
        payload["integration"] = {"limitations": ["Development fixture with no production adapter."]}
        payload["licensing"] = {}
        return EngineManifest(**payload)

    def register(self, manifest: EngineManifest | dict, source: str = "manual",
                 allow_approved: bool = False, replace: bool = False) -> EngineManifest:
        m = manifest if isinstance(manifest, EngineManifest) else EngineManifest(**manifest)
        m = self._validate(m)
        data = m.as_dict()
        if not allow_approved:
            data["production_approved"] = False
            m = self._validate(EngineManifest(**data))
        with self._sf() as session:
            existing = session.get(EngineRow, m.engine_id)
            if existing is not None and not replace:
                raise RegistryError(f"engine '{m.engine_id}' already registered (use replace=True to update)")
            if existing is None:
                session.add(EngineRow(engine_id=m.engine_id, payload=m.as_dict(), source=source))
            else:
                existing.payload = m.as_dict()
                existing.source = source
            session.commit()
        self._seed_manifest_benchmarks(m)
        return m

    def get(self, engine_id: str) -> EngineManifest:
        with self._sf() as session:
            row = session.get(EngineRow, engine_id)
            if row is None:
                raise RegistryError(f"unknown engine '{engine_id}'")
            return self._to_model(row)

    def exists(self, engine_id: str) -> bool:
        with self._sf() as session:
            return session.get(EngineRow, engine_id) is not None

    def list(
        self,
        *,
        lifecycle: Optional[LifecycleStatus] = None,
        primary_type: Optional[EngineType] = None,
        capability: Optional[str] = None,
        evidence_level: Optional[EvidenceLevel] = None,
        licence: Optional[str] = None,
        production_approved: Optional[bool] = None,
        installed: Optional[bool] = None,
        search: Optional[str] = None,
    ) -> list[EngineManifest]:
        with self._sf() as session:
            rows = session.execute(select(EngineRow).order_by(EngineRow.engine_id)).scalars().all()
            out = [self._to_model(r) for r in rows]
        if lifecycle is not None:
            out = [e for e in out if e.lifecycle_status == lifecycle]
        if primary_type is not None:
            out = [e for e in out if e.classification.primary_type == primary_type]
        if capability is not None:
            out = [e for e in out if capability in e.capabilities]
        if evidence_level is not None:
            out = [e for e in out if e.evidence.evidence_level == evidence_level]
        if licence is not None:
            out = [e for e in out if e.licensing.repository_license == licence]
        if production_approved is not None:
            out = [e for e in out if e.production_approved == production_approved]
        if installed is not None:
            out = [e for e in out if e.installed == installed]
        if search:
            q = search.strip().lower()
            out = [
                e for e in out
                if q in e.engine_id.lower() or q in e.name.lower() or q in e.description.lower()
                or any(q in c for c in e.capabilities) or any(q in a.lower() for a in e.aliases)
            ]
        return out

    def _save(self, manifest: EngineManifest) -> EngineManifest:
        m = self._validate(manifest)
        with self._sf() as session:
            row = session.get(EngineRow, m.engine_id)
            if row is None:
                raise RegistryError(f"unknown engine '{m.engine_id}'")
            row.payload = m.as_dict()
            session.commit()
        return m

    def _event(self, engine_id: str, from_status: Optional[str], to_status: str, actor: str, note: str) -> None:
        with self._sf() as session:
            session.add(LifecycleEventRow(engine_id=engine_id, from_status=from_status,
                                          to_status=to_status, actor=actor, note=note))
            session.commit()

    # ------------------------------------------------------------------ lifecycle / evidence
    def update_lifecycle(self, engine_id: str, new_status: LifecycleStatus | str,
                         actor: str = "user", note: str = "") -> EngineManifest:
        target = LifecycleStatus(new_status) if not isinstance(new_status, LifecycleStatus) else new_status
        m = self.get(engine_id)
        current = m.lifecycle_status
        if target == current:
            return m
        if target not in LIFECYCLE_TRANSITIONS.get(current, set()):
            raise RegistryError(
                f"illegal lifecycle transition for '{engine_id}': {current.value} -> {target.value}"
            )
        data = m.model_dump(mode="python")
        data["lifecycle_status"] = target
        if target in {LifecycleStatus.INSTALLED, LifecycleStatus.INTEGRATION_PENDING,
                      LifecycleStatus.INTEGRATED, LifecycleStatus.BENCHMARKED}:
            data["installed"] = True
        try:
            updated = EngineManifest(**data)
        except ValueError as exc:
            raise ManifestValidationError(str(exc)) from exc
        self._save(updated)
        self._event(engine_id, current.value, target.value, actor, note)
        return updated

    def update_evidence(self, engine_id: str, *, repository_verified: Optional[bool] = None,
                        documentation_reviewed: Optional[bool] = None,
                        licence_verified: Optional[bool] = None,
                        implementation_tested: Optional[bool] = None,
                        integration_tested: Optional[bool] = None,
                        benchmarked: Optional[bool] = None,
                        source: Optional[EvidenceSource] = None,
                        actor: str = "user") -> EngineManifest:
        """Update tracked evidence flags and derive the evidence level. Never upgrades lifecycle."""
        m = self.get(engine_id)
        ev = m.evidence.model_dump(mode="python")
        for key, value in (
            ("repository_verified", repository_verified),
            ("documentation_reviewed", documentation_reviewed),
            ("licence_verified", licence_verified),
            ("implementation_tested", implementation_tested),
            ("integration_tested", integration_tested),
            ("benchmarked", benchmarked),
        ):
            if value is not None:
                ev[key] = value
        if source is not None:
            ev["sources"] = list(ev.get("sources", [])) + [source.model_dump(mode="python")]
        new_ev = EvidenceBlock(**{**ev, "evidence_level": "unverified"})
        ev["evidence_level"] = new_ev.derived_level().value
        data = m.model_dump(mode="python")
        data["evidence"] = ev
        try:
            updated = EngineManifest(**data)
        except ValueError as exc:
            raise ManifestValidationError(str(exc)) from exc
        self._save(updated)
        self._event(engine_id, updated.lifecycle_status.value, updated.lifecycle_status.value, actor,
                    "evidence updated")
        return updated

    # ------------------------------------------------------------------ readiness transitions
    def mark_installed(self, engine_id: str, actor: str = "user",
                       adapter_status: AdapterStatus = AdapterStatus.READY) -> EngineManifest:
        m = self.get(engine_id)
        data = m.model_dump(mode="python")
        data["lifecycle_status"] = LifecycleStatus.INSTALLED
        data["installed"] = True
        data["integration"] = {**data["integration"], "adapter_status": adapter_status}
        if data["evidence"]["implementation_tested"] is False:
            # Installing is not testing. Evidence level stays derived from existing flags.
            pass
        updated = EngineManifest(**data)
        self._save(updated)
        self._event(engine_id, m.lifecycle_status.value, LifecycleStatus.INSTALLED.value, actor, "marked installed")
        return updated

    def set_available(self, engine_id: str, available: bool, actor: str = "user") -> EngineManifest:
        m = self.get(engine_id)
        if available and not m.installed:
            raise RegistryError(f"engine '{engine_id}' must be installed before it can be available for selection")
        data = m.model_dump(mode="python")
        data["available_for_selection"] = available
        if not available:
            data["production_approved"] = False
        updated = EngineManifest(**data)
        self._save(updated)
        return updated

    def record_tests(self, engine_id: str, implementation_passed: bool,
                     integration_passed: Optional[bool] = None, actor: str = "system") -> EngineManifest:
        m = self.get(engine_id)
        ev = m.evidence.model_dump(mode="python")
        ev["implementation_tested"] = implementation_passed
        if integration_passed is not None:
            ev["integration_tested"] = integration_passed
        if not implementation_passed:
            ev["integration_tested"] = False
        ev["evidence_level"] = derive_evidence_level({
            k: bool(ev.get(k, False)) for k in (
                "repository_verified", "documentation_reviewed", "licence_verified",
                "implementation_tested", "integration_tested", "benchmarked",
            )
        }).value
        data = m.model_dump(mode="python")
        data["evidence"] = ev
        if not implementation_passed:
            data["production_approved"] = False
        if implementation_passed and integration_passed and m.installed and m.lifecycle_status in {
            LifecycleStatus.INSTALLED, LifecycleStatus.INTEGRATION_PENDING
        }:
            data["lifecycle_status"] = LifecycleStatus.INTEGRATION_PENDING
        updated = EngineManifest(**data)
        self._save(updated)
        return updated

    def approve_production(self, engine_id: str, actor: str = "user") -> EngineManifest:
        if self.settings.secure_deployment and engine_id.startswith("mock_"):
            raise RegistryError("Mock fixtures cannot be promoted in a secure deployment.")
        m = self.get(engine_id)
        if not m.installed:
            raise RegistryError(f"engine '{engine_id}' is not installed")
        if not m.available_for_selection:
            raise RegistryError(f"engine '{engine_id}' is not available for selection")
        if not m.evidence.integration_tested:
            raise RegistryError(f"engine '{engine_id}' has not passed an integration test")
        data = m.model_dump(mode="python")
        data["production_approved"] = True
        if data["lifecycle_status"] in {LifecycleStatus.INSTALLED, LifecycleStatus.INTEGRATION_PENDING}:
            data["lifecycle_status"] = LifecycleStatus.INTEGRATED
        updated = EngineManifest(**data)
        self._save(updated)
        self._event(engine_id, m.lifecycle_status.value, updated.lifecycle_status.value, actor,
                    "production approval granted")
        return updated

    def revoke_production(self, engine_id: str, actor: str = "user") -> EngineManifest:
        m = self.get(engine_id)
        data = m.model_dump(mode="python")
        data["production_approved"] = False
        updated = EngineManifest(**data)
        self._save(updated)
        self._event(engine_id, m.lifecycle_status.value, updated.lifecycle_status.value, actor,
                    "production approval revoked")
        return updated

    # ------------------------------------------------------------------ selection helpers
    def selectable_for_channel(self, channel: ChannelProfile) -> list[EngineManifest]:
        out = []
        for e in self.list(production_approved=True, installed=True):
            if not e.available_for_selection:
                continue
            if e.engine_id in channel.disallowed_engines:
                continue
            if channel.approved_engines is not None and e.engine_id not in channel.approved_engines:
                continue
            if e.visual_family and e.visual_family in channel.disallowed_styles:
                continue
            out.append(e)
        return out

    def exclude_reason(self, engine: EngineManifest, channel: ChannelProfile) -> Optional[str]:
        if engine.engine_id in channel.disallowed_engines:
            return "disallowed by channel"
        if channel.approved_engines is not None and engine.engine_id not in channel.approved_engines:
            return "not in channel approved engine list"
        if not engine.installed:
            return "not installed"
        if not engine.available_for_selection:
            return "not available for selection"
        if not engine.production_approved:
            return "not production-approved"
        if engine.visual_family and engine.visual_family in channel.disallowed_styles:
            return f"visual family '{engine.visual_family}' is disallowed by channel"
        return None

    def compact_catalogue(self) -> list[dict]:
        return [e.level1_compact() for e in self.list()]

    # ------------------------------------------------------------------ evidence / licence views
    def evidence_summary(self, engine_id: str) -> dict:
        m = self.get(engine_id)
        return {
            "engine_id": engine_id,
            "lifecycle_status": m.lifecycle_status.value,
            "evidence_level": m.evidence.evidence_level.value,
            "flags": {
                "repository_verified": m.evidence.repository_verified,
                "documentation_reviewed": m.evidence.documentation_reviewed,
                "licence_verified": m.evidence.licence_verified,
                "implementation_tested": m.evidence.implementation_tested,
                "integration_tested": m.evidence.integration_tested,
                "benchmarked": m.evidence.benchmarked,
            },
            "repository": m.repository.model_dump(mode="json"),
            "licensing": m.licensing.model_dump(mode="json"),
            "sources": [s.model_dump(mode="json") for s in m.evidence.sources],
            "readiness": {
                "installed": m.installed,
                "available_for_selection": m.available_for_selection,
                "production_approved": m.production_approved,
                "adapter_status": m.integration.adapter_status.value,
                "adapter_id": m.integration.adapter_id,
            },
        }
