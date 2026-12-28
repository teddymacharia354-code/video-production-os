"""Agreed-name cross references over the existing engine registry."""

import json

from video_os.core.manifest import EngineType


def upstream_inventory(settings):
    path = settings.seed_dir / "engines" / "upstream_inventory.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def creative_guidance(settings):
    path = settings.seed_dir / "engines" / "creative_guidance.json"
    return json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}


def kind(engine):
    primary = engine.classification.primary_type
    if primary == EngineType.PRODUCTION_SKILL:
        return "skill"
    if primary == EngineType.RENDERING_FRAMEWORK:
        return "framework"
    if primary == EngineType.ORCHESTRATION_ENGINE or engine.engine_id.endswith("-pipeline"):
        return "pipeline"
    return "engine"


def readiness(engine, bindings):
    if engine.engine_id.startswith("mock_"):
        return "mock"
    if engine.production_approved and engine.evidence.integration_tested and engine.engine_id in bindings:
        return "production-verified"
    if engine.evidence.integration_tested:
        return "tested"
    if engine.installed:
        return "installed"
    if engine.evidence.documentation_reviewed:
        return "documented"
    return "discovered"


def inventory_report(registry, settings, bindings=()):
    agreed = json.loads((settings.seed_dir / "engines" / "inventory_reconciliation.json").read_text())
    entries = []
    urls = {}
    inventory = upstream_inventory(settings)
    for engine in registry.list():
        rec = engine.model_dump(mode="json")
        rec["kind"] = kind(engine)
        rec["classification_status"] = readiness(engine, bindings)
        rec["runtime_bound"] = engine.engine_id in bindings and engine.installed
        rec["upstream"] = inventory.get(engine.engine_id)
        rec["original_skills"] = [
            f"{rec['upstream']['url']}/blob/{rec['upstream']['commit']}/{path}"
            for path in rec["upstream"].get("skill_paths", [])
        ] if rec["upstream"] and rec["upstream"].get("commit") else []
        rec["integration_states"] = {
            "discovered": not engine.engine_id.startswith("mock_"),
            "cloned": bool(rec["upstream"] and rec["upstream"]["status"] == "cloned"),
            "documented": engine.evidence.documentation_reviewed,
            "dependencies_resolved_for_binding": rec["runtime_bound"] and engine.evidence.implementation_tested,
            "installed": engine.installed,
            "adapter_implemented": engine.engine_id in bindings and engine.integration.adapter_status.value in {"ready", "installed"},
            "integration_tested": engine.evidence.integration_tested,
            "production_verified": rec["classification_status"] == "production-verified",
        }
        rec["unverified_runtime_requirements"] = [] if rec["runtime_bound"] else engine.dependencies
        evidence_dates = [item.checked_at.isoformat() for item in engine.evidence.sources if item.checked_at]
        if engine.repository.last_checked:
            evidence_dates.append(engine.repository.last_checked.isoformat())
        if engine.licensing.licence_verified_at:
            evidence_dates.append(engine.licensing.licence_verified_at.isoformat())
        rec["last_verified_at"] = max(evidence_dates, default=None)
        entries.append(rec)
        if url := engine.repository.url:
            urls.setdefault(url.rstrip("/").casefold(), []).append(engine.engine_id)
    return {
        "agreed_entries": agreed, "catalogue": entries, "count": len(entries),
        "duplicate_repository_candidates": [ids for ids in urls.values() if len(ids) > 1],
        "upstream_inventory": list(inventory.values()),
    }
