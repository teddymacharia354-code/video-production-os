"""Directional, rule-based, evidence-aware compatibility tests."""

from __future__ import annotations

import pytest

from tests.helpers import make_manifest
from video_os.core.compatibility import CompatibilityContext
from video_os.core.manifest import CompatibilityLevel, EngineManifest


def _register(container, engine_id: str, **overrides) -> EngineManifest:
    return container.registry.register(make_manifest(engine_id, **overrides))


def test_direct_compatibility_and_directionality(container):
    story = container.registry.get("story-to-handdrawn-video")
    hyper = container.registry.get("hyperframes")

    forward = container.compatibility.evaluate(story, hyper)
    assert forward.compatibility == CompatibilityLevel.DIRECT
    assert forward.source_engine_id == "story-to-handdrawn-video"
    assert forward.target_engine_id == "hyperframes"
    assert "Direct acceptance" in forward.reason

    reverse = container.compatibility.evaluate(hyper, story)
    assert reverse.compatibility == CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED
    assert reverse.compatibility != forward.compatibility
    assert reverse.required_adapter == "ffmpeg-frame-extractor"
    assert reverse.evidence_level == "documented"
    assert reverse.test_status == "not_tested"


def test_adapter_compatibility_and_availability_changes(container):
    whatif = container.registry.get("what-if-animation")
    explainer = container.registry.get("explainer-video")

    # what-if outputs svg/mp4; explainer accepts script only: mock-media-encoder bridges svg -> script? no:
    # what-if outputs [mp4, svg], explainer inputs [script]. Check actual result and adapter usage.
    r = container.compatibility.evaluate(whatif, explainer)
    # There is no direct path (mp4/svg -> script). mock-media-encoder converts svg -> script (available).
    assert r.compatibility == CompatibilityLevel.CONVERSION_REQUIRED
    assert r.required_adapter == "mock-media-encoder"

    # Direction is different: explainer outputs mp4, what-if inputs script only.
    rev = container.compatibility.evaluate(explainer, whatif)
    assert rev.compatibility == CompatibilityLevel.INCOMPATIBLE


def test_compatibility_changes_when_adapter_availability_changes(container):
    # webgl -> image has no direct path and no available adapter: only the planned bridge covers it.
    src = _register(container, "webgl-source", outputs=["webgl"], inputs=["script"], capabilities=["rendering"])
    tgt = _register(container, "image-target", outputs=["mp4"], inputs=["image"], capabilities=["image_input"])

    r1 = container.compatibility.evaluate(src, tgt)
    assert r1.compatibility == CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED
    assert r1.required_adapter == "scene-ir-bridge"

    # Make the planned bridge available: compatibility improves deterministically to adapter_required.
    container.adapters.set_status("scene-ir-bridge", "available")
    r2 = container.compatibility.evaluate(src, tgt)
    assert r2.compatibility == CompatibilityLevel.ADAPTER_REQUIRED
    assert r2.required_adapter == "scene-ir-bridge"

    # A conversion adapter is preferred over a bridge when both are available.
    container.adapters.register({
        "adapter_id": "test-webgl-converter", "name": "Test WebGL converter", "kind": "conversion",
        "from_formats": ["webgl"], "accepts_as": ["image"], "status": "available",
    })
    r3 = container.compatibility.evaluate(src, tgt)
    assert r3.compatibility == CompatibilityLevel.CONVERSION_REQUIRED
    assert r3.required_adapter == "test-webgl-converter"

    # Remove the conversion path again: back to the bridge adapter.
    container.adapters.set_status("test-webgl-converter", "unavailable")
    r4 = container.compatibility.evaluate(src, tgt)
    assert r4.compatibility == CompatibilityLevel.ADAPTER_REQUIRED
    assert r4.required_adapter == "scene-ir-bridge"

    # Disable the bridge too: falls back to custom integration.
    container.adapters.set_status("scene-ir-bridge", "unavailable")
    r5 = container.compatibility.evaluate(src, tgt)
    assert r5.compatibility == CompatibilityLevel.CUSTOM_INTEGRATION_REQUIRED


def test_unsupported_formats_are_incompatible(container):
    webgl_src = _register(container, "webgl-only-src", outputs=["webgl"], inputs=["script"],
                          capabilities=["webgl_output"])
    script_tgt = _register(container, "script-only-tgt", outputs=["mp4"], inputs=["script"],
                           capabilities=["script_input"])
    r = container.compatibility.evaluate(webgl_src, script_tgt)
    assert r.compatibility == CompatibilityLevel.INCOMPATIBLE
    assert "No compatible path" in r.reason


def test_unknown_evidence_is_not_treated_as_confirmed(container):
    unverified_src = _register(
        container, "unverified-src", outputs=["png"], inputs=["script"],
        repository_verified=False, documentation_reviewed=False, licence_verified=False,
        lifecycle_status="discovered",
    )
    tgt = _register(container, "verified-tgt", outputs=["mp4"], inputs=["image"])
    r = container.compatibility.evaluate(unverified_src, tgt)
    assert r.compatibility == CompatibilityLevel.UNKNOWN
    assert r.raw_format_compatibility == CompatibilityLevel.DIRECT
    assert "unverified" in r.reason


