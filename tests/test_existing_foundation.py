"""Regression tests for the pre-existing foundation (channels, knowledge loading, registry states)."""

from __future__ import annotations

import json

from video_os.core.channels import ChannelError, ChannelNotFound
from video_os.core.knowledge import KnowledgeLoader


def test_channel_templates_and_crud(container):
    templates = container.channels.templates()
    assert {t.channel_id for t in templates} == {"what_if_lab", "mind_mechanics", "story_illustrated"}
    assert all(t.is_template for t in templates)
    channels = container.channels.list()
    assert {c.channel_id for c in channels} == {"what_if_lab", "mind_mechanics", "story_illustrated"}
    created = container.channels.create_from_template("what_if_lab", channel_id="what_if_lab_de")
    assert created.channel_id == "what_if_lab_de" and created.is_template is False
    with pytest_raises(ChannelError):
        container.channels.create_from_template("what_if_lab", channel_id="what_if_lab_de")
    with pytest_raises(ChannelNotFound):
        container.channels.get("nope")
    updated = container.channels.upsert(created.model_copy(update={"budget_per_video_usd": 9.0}))
    assert container.channels.get("what_if_lab_de").budget_per_video_usd == 9.0
    assert updated.channel_id == "what_if_lab_de"


def pytest_raises(exc_type):
    class _Ctx:
        def __enter__(self):
            return self

        def __exit__(self, exc_type_, exc, tb):
            if exc_type_ is None or not issubclass(exc_type_, exc_type):
                raise AssertionError(f"expected {exc_type}, got {exc_type_}")
            return True

    return _Ctx()


def test_registry_channel_selection_uses_three_states(container):
    channel = container.channels.get("what_if_lab")
    selectable = container.registry.selectable_for_channel(channel)
    ids = {e.engine_id for e in selectable}
    assert ids == {"mock_paper_vinyl", "mock_what_if_animation", "mock_html_explainer", "mock_blender_cinematic"}
    # An installed engine that is not production approved is not selectable.
    container.registry.revoke_production("mock_html_explainer")
    channel = container.channels.get("what_if_lab")
    ids2 = {e.engine_id for e in container.registry.selectable_for_channel(channel)}
    assert "mock_html_explainer" not in ids2
    container.registry.approve_production("mock_html_explainer")


def test_progressive_knowledge_levels(container):
    loader = KnowledgeLoader(container.registry, container.settings)
    level1 = loader.level1(["mock_stickman"])
    assert len(level1) == 1
    assert level1[0]["engine_id"] == "mock_stickman"
    assert "primary_type" in level1[0] and "evidence_level" in level1[0]
    spec = loader.level2("mock_stickman")
    assert "mock_stickman" in spec
    l3 = loader.level3("mock_stickman")
    assert l3["engine_id"] == "mock_stickman"
    spec_catalogue = loader.level2("map-shorts")  # no spec file yet -> synthesised fallback
    assert "map-shorts" in spec_catalogue


def test_packaged_seed_files_exist(container):
    for rel in ("engines/catalogue.json", "engines/mock_engines.json", "capabilities.json", "adapters.json",
                "pricing.json"):
        path = container.settings.resolve_seed(*rel.split("/"))
        assert path.exists(), rel
    data = json.loads(container.settings.resolve_seed("pricing.json").read_text())
    assert "workers" in data and "tts" in data and "llm" in data
