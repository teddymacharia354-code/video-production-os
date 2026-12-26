"""Application container wiring the catalogue, compatibility, recipe and graph services."""

from __future__ import annotations

from typing import Any, Optional

from video_os.config import Settings
from video_os.core.adapters import AdapterRegistry
from video_os.core.benchmarks import BenchmarkService
from video_os.core.channels import ChannelService
from video_os.core.compatibility import CompatibilityService
from video_os.core.graph import GraphService, MockGraphRepository, Neo4jExportBuilder
from video_os.core.knowledge import KnowledgeLoader
from video_os.core.query import EngineQueryService
from video_os.core.recipes import RecipeService
from video_os.core.registry import EngineRegistry
from video_os.core.taxonomy import CapabilityCatalogue
from video_os.db import create_session_factory


class Container:
    def __init__(self, settings: Optional[Settings] = None, bootstrap: bool = True):
        self.settings = settings or Settings.from_env()
        self.settings.finalize()
        self.session_factory = create_session_factory(self.settings.db_url)
        self.taxonomy = CapabilityCatalogue.load(self.settings)
        self.registry = EngineRegistry(self.session_factory, self.settings, self.taxonomy)
        self.channels = ChannelService(self.session_factory, self.settings)
        self.adapters = AdapterRegistry(self.session_factory, self.settings)
        self.compatibility = CompatibilityService(self.adapters, self.session_factory)
        self.recipes = RecipeService(self.session_factory, self.settings, self.registry, self.compatibility)
        self.query = EngineQueryService(self.registry)
        self.benchmarks = BenchmarkService(self.session_factory, self.registry)
        self.knowledge = KnowledgeLoader(self.registry, self.settings)
        self.graph_repo = MockGraphRepository()
        self.graph = GraphService(self._graph_builder(), self.graph_repo)
        if bootstrap:
            self.bootstrap()

    def _graph_builder(self) -> Neo4jExportBuilder:
        return Neo4jExportBuilder(
            self.registry, self.recipes.all(), self.taxonomy, self.adapters, self.session_factory
        )

    def refresh_graph(self) -> dict[str, Any]:
        self.graph.builder = self._graph_builder()
        return self.graph.sync()

    def bootstrap(self, reset: bool = False, include_mock_engines: bool = True) -> dict[str, Any]:
        counts = self.registry.load_seed(include_mock=include_mock_engines, reset=reset)
        adapters = self.adapters.load_seed(reset=reset)
        self.adapters.load_seed(reset=False)
        channels = self.channels.ensure_templates()
        recipes = self.recipes.load_seed(reset=reset)
        synced = self.refresh_graph()
        return {
            "engines": counts,
            "adapters_loaded": adapters,
            "channels_created": len(channels),
            "recipes_loaded": recipes,
            "graph": synced,
        }

    def catalogue_export(self) -> dict[str, Any]:
        """Machine-readable export of the catalogue, capabilities, adapters and recipes."""
        from datetime import datetime, timezone

        engines = [e.model_dump(mode="json") for e in self.registry.list()]
        return {
            "format": "video-os-catalogue-export/1.0",
            "schema_version": "1.0",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "capabilities": self.taxonomy.export(),
            "adapters": [a.model_dump(mode="json") for a in self.adapters.list()],
            "engines": engines,
            "benchmarks": [b.model_dump(mode="json") for b in self.benchmarks.list()],
            "recipes": [
                {**r.model_dump(mode="json"),
                 "validation": self.recipes.validate(r.recipe_id).model_dump(mode="json")}
                for r in self.recipes.all()
            ],
            "unresolved": {
                "paper-vinyl": "No exact repository for the requested 'Paper Vinyl' project was found on GitHub on 2026-12-25; no entry was invented.",
                "openchatcut": "Supplied URL Kimsoo0119/openchatcut is a fork; upstream source unresolved.",
                "third_party_assets": "Third-party assets and external API terms were not reviewed for any engine.",
            },
        }