def test_unknown_io_is_unknown(container):
    src = _register(container, "no-io-src", outputs=[], inputs=[])
    tgt = _register(container, "some-tgt", outputs=["mp4"], inputs=["image"])
    r = container.compatibility.evaluate(src, tgt)
    assert r.compatibility == CompatibilityLevel.UNKNOWN
    assert "not documented" in r.reason


def test_licence_prohibition_respected(container):
    proprietary = _register(
        container, "proprietary-src", outputs=["png"], inputs=["script"],
        licence="Proprietary", commercial_use="prohibited",
    )
    tgt = _register(container, "target-ok", outputs=["mp4"], inputs=["image"])
    commercial = container.compatibility.evaluate(proprietary, tgt, CompatibilityContext(commercial_use=True))
    assert commercial.compatibility == CompatibilityLevel.INCOMPATIBLE
    assert "prohibits commercial use" in commercial.reason
    personal = container.compatibility.evaluate(proprietary, tgt, CompatibilityContext(commercial_use=False))
    assert personal.compatibility == CompatibilityLevel.DIRECT


def test_unknown_licence_downgrades_commercial_compatibility(container):
    unknown_lic = _register(
        container, "unknown-licence-src", outputs=["png"], inputs=["script"],
        licence="unknown", licence_verified=False,
    )
    tgt = _register(container, "known-licence-tgt", outputs=["mp4"], inputs=["image"])
    r = container.compatibility.evaluate(unknown_lic, tgt, CompatibilityContext(commercial_use=True))
    assert r.compatibility == CompatibilityLevel.UNKNOWN
    assert r.raw_format_compatibility == CompatibilityLevel.DIRECT
    assert "licence not verified" in r.reason
    personal = container.compatibility.evaluate(unknown_lic, tgt, CompatibilityContext(commercial_use=False))
    assert personal.compatibility == CompatibilityLevel.DIRECT


def test_restricted_licence_is_flagged_not_hidden(container):
    openchat = container.registry.get("openchatcut")
    hyper = container.registry.get("hyperframes")
    assert openchat.licensing.repository_license == "AGPL-3.0"
    r = container.compatibility.evaluate(openchat, hyper)
    assert r.compatibility == CompatibilityLevel.DIRECT
    assert any("AGPL-3.0" in x and "legal review" in x for x in r.limitations)


def test_alpha_requirement(container):
    story = container.registry.get("story-to-handdrawn-video")  # outputs mp4/png, alpha not verified
    hyper = container.registry.get("hyperframes")
    r = container.compatibility.evaluate(story, hyper, CompatibilityContext(require_alpha=True))
    assert r.compatibility == CompatibilityLevel.INCOMPATIBLE
    assert "alpha" in r.reason


def test_explicit_compatibility_declaration_and_incompatibility(container):
    a = _register(container, "declared-a", outputs=["wav"], inputs=["script"], capabilities=["wav_output"],
                  explicit_compatibility={"declared-b": "adapter_required"})
    b = _register(container, "declared-b", outputs=["png"], inputs=["image"], capabilities=["image_input"])
    r = container.compatibility.evaluate(a, b)
    assert r.compatibility == CompatibilityLevel.ADAPTER_REQUIRED
    assert "explicit compatibility declared" in r.reason

    c = _register(container, "incompat-c", outputs=["png"], inputs=["script"],
                  incompatible_with=["declared-b"])
    r2 = container.compatibility.evaluate(c, b)
    assert r2.compatibility == CompatibilityLevel.INCOMPATIBLE


def test_compatibility_tests_are_recorded_per_direction(container):
    story = container.registry.get("story-to-handdrawn-video")
    hyper = container.registry.get("hyperframes")
    r = container.compatibility.evaluate(story, hyper)
    assert r.test_status == "not_tested"
    container.compatibility.record_test("story-to-handdrawn-video", "hyperframes", True, notes="mock e2e")
    r2 = container.compatibility.evaluate(story, hyper)
    assert r2.test_status == "passed"
    assert any("integration test" in x for x in r2.limitations)
    rev = container.compatibility.evaluate(hyper, story)
    assert rev.test_status == "not_tested"
    container.compatibility.record_test("story-to-handdrawn-video", "hyperframes", False, notes="regression")
    assert container.compatibility.evaluate(story, hyper).test_status == "failed"


def test_report_for_contains_outgoing_and_incoming(container):
    report = container.compatibility.report_for("hyperframes", container.registry.list())
    assert report["engine_id"] == "hyperframes"
    assert "outgoing" in report and "incoming" in report
    assert any(x["target_engine_id"] == "story-to-handdrawn-video" for x in report["outgoing"])
    assert any(x["source_engine_id"] == "story-to-handdrawn-video" for x in report["incoming"])
    assert report["legend"]["direct"]
    with pytest.raises(KeyError):
        container.compatibility.report_for("no-such-engine", container.registry.list())
