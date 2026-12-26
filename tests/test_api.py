"""API tests: catalogue, detail, capability filtering, compatibility, recipes, evidence, benchmarks."""

from __future__ import annotations

from fastapi.testclient import TestClient

from video_os.api import create_app


def _client(container):
    return TestClient(create_app(container=container))


def test_health_and_meta(container):
    c = _client(container)
    r = c.get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "ok"
    assert body["counts"]["engines"] == 36
    assert body["counts"]["catalogue_engines"] == 27
    assert body["counts"]["recipes"] == 3
    assert body["counts"]["capabilities"] >= 59
    assert body["external_services"]["neo4j"].startswith("not connected")
    assert c.get("/").status_code == 200


def test_catalogue_listing_filters_and_search(container):
    c = _client(container)
    all_engines = c.get("/api/engines").json()
    assert all_engines["count"] == 36
    assert "status_meanings" in all_engines

    catalogue = c.get("/api/engines?include_mock=false").json()
    assert catalogue["count"] == 27
    assert all(not e["is_mock"] for e in catalogue["engines"])
    row = catalogue["engines"][0]
    for key in ("documented", "verified", "licence_verified", "installed", "tested", "integrated",
                "production_approved", "lifecycle_status", "repository_url"):
        assert key in row

    cap = c.get("/api/engines?capability=map_animation").json()
    assert cap["count"] == 1
    assert cap["engines"][0]["engine_id"] == "map-shorts"
    bad_cap = c.get("/api/engines?capability=not_a_capability")
    assert bad_cap.status_code == 422

    ev = c.get("/api/engines?lifecycle=evidence_verified").json()
    assert ev["count"] == 27
    installed = c.get("/api/engines?installed=true").json()
    assert installed["count"] == 9
    tested = c.get("/api/engines?documented=true&tested=true&include_mock=false").json()
    assert tested["count"] == 0
    search = c.get("/api/engines?q=manim").json()
    assert any(e["engine_id"] == "manim-skill" for e in search["engines"])
    licence = c.get("/api/engines?licence=AGPL-3.0").json()
    assert {e["engine_id"] for e in licence["engines"]} == {"openchatcut", "openmontage", "pireel"}
    assert c.get("/api/engines?lifecycle=bogus").status_code == 422


def test_engine_detail_and_evidence(container):
    c = _client(container)
    r = c.get("/api/engines/map-shorts")
    assert r.status_code == 200
    body = r.json()
    e = body["engine"]
    assert e["repository"]["url"] == "https://github.com/ozguryrr-design/map-shorts"
    assert e["evidence"]["evidence_level"] == "licence_confirmed"
    assert body["status_flags"] == {
        "documented": True, "verified": True, "licence_verified": True, "installed": False,
        "tested": False, "integrated": False, "benchmarked": False, "production_approved": False,
    }
    assert body["benchmarks"] == []
    assert any(cap["capability_id"] == "map_animation" for cap in body["capabilities"])
    assert c.get("/api/engines/no-such-engine").status_code == 404
    ev = c.get("/api/engines/remotion-skills/evidence").json()
    assert ev["flags"]["licence_verified"] is False
    assert ev["licensing"]["repository_license"] == "unknown"
    assert ev["readiness"]["installed"] is False


def test_register_engine_api_validation(container):
    c = _client(container)
    from tests.helpers import make_manifest

    payload = make_manifest("api-registered-engine", outputs=["mp4"], inputs=["script"], capabilities=["rendering"])
    r = c.post("/api/engines", json=payload)
    assert r.status_code == 200, r.text
    assert r.json()["engine"]["installed"] is False
    assert c.post("/api/engines", json=payload).status_code == 409
    bad = make_manifest("api-bad-cap", capabilities=["not_a_real_capability"])
    r2 = c.post("/api/engines", json=bad)
    assert r2.status_code == 422
    assert "not_a_real_capability" in r2.text


def test_capability_explorer_api(container):
    c = _client(container)
    data = c.get("/api/capabilities").json()
    assert data["count"] >= 59
    assert "visual_creation" in data["categories"]
    search = c.get("/api/capabilities?q=map").json()
    assert any(x["capability_id"] == "map_animation" for x in search["capabilities"])
    io = c.get("/api/capabilities?category=input_output").json()
    assert io["count"] >= 21
    assert all(x["category"] == "input_output" for x in io["capabilities"])
    usage = {x["capability_id"]: x["engine_count"] for x in data["capabilities"]}
    assert usage["scene_composition"] >= 10


