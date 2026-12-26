"""Shared test fixtures/helpers for the catalogue and compatibility suite."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

from video_os.core.manifest import derive_evidence_level

CHECKED = "2026-12-25T23:00:00Z"


def make_manifest(engine_id: str = "test-engine", **overrides: Any) -> dict:
    """Build a valid v1.0 manifest for tests. These are synthetic fixtures, not real projects."""
    licence = overrides.pop("licence", "MIT")
    commercial = overrides.pop("commercial_use", None)
    licence_verified = overrides.pop("licence_verified", True)
    repo_verified = overrides.pop("repository_verified", True)
    docs = overrides.pop("documentation_reviewed", True)
    impl = overrides.pop("implementation_tested", False)
    integration = overrides.pop("integration_tested", False)
    bench = overrides.pop("benchmarked", False)
    lifecycle = overrides.pop("lifecycle_status", "evidence_verified")
    outputs = list(overrides.pop("outputs", ["png"]))
    inputs = list(overrides.pop("inputs", ["script"]))
    capabilities = list(overrides.pop("capabilities", ["rendering"]))
    primary_type = overrides.pop("primary_type", "animation_engine")
    secondary = list(overrides.pop("secondary_types", []))
    gpu_required = overrides.pop("gpu_required", False)
    ram_gb_min = overrides.pop("ram_gb_min", 4.0)
    vram_gb_min = overrides.pop("gpu_vram_gb_min", None)
    storage = overrides.pop("storage_gb_estimate", None)
    alpha_support = overrides.pop("alpha_support", None)
    explicit = overrides.pop("explicit_compatibility", {})
    incompatible_with = list(overrides.pop("incompatible_with", []))
    adapter_status = overrides.pop("adapter_status", "not_started")
    adapter_id = overrides.pop("adapter_id", None)
    production_approved = overrides.pop("production_approved", False)
    available_for_selection = overrides.pop("available_for_selection", False)

    if not licence_verified or licence == "unknown":
        licence = "unknown"
        if commercial is None:
            commercial = "unknown"
        licence_verified = False
        licence_source = None
        licence_verified_at = None
    else:
        if commercial is None:
            commercial = (
                "allowed" if licence in {"MIT", "Apache-2.0", "BSD-2-Clause", "BSD-3-Clause", "ISC"}
                else "restricted" if licence in {"AGPL-3.0", "GPL-3.0", "LGPL-3.0"}
                else "prohibited" if licence == "Proprietary"
                else "unknown"
            )
        licence_source = f"test fixture for {engine_id}"
        licence_verified_at = CHECKED

    flags = {
        "repository_verified": repo_verified,
        "documentation_reviewed": docs,
        "licence_verified": licence_verified,
        "implementation_tested": impl,
        "integration_tested": integration,
        "benchmarked": bench,
    }
    evidence_level = derive_evidence_level(flags).value

    if lifecycle in {"installed", "integration_pending", "integrated", "benchmarked"}:
        if adapter_status == "not_started" and impl:
            adapter_status = "ready"

    data: dict[str, Any] = {
        "schema_version": "1.0",
        "engine_id": engine_id,
        "name": overrides.pop("name", f"Test Engine {engine_id}"),
        "description": overrides.pop("description", "Synthetic unit-test engine fixture; not a real project."),
        "repository": overrides.pop("repository", {
            "url": None, "default_branch": None, "commit": None, "last_checked": None,
            "exists": None, "archived": None, "fork": None, "upstream_url": None,
            "last_push_at": None, "stars": None, "documentation_url": None,
        }),
        "classification": {"primary_type": primary_type, "secondary_types": secondary},
        "lifecycle_status": lifecycle,
        "evidence": {
            **flags,
            "evidence_level": evidence_level,
            "sources": [{"type": "test_run", "url": "tests/", "checked_at": CHECKED,
                         "note": "Synthetic fixture created by tests/helpers.py."}],
        },
        "capabilities": capabilities,
        "inputs": inputs,
        "outputs": outputs,
        "dependencies": overrides.pop("dependencies", []),
        "hardware": {
            "cpu": overrides.pop("cpu", None),
            "ram_gb_min": ram_gb_min,
            "gpu_required": gpu_required,
            "gpu_vram_gb_min": vram_gb_min,
            "storage_gb_estimate": storage,
            "notes": [],
        },
        "audio": overrides.pop("audio", {
            "native_tts": False, "tts_bypassable": True, "external_audio_supported": True,
            "audio_export": [], "notes": [],
        }),
        "licensing": {
            "repository_license": licence,
            "commercial_use": commercial,
            "licence_source": licence_source,
            "licence_verified_at": licence_verified_at,
            "asset_licences_reviewed": False,
            "notes": [],
        },
        "integration": {
            "adapter_status": adapter_status,
            "adapter_id": adapter_id,
            "limitations": overrides.pop("limitations", []),
            "notes": [],
        },
        "benchmarks": overrides.pop("benchmarks", []),
        "notes": overrides.pop("notes", []),
        "installed": False,
        "available_for_selection": available_for_selection,
        "production_approved": production_approved,
        "aliases": [],
        "tags": [],
        "aspect_ratios": [],
        "frame_rates": [],
        "alpha_support": alpha_support,
        "editable_output": None,
        "visual_family": None,
        "supported_styles": [],
        "estimated_cost_usd_per_minute": None,
        "estimated_runtime_minutes": None,
        "explicit_compatibility": explicit,
        "incompatible_with": incompatible_with,
        "adapter": None,
        "spec_path": None,
        "resources_path": None,
    }
    data.update(overrides)
    return data


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()
