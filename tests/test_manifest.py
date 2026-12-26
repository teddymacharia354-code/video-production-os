"""Manifest schema, evidence levels, licences, benchmarks and capability taxonomy tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from tests.helpers import CHECKED, make_manifest
from video_os.core.manifest import (
    BenchmarkRecord,
    CommercialUse,
    EngineManifest,
    EvidenceBlock,
    EvidenceLevel,
    LifecycleStatus,
)
from video_os.core.registry import ManifestValidationError
from video_os.core.taxonomy import CapabilityCatalogue, CapabilityDefinition, UnknownCapabilitiesError


def test_valid_manifest_passes():
    m = EngineManifest(**make_manifest("valid-engine"))
    assert m.schema_version == "1.0"
    assert m.engine_id == "valid-engine"
    assert m.evidence.evidence_level == EvidenceLevel.LICENCE_CONFIRMED
    assert m.installed is False
    assert m.production_approved is False


def test_invalid_identifiers_fail():
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("Bad_ID"))
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("x"))
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("engine with spaces"))
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("ok-engine", schema_version="2.0"))


def test_missing_mandatory_fields_fail():
    data = make_manifest("missing-name")
    data.pop("name")
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    data = make_manifest("missing-classification")
    data.pop("classification")
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    data = make_manifest("empty-name", name="")
    with pytest.raises(ValidationError):
        EngineManifest(**data)


def test_unknown_capability_is_detected_by_registry(container):
    data = make_manifest("unknown-cap-engine", capabilities=["rendering", "totally_made_up_capability"])
    with pytest.raises(ManifestValidationError) as exc:
        container.registry.register(data)
    assert "totally_made_up_capability" in str(exc.value)


def test_new_capabilities_can_be_added_without_code_changes(container):
    cap = CapabilityDefinition(
        capability_id="hologram_projection",
        category="custom",
        description="Projects holograms (test capability).",
    )
    container.taxonomy.add(cap)
    assert container.taxonomy.exists("hologram_projection")
    data = make_manifest("holo-engine", capabilities=["hologram_projection"])
    m = container.registry.register(data)
    assert "hologram_projection" in m.capabilities
    assert container.taxonomy.validate_ids(["hologram_projection", "nope"]) == ["nope"]
    with pytest.raises(UnknownCapabilitiesError):
        container.taxonomy.require_known(["nope"])


def test_capability_catalogue_loads_seed_taxonomy(container):
    cat = container.taxonomy
    assert len(cat.list()) >= 57
    assert cat.exists("2d_character_animation")
    assert cat.exists("camera_zoom")
    assert cat.exists("transparent_video_output")
    assert cat.exists("blender_project_output")
    assert cat.exists("script_input")
    visual = cat.list("visual_creation")
    assert any(c.capability_id == "map_animation" for c in visual)
    editing = cat.list("editing_composition")
    assert any(c.capability_id == "quality_assurance" for c in editing)
    io = cat.list("input_output")
    assert any(c.capability_id == "mp4_output" for c in io)
    with pytest.raises(ValueError):
        CapabilityDefinition(capability_id="Bad-Cap", category="custom", description="x")
    with pytest.raises(KeyError):
        cat.get("does_not_exist")


def test_capability_id_format_and_duplicates():
    assert EngineManifest(**make_manifest("digit-cap", capabilities=["2d_character_animation"])).capabilities == [
        "2d_character_animation"
    ]
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("dup-cap", capabilities=["rendering", "rendering"]))
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("bad-cap", capabilities=["Rendering Capability"]))


def test_unknown_input_output_formats_are_rejected():
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("bad-out", outputs=["mp5"]))
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("bad-in", inputs=["telepathy"]))


def test_null_benchmark_values_are_allowed():
    rec = BenchmarkRecord(engine_id="x", scenario="demo")
    assert rec.render_time_seconds is None
    assert rec.peak_ram_mb is None
    assert rec.vram_mb is None
    assert rec.estimated_cost_usd is None
    assert rec.failure_rate is None
    assert rec.quality_assessment is None
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="demo", render_time_seconds=-1)
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="demo", failure_rate=150)
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="demo", environment="banana")


def test_evidence_levels_are_derived_and_not_conflated():
    # Repository confirmed but licence unknown: must not claim licence_confirmed.
    with pytest.raises(ValidationError):
        EvidenceBlock(
            repository_verified=True, documentation_reviewed=True, licence_verified=False,
            evidence_level=EvidenceLevel.LICENCE_CONFIRMED,
        )
    # Implementation passed without licence verification cannot be installation_tested.
    with pytest.raises(ValidationError):
        EvidenceBlock(
            repository_verified=True, documentation_reviewed=True, licence_verified=False,
            implementation_tested=True, evidence_level=EvidenceLevel.INSTALLATION_TESTED,
        )
    ok = EvidenceBlock(repository_verified=True, evidence_level=EvidenceLevel.REPOSITORY_CONFIRMED)
    assert ok.derived_level() == EvidenceLevel.REPOSITORY_CONFIRMED
    full = EvidenceBlock(
        repository_verified=True, documentation_reviewed=True, licence_verified=True,
        implementation_tested=True, integration_tested=True, benchmarked=True,
        evidence_level=EvidenceLevel.BENCHMARKED,
    )
    assert full.evidence_level == EvidenceLevel.BENCHMARKED


def test_invalid_licence_states_are_rejected():
    # Wrong declared evidence level for licence flag.
    data = make_manifest("bad-ev", licence="MIT", licence_verified=True)
    data["evidence"]["licence_verified"] = False
    data["evidence"]["evidence_level"] = "documentation_confirmed"
    data["licensing"]["licence_verified_at"] = None
    with pytest.raises(ValidationError):
        EngineManifest(**data)  # known licence requires licence_verified=true
    # Unknown licence with commercial use 'allowed' is invalid.
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("unknown-lic-commercial", licence="unknown", commercial_use="allowed",
                                       licence_verified=False))
    # Unknown licence with licence_verified True is invalid.
    data = make_manifest("unknown-verified", licence="MIT", licence_verified=True)
    data["licensing"]["repository_license"] = "unknown"
    data["licensing"]["commercial_use"] = "unknown"
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    # Unrecognised licence string is rejected.
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("bad-lic", licence="TotallyOpenLicense"))
    # Licence verified requires a source and date.
    data = make_manifest("no-source", licence="MIT", licence_verified=True)
    data["licensing"]["licence_source"] = None
    with pytest.raises(ValidationError):
        EngineManifest(**data)


def test_lifecycle_cannot_exceed_evidence():
    data = make_manifest("lc-1", repository_verified=False, documentation_reviewed=False,
                         licence_verified=False, lifecycle_status="evidence_verified")
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    data = make_manifest("lc-2", lifecycle_status="integrated", implementation_tested=True,
                         integration_tested=False)
    data["evidence"]["integration_tested"] = False
    with pytest.raises(ValidationError):
        EngineManifest(**data)


def test_production_approval_requires_installed_available_and_tests():
    data = make_manifest(
        "ready-engine", implementation_tested=True, integration_tested=True,
        lifecycle_status="integrated", adapter_status="installed",
        available_for_selection=True, production_approved=True,
    )
    m = EngineManifest(**data)
    assert m.installed and m.production_approved
    bad = make_manifest(
        "not-ready", implementation_tested=True, integration_tested=True,
        lifecycle_status="integrated", adapter_status="installed",
        available_for_selection=True, production_approved=True,
    )
    bad["evidence"]["integration_tested"] = False
    bad["evidence"]["evidence_level"] = "installation_tested"
    with pytest.raises(ValidationError):
        EngineManifest(**bad)
    bad2 = make_manifest("no-approval-test", lifecycle_status="evidence_verified", production_approved=True)
    with pytest.raises(ValidationError):
        EngineManifest(**bad2)


def test_repository_and_aspect_validation():
    data = make_manifest("bad-url")
    data["repository"]["url"] = "github.com/not-a-url"
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    data = make_manifest("bad-commit")
    data["repository"]["commit"] = "xyz"
    with pytest.raises(ValidationError):
        EngineManifest(**data)
    with pytest.raises(ValidationError):
        EngineManifest(**make_manifest("bad-aspect", aspect_ratios=["16x9"]))
    assert EngineManifest(**make_manifest("good-aspect", aspect_ratios=["16:9", "9:16"])).aspect_ratios


def test_register_never_auto_approves(container):
    data = make_manifest(
        "preapproved", implementation_tested=True, integration_tested=True,
        lifecycle_status="integrated", adapter_status="installed",
        available_for_selection=True, production_approved=True,
    )
    m = container.registry.register(data)
    assert m.production_approved is False
    assert m.evidence.integration_tested is True
    stored = container.registry.get("preapproved")
    assert stored.production_approved is False


def test_registry_lifecycle_transitions_and_evidence(container):
    data = make_manifest("lifecycle-engine")
    container.registry.register(data)
    m = container.registry.update_lifecycle("lifecycle-engine", LifecycleStatus.APPROVED_FOR_TESTING, actor="tester",
                                            note="ok to test")
    assert m.lifecycle_status == LifecycleStatus.APPROVED_FOR_TESTING
    with pytest.raises(Exception):
        container.registry.update_lifecycle("lifecycle-engine", LifecycleStatus.INTEGRATED)  # illegal + no evidence
    container.registry.update_lifecycle("lifecycle-engine", LifecycleStatus.INSTALLATION_PENDING)
    m = container.registry.mark_installed("lifecycle-engine")
    assert m.installed is True and m.production_approved is False
    container.registry.set_available("lifecycle-engine", True)
    # Without integration test evidence approval must fail.
    with pytest.raises(Exception):
        container.registry.approve_production("lifecycle-engine")
    m = container.registry.record_tests("lifecycle-engine", implementation_passed=True, integration_passed=True)
    assert m.evidence.evidence_level == EvidenceLevel.INTEGRATION_TESTED
    m = container.registry.approve_production("lifecycle-engine")
    assert m.production_approved is True
    assert m.lifecycle_status == LifecycleStatus.INTEGRATED


def test_uninstalled_engine_cannot_be_made_available(container):
    container.registry.register(make_manifest("never-installed"))
    with pytest.raises(Exception):
        container.registry.set_available("never-installed", True)
