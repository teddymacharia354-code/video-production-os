"""Graph export, mock graph queries and Neo4j guard tests."""

from __future__ import annotations

import pytest

from video_os.core.graph import GraphNotConfiguredError, MockGraphRepository, Neo4jGraphRepository


def test_graph_export_contains_expected_nodes_and_relationships(container):
    container.benchmarks.record("mock_manim", {"scenario": "export test", "environment": "local_cpu"})
    container.refresh_graph()
    export = container.graph.export()
    labels = {n["label"] for n in export["nodes"]}
    for expected in ("Engine", "Capability", "Format", "Adapter", "Recipe", "RenderTarget", "VideoType", "Benchmark"):
        assert expected in labels
    rel_types = {r["type"] for r in export["relationships"]}
    for expected in (
        "ENGINE_HAS_CAPABILITY", "ENGINE_ACCEPTS_FORMAT", "ENGINE_EXPORTS_FORMAT", "ENGINE_RUNS_ON_TARGET",
        "RECIPE_USES_ENGINE", "RECIPE_SUPPORTS_VIDEO_TYPE", "ENGINE_HAS_BENCHMARK",
    ):
        assert expected in rel_types
    assert export["cypher_constraints"]
    # GPU-required engine advertises GPU targets.
    blender_targets = {
        r["end"] for r in export["relationships"]
        if r["type"] == "ENGINE_RUNS_ON_TARGET" and r["start"] == "engine:mock_blender_cinematic"
    }
    assert blender_targets == {"render_target:ec2_gpu", "render_target:kaggle_gpu"}


def test_mock_graph_queries(container):
    repo = container.graph.repo
    assert isinstance(repo, MockGraphRepository)
    assert repo.query_engines_by_capability(["map_animation"]) == ["engine:map-shorts"]
    recipes = repo.find_recipes_for_video_type("explainer")
    assert "recipe:explainer-data-hybrid" in recipes
    assert repo.stats()["nodes"] > 50
    status = container.graph.status()
    assert status["connected_to_neo4j"] is False
    assert "mock graph" in status["note"]


def test_neo4j_repository_never_connects():
    repo = Neo4jGraphRepository(uri="neo4j+s://example.invalid", user="u", password="p")
    assert repo.configured is True
    for call in (
        lambda: repo.upsert_node("a", "Engine", {}),
        lambda: repo.upsert_relationship("R", "a", "b"),
        lambda: repo.export(),
        lambda: repo.stats(),
    ):
        with pytest.raises(GraphNotConfiguredError) as exc:
            call()
        assert "No connection was attempted" in str(exc.value)
    unconfigured = Neo4jGraphRepository()
    assert unconfigured.configured is False
