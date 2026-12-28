"""Application container wiring the catalogue, compatibility, recipe and graph services."""

from __future__ import annotations

import json
import os
from typing import Any, Optional

from video_os.config import Settings
from video_os.core.adapters import AdapterRegistry
from video_os.core.archive import Archive
from video_os.core.aura import AuraProjection
from video_os.core.vidiq import VidIQResearch
from video_os.core.benchmarks import BenchmarkService
from video_os.core.channels import ChannelService
from video_os.core.compatibility import CompatibilityService
from video_os.core.graph import GraphService, MockGraphRepository, Neo4jExportBuilder
from video_os.core.knowledge import KnowledgeLoader
from video_os.core.hybrid import HybridPlanner
from video_os.core.query import EngineQueryService
from video_os.core.production import ProductionDirector
from video_os.core.research import NicheResearch, YouTubeResearch
from video_os.core.reasoning import ScriptDirector
from video_os.core.recipes import RecipeService
from video_os.core.registry import EngineRegistry
from video_os.core.taxonomy import CapabilityCatalogue
from video_os.db import create_session_factory


class Container:
    def __init__(self, settings: Optional[Settings] = None, bootstrap: bool = True):
        self.settings = settings or Settings.from_env()
        self.settings.finalize()
        self.session_factory = create_session_factory(self.settings.db_url)
        bucket = self.settings.s3_bucket if self.settings.s3_mode == "aws" else None
        self.archive = Archive(self.session_factory, self.settings.archive_dir, bucket, self.settings.s3_region)
        compute = None
        if self.settings.aws_mode == "real":
            from video_os.core.compute import Ec2Compute

            compute = Ec2Compute(
                self.archive, self.settings.aws_region, self.settings.aws_worker_ami_id,
                self.settings.aws_worker_subnet_id, self.settings.aws_worker_security_group_id,
                self.settings.aws_worker_instance_profile, os.environ.get("AWS_COORDINATOR_INSTANCE_ID"),
                os.environ.get("AWS_WORKER_RUNTIME_KEY"),
            )
            if self.settings.kaggle_enabled and self.settings.kaggle_token:
                from video_os.core.kaggle_compute import KaggleGpu

                compute.kaggle = KaggleGpu(self.settings.kaggle_token, self.settings.kaggle_gpu_verified)
        self.production = ProductionDirector(self.session_factory, self.archive, self.settings.work_dir, compute)
        self.production.secure = self.settings.secure_deployment
        self.production.kokoro_verified = os.environ.get("VIDEO_OS_KOKORO_VERIFIED", "").lower() == "true"
        key = self.settings.youtube_api_key
        self.research = NicheResearch(
            self.session_factory, YouTubeResearch(key) if key else None,
            VidIQResearch(self.settings.vidiq_api_key) if self.settings.vidiq_api_key else None,
        )
        self.script_director = ScriptDirector(self.settings)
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
        live_graph = AuraProjection(self.settings) if self.settings.neo4j_mode == "live" else None
        self.graph = GraphService(self._graph_builder(), self.graph_repo, live_graph)
        if bootstrap:
            self.bootstrap()
        if self.settings.secure_deployment or self.settings.hybrid_enabled:
            self.production.hybrid = HybridPlanner(self.registry, self.compatibility, self.graph, self.recipes)
        if self.settings.polly_enabled:
            from video_os.core.speech import PollySpeech
            self.production.speech = PollySpeech(self.settings.aws_region)

    def _graph_builder(self) -> Neo4jExportBuilder:
        return Neo4jExportBuilder(
            self.registry, self.recipes.all(), self.taxonomy, self.adapters, self.session_factory
        )

    def refresh_graph(self) -> dict[str, Any]:
        self.graph.builder = self._graph_builder()
        return self.graph.sync()

    def bootstrap(self, reset: bool = False, include_mock_engines: bool = True) -> dict[str, Any]:
        counts = self.registry.load_seed(include_mock=include_mock_engines, reset=reset)
        if self.settings.secure_deployment or self.settings.hybrid_enabled:
            for engine_id, filename in (("packaged-ffmpeg", "packaged_ffmpeg.json"),
                                        ("packaged-pillow-art", "packaged_art.json"),
                                        ("paper-vinyl", "paper_vinyl.json"),
                                        ("orbital-visualizer", "orbital_visualizer.json"),
                                        ("remotion-runtime", "remotion_runtime.json"),
                                        ("blender-runtime", "blender_runtime.json"),
                                        ("manim-runtime", "manim_runtime.json"),
                                        ("styx-3d-stickman", "styx_stickman.json"),
                                        ("matplotlib-animation", "matplotlib_animation.json")):
                if not self.registry.exists(engine_id):
                    packaged = self.settings.seed_dir / "engines" / filename
                    self.registry.register(json.loads(packaged.read_text(encoding="utf-8")),
                                           source="packaged", allow_approved=True)
        adapters = self.adapters.load_seed(reset=reset)
        channels = [] if self.settings.secure_deployment else self.channels.ensure_templates()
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
