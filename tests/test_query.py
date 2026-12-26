"""Constraint-based engine discovery tests (unknown info lowers confidence)."""

from __future__ import annotations

from tests.helpers import make_manifest


def test_query_by_capability_returns_ranked_candidates(container):
    out = container.query.search({"capabilities_all": ["map_animation"]})
    assert out["count"] == 1
    cand = out["candidates"][0]
    assert cand["engine_id"] == "map-shorts"
    assert "map_animation" in cand["matched"]
    assert 0.0 <= cand["confidence"] <= 1.0
    assert "third-party asset licences not reviewed" in cand["missing_information"]
    assert cand["installed"] is False
    assert cand["evidence_level"] in {"licence_confirmed", "documentation_confirmed"}

    # Ranking is deterministic and ordered by score (descending).
    multi = container.query.search({"capabilities_any": ["2d_character_animation", "stickman_animation"]})
    scores = [c["score"] for c in multi["candidates"]]
    assert scores == sorted(scores, reverse=True)
    assert multi["count"] >= 3


def test_cpu_only_excludes_gpu_engines_and_flags_unknown(container):
    out = container.query.search({"cpu_only": True})
    ids = [c["engine_id"] for c in out["candidates"]]
    assert "mock_blender_cinematic" not in ids
    assert "mock_wan_video" not in ids
    assert "mock_stickman" in ids

    # Catalogue engines with undocumented GPU requirement are included but flagged, not assumed.
    by_id = {c["engine_id"]: c for c in out["candidates"]}
    manim = by_id["manim-skill"]
    assert "GPU requirement not documented" in manim["missing_information"]
    assert manim["confidence"] < 1.0

    # A fully evidenced CPU engine ranks with higher confidence than an undocumented one.
    container.registry.register(make_manifest(
        "known-cpu-engine", outputs=["mp4"], inputs=["script"], capabilities=["map_animation"],
        gpu_required=False, ram_gb_min=2, implementation_tested=True, integration_tested=True,
        lifecycle_status="integrated", adapter_status="installed",
    ))
    out2 = container.query.search({"cpu_only": True, "capabilities_all": ["map_animation"]})
    ids2 = [c["engine_id"] for c in out2["candidates"]]
    assert ids2 == ["known-cpu-engine", "map-shorts"]
    known, map_short = out2["candidates"]
    assert known["confidence"] > map_short["confidence"]
    assert known["integration_tested"] is True
    assert known["installed"] is True


def test_gpu_and_ram_constraints(container):
    gpu = container.query.search({"gpu_required": True, "capabilities_any": ["video_generation", "3d_character_animation"]})
    ids = [c["engine_id"] for c in gpu["candidates"]]
    assert "mock_blender_cinematic" in ids
    assert "mock_stickman" not in ids
    limited = container.query.search({"max_ram_gb_min": 2.0})
    limited_ids = [c["engine_id"] for c in limited["candidates"]]
    assert "mock_blender_cinematic" not in limited_ids
    assert "mock_html_explainer" in limited_ids  # declared 2 GB


def test_io_and_type_filters(container):
    accepts_image = container.query.search({"accepts_any_inputs": ["image"], "outputs_any": ["mp4"]})
    ids = [c["engine_id"] for c in accepts_image["candidates"]]
    assert "mock_wan_video" in ids  # accepts image, outputs mp4
    assert "lumreels" not in ids    # accepts script/video/audio, not image
    explainers = container.query.search({"primary_types": ["explainer_engine"]})
    assert all(c["primary_type"] == "explainer_engine" for c in explainers["candidates"])
    assert any(c["engine_id"] == "manim-skill" for c in explainers["candidates"])
    text = container.query.search({"text": "manim"})
    assert "manim-skill" in [c["engine_id"] for c in text["candidates"]]


def test_commercial_use_and_verified_licence_filters(container):
    container.registry.register(make_manifest(
        "proprietary-video", outputs=["mp4"], inputs=["script"], capabilities=["rendering"],
        licence="Proprietary", commercial_use="prohibited",
    ))
    all_ids = [c["engine_id"] for c in container.query.search({"capabilities_all": ["rendering"]})["candidates"]]
    assert "proprietary-video" not in all_ids
    personal = container.query.search({"capabilities_all": ["rendering"], "commercial_use_ok": False})
    assert "proprietary-video" in [c["engine_id"] for c in personal["candidates"]]

    verified = container.query.search({"require_verified_licence": True})
    assert "remotion-skills" not in [c["engine_id"] for c in verified["candidates"]]
    agpl = {c["engine_id"]: c for c in container.query.search({"capabilities_any": ["scene_composition"]})["candidates"]}
    assert "openmontage" in agpl
    assert any("legal review" in lim for lim in agpl["openmontage"]["limitations"])


def test_installed_and_tested_filters(container):
    installed = container.query.search({"installed_only": True})
    assert all(c["installed"] for c in installed["candidates"])
    assert all(c["engine_id"].startswith("mock_") for c in installed["candidates"])
    integrated = container.query.search({"integration_tested_only": True, "include_mock": False})
    assert integrated["count"] == 0
