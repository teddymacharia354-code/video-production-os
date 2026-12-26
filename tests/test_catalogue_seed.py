"""Honesty checks for the canonical catalogue seed (27 verified records + 9 mock engines)."""

from __future__ import annotations

from video_os.core.manifest import derive_evidence_level

PROVIDED_SLUGS = [
    "WinkLore/cartoon-shorts-kit", "JohnHeibel/ClaudeAnimationBase", "gnipbao/story-to-handdrawn-video",
    "thuann-vn/claude-3d-animated-shorts", "yoruuuchan/create-blender-story-video",
    "kelano86/what-if-animation", "doorlessai/stickman-video-director", "alchaincyf/huashu-art-motion",
    "doorlessai/explainer-video", "lumtekvn/lumreels", "hassancs91/claude-faceless-shorts-creator",
    "awesome-skills/manim-skill", "EGSECDA/vocaloid-style-mv-pipeline", "lintsinghua/paint-mv-skills",
    "huynhcongdac/story-video-skill", "krishnagoswami52/stickman-skill", "heygen-com/hyperframes",
    "Kimsoo0119/openchatcut", "FireRedTeam/FireRed-OpenStoryline", "OpenMontageInc/OpenMontage",
    "remotion-dev/skills", "pireel/pireel", "Alisa0808/vox-director",
]
LOCATED_SLUGS = [
    "kelano86/style-short", "haiderfarooq3/toon-pov", "yuwenbin121/book-video-production-skill",
    "ozguryrr-design/map-shorts",
]


def _catalogue(container):
    return [e for e in container.registry.list() if not e.engine_id.startswith("mock_")]


def _mocks(container):
    return [e for e in container.registry.list() if e.engine_id.startswith("mock_")]


def test_catalogue_is_canonical_and_non_duplicated(container):
    engines = _catalogue(container)
    assert len(engines) == 27
    ids = [e.engine_id for e in engines]
    assert len(ids) == len(set(ids))
    urls = [e.repository.url for e in engines]
    assert len(urls) == len(set(urls))
    assert all(u.startswith("https://github.com/") for u in urls)
    assert "paper-vinyl" not in ids  # no exact source found; not invented
    assert all("paper vinyl" not in (e.name + " " + " ".join(e.aliases)).lower() for e in engines)


def test_all_23_provided_urls_are_present_exactly_once(container):
    urls = [e.repository.url for e in _catalogue(container)]
    for slug in PROVIDED_SLUGS:
        assert f"https://github.com/{slug}" in urls, slug


def test_located_missing_projects_are_present(container):
    urls = [e.repository.url for e in _catalogue(container)]
    for slug in LOCATED_SLUGS:
        assert f"https://github.com/{slug}" in urls, slug
    names = {e.engine_id: e.name for e in _catalogue(container)}
    assert names["style-short"] == "Style Short"
    assert names["toon-pov"] == "Toon POV"
    assert names["book-video-production-skill"] == "Book Video Production Skill"
    assert names["map-shorts"] == "Map Shorts"


def test_evidence_is_honest_and_separate_from_installation(container):
    for e in _catalogue(container):
        assert e.lifecycle_status.value == "evidence_verified"
        assert e.installed is False
        assert e.available_for_selection is False
        assert e.production_approved is False
        assert e.integration.adapter_status.value == "not_started"
        assert e.evidence.repository_verified is True
        assert e.evidence.documentation_reviewed is True
        assert e.evidence.implementation_tested is False
        assert e.evidence.integration_tested is False
        assert e.evidence.benchmarked is False
        assert e.benchmarks == []
        expected_level = derive_evidence_level({
            "repository_verified": True, "documentation_reviewed": True,
            "licence_verified": e.evidence.licence_verified,
            "implementation_tested": False, "integration_tested": False, "benchmarked": False,
        })
        assert e.evidence.evidence_level == expected_level
        source_types = {s.type for s in e.evidence.sources}
        assert "github_repo_api" in source_types and "readme" in source_types
        assert e.repository.exists is True
        assert e.repository.archived is False
        assert e.repository.last_checked is not None
        assert e.repository.default_branch
        assert e.repository.last_push_at is not None
        assert e.repository.stars is not None


def test_licences_are_tracked_independently(container):
    by_id = {e.engine_id: e for e in _catalogue(container)}
    # Remotion Skills has no LICENSE file: licence unknown, not verified, no commercial claim.
    remotion = by_id["remotion-skills"]
    assert remotion.licensing.repository_license == "unknown"
    assert remotion.licensing.commercial_use.value == "unknown"
    assert remotion.evidence.licence_verified is False
    assert remotion.evidence.evidence_level.value == "documentation_confirmed"
    assert remotion.outputs == []

    # AGPL projects are allowed but flagged as restricted with legal review.
    for eid in ("openchatcut", "openmontage", "pireel"):
        e = by_id[eid]
        assert e.licensing.repository_license == "AGPL-3.0"
        assert e.licensing.commercial_use.value == "restricted"
        assert e.evidence.licence_verified is True
        assert any("legal review" in n for n in e.licensing.notes)

    # API reported NOASSERTION; LICENSE file inspection showed MIT.
    for eid in ("claude-3d-animated-shorts", "paint-mv-skills"):
        e = by_id[eid]
        assert e.licensing.repository_license == "MIT"
        assert e.licensing.commercial_use.value == "allowed"
        assert any(s.type == "license_file" for s in e.evidence.sources)

    # All licences are valid states; third-party assets never marked reviewed.
    for e in _catalogue(container):
        assert e.licensing.asset_licences_reviewed is False
        assert e.licensing.repository_license != "unknown" or e.evidence.licence_verified is False
        if e.licensing.repository_license == "unknown":
            assert e.licensing.commercial_use.value == "unknown"
        else:
            assert e.licensing.licence_source and e.licensing.licence_verified_at


def test_openchatcut_fork_note_is_recorded(container):
    e = container.registry.get("openchatcut")
    assert e.repository.url == "https://github.com/Kimsoo0119/openchatcut"
    assert e.repository.fork is True
    assert e.repository.upstream_url == "https://github.com/Avalonbtc/openchatcut"
    assert any("fork" in n.lower() for n in e.notes)


def test_capabilities_are_normalised_against_taxonomy(container):
    for e in _catalogue(container):
        assert e.capabilities, e.engine_id
        assert container.taxonomy.validate_ids(e.capabilities) == []
        if e.engine_id != "remotion-skills":
            assert e.outputs, e.engine_id
        assert e.inputs, e.engine_id
        assert not any(c.endswith("_placeholder") for c in e.capabilities)


def test_mock_engines_are_labelled_builtin_and_integrated(container):
    mocks = _mocks(container)
    assert len(mocks) == 9
    for e in mocks:
        assert e.installed is True
        assert e.production_approved is True
        assert e.lifecycle_status.value == "integrated"
        assert e.evidence.integration_tested is True
        assert e.integration.adapter_status.value == "installed"
        assert any("mock" in n.lower() for n in e.notes)
        assert any("external project" in s.note.lower() for s in e.evidence.sources)
        assert e.repository.url is None


def test_claude_animation_base_and_story_engines_are_separate(container):
    ids = {e.engine_id for e in _catalogue(container)}
    assert {"claude-animation-base", "claude-3d-animated-shorts", "cartoon-shorts-kit"} <= ids
    cartoon = container.registry.get("cartoon-shorts-kit")
    assert any("Muse Animated Shorts" in a for a in cartoon.aliases)