def test_compatibility_lookup_matrix_and_report(container):
    c = _client(container)
    r = c.get("/api/compatibility?source=what-if-animation&target=explainer-video")
    assert r.status_code == 200
    body = r.json()
    assert body["compatibility"] == "conversion_required"
    assert body["required_adapter"] == "mock-media-encoder"
    assert "legend" in body
    rev = c.get("/api/compatibility?source=explainer-video&target=what-if-animation").json()
    assert rev["compatibility"] == "incompatible"
    assert c.get("/api/compatibility?source=what-if-animation").status_code == 422
    assert c.get("/api/compatibility?source=nope&target=hyperframes").status_code == 404

    matrix = c.get("/api/compatibility/matrix?scope=catalogue").json()
    assert matrix["count"] == 27 * 26
    assert len(matrix["cells"]) == 27 * 26
    cells = {(x["source"], x["target"]): x for x in matrix["cells"]}
    assert cells[("story-to-handdrawn-video", "hyperframes")]["compatibility"] == "direct"
    assert cells[("hyperframes", "story-to-handdrawn-video")]["compatibility"] != "direct"
    assert matrix["scope"] == "catalogue"

    personal = c.get("/api/compatibility/matrix?scope=mock&commercial_use=false").json()
    assert personal["count"] == 9 * 8
    full = c.get("/api/compatibility/matrix?scope=mock&fmt=full").json()
    assert len(full["results"]) == 9 * 8

    report = c.get("/api/compatibility/report/hyperframes").json()
    assert len(report["outgoing"]) == 35
    assert len(report["incoming"]) == 35


def test_recipe_endpoints(container):
    c = _client(container)
    lst = c.get("/api/recipes").json()
    assert lst["count"] == 3
    detail = c.get("/api/recipes/illustrated-story-hybrid").json()
    assert detail["validation"]["valid"] is True
    assert detail["audio_plans"]["default"]["use_tts"] is True
    assert detail["audio_plans"]["external_narration"]["use_tts"] is False
    assert detail["audio_plans"]["external_narration"]["use_external_narration"] is True
    assert detail["audio_plans"]["default"]["captions_enabled"] is False
    assert detail["audio_plans"]["captions_requested"]["captions_enabled"] is True
    assert c.get("/api/recipes/unknown-recipe").status_code == 404

    plan = c.get("/api/recipes/illustrated-story-hybrid/audio-plan?supplied_narration=true").json()
    assert plan["use_tts"] is False and plan["use_external_narration"] is True
    caps = c.get("/api/recipes/explainer-data-hybrid/audio-plan?captions_requested=true").json()
    assert caps["captions_enabled"] is True
    assert caps["use_tts"] is False

    # Validate endpoint: valid and invalid recipes.
    good = {
        "recipe_id": "validate-only", "name": "Validate Only", "video_type": "demo",
        "stages": [{"stage_id": "visual", "engine_id": "mock_stickman", "inputs": ["script"], "outputs": ["mp4"]}],
    }
    r = c.post("/api/recipes/validate", json=good)
    assert r.status_code == 200
    assert r.json()["valid"] is True
    bad = dict(good, stages=[{"stage_id": "visual", "engine_id": "ghost-engine", "inputs": ["script"],
                              "outputs": ["mp4"]}])
    r_bad = c.post("/api/recipes/validate", json=bad)
    assert r_bad.status_code == 200
    assert r_bad.json()["valid"] is False
    assert "ghost-engine" in r_bad.json()["missing_engines"]
    assert c.post("/api/recipes/validate", json={"recipe_id": "x"}).status_code == 422

    # Create recipe.
    created = c.post("/api/recipes", json=good)
    assert created.status_code == 200, created.text
    assert c.post("/api/recipes", json=good).status_code == 400
    assert c.get("/api/recipes/validate-only").status_code == 200
    invalid_create = dict(good, recipe_id="invalid-created", stages=bad["stages"])
    assert c.post("/api/recipes", json=invalid_create).status_code == 400


def test_benchmark_endpoints_and_adapter_status(container):
    c = _client(container)
    assert c.get("/api/engines/mock_manim/benchmarks").json()["count"] == 0
    r = c.post("/api/engines/mock_manim/benchmarks", json={"scenario": "dry run", "environment": "local_cpu"})
    assert r.status_code == 200, r.text
    b = r.json()["benchmark"]
    assert b["render_time_seconds"] is None and b["estimated_cost_usd"] is None
    assert c.get("/api/engines/mock_manim/benchmarks").json()["count"] == 1
    all_bm = c.get("/api/benchmarks").json()
    assert all_bm["count"] == 1
    assert "comparison" in all_bm
    assert c.post("/api/engines/mock_manim/benchmarks", json={"scenario": "x", "render_time_seconds": -1}).status_code == 422
    assert c.get("/api/engines/nope/benchmarks").status_code == 404

    adapters = c.get("/api/adapters").json()
    assert any(a["adapter_id"] == "mock-media-encoder" for a in adapters["adapters"])
    r1 = c.get("/api/compatibility?source=what-if-animation&target=explainer-video").json()
    assert r1["compatibility"] == "conversion_required"
    assert c.post("/api/adapters/mock-media-encoder/status", json={"status": "unavailable"}).status_code == 200
    r2 = c.get("/api/compatibility?source=what-if-animation&target=explainer-video").json()
    assert r2["compatibility"] == "custom_integration_required"
    assert c.post("/api/adapters/mock-media-encoder/status", json={"status": "available"}).status_code == 200
    assert c.post("/api/adapters/nope/status", json={"status": "available"}).status_code == 404
    assert c.post("/api/adapters/mock-media-encoder/status", json={"status": "banana"}).status_code == 422


def test_lifecycle_update_and_authorization(admin_container):
    c = _client(admin_container)
    url = "/api/engines/openchatcut/lifecycle"
    assert c.post(url, json={"status": "approved_for_testing"}).status_code == 401
    assert c.post(url, json={"status": "approved_for_testing"},
                  headers={"X-Admin-Token": "wrong"}).status_code == 401
    ok = c.post(url, json={"status": "approved_for_testing", "note": "reviewed"},
                headers={"X-Admin-Token": "test-secret-token"})
    assert ok.status_code == 200, ok.text
    assert ok.json()["lifecycle_status"] == "approved_for_testing"
    assert ok.json()["installed"] is False
    # Illegal transition: cannot jump straight to integrated (and no test evidence).
    bad = c.post(url, json={"status": "integrated"}, headers={"X-Admin-Token": "test-secret-token"})
    assert bad.status_code == 400
    # Unknown engine.
    assert c.post("/api/engines/nope/lifecycle", json={"status": "installed"},
                  headers={"X-Admin-Token": "test-secret-token"}).status_code == 404
    # Missing body field.
    assert c.post(url, json={}, headers={"X-Admin-Token": "test-secret-token"}).status_code == 422


def test_open_local_mode_has_no_token_requirement(container):
    c = _client(container)
    r = c.post("/api/engines/openchatcut/lifecycle", json={"status": "approved_for_testing", "note": "local"})
    assert r.status_code == 200


def test_graph_export_and_catalogue_export(container):
    c = _client(container)
    st = c.get("/api/graph/status").json()
    assert st["connected_to_neo4j"] is False
    assert c.post("/api/graph/sync").status_code == 200
    ge = c.get("/api/graph/export").json()
    assert len(ge["nodes"]) > 50
    assert any(n["label"] == "Engine" for n in ge["nodes"])
    exp = c.get("/api/catalogue/export").json()
    assert exp["format"] == "video-os-catalogue-export/1.0"
    assert len(exp["engines"]) == 36
    assert len(exp["recipes"]) == 3
    assert len(exp["capabilities"]) >= 59
    assert "paper-vinyl" in exp["unresolved"]
    assert all(r["validation"]["valid"] for r in exp["recipes"])
    channels = c.get("/api/channels").json()
    assert channels["count"] == 3


def test_query_api(container):
    c = _client(container)
    r = c.post("/api/engines/query", json={"capabilities_all": ["map_animation"], "cpu_only": True})
    assert r.status_code == 200
    body = r.json()
    assert body["count"] >= 1
    assert body["candidates"][0]["engine_id"] == "map-shorts"
    assert "GPU requirement not documented" in body["candidates"][0]["missing_information"]
    assert c.post("/api/engines/query", json={"cpu_only": "not-a-bool"}).status_code == 422
