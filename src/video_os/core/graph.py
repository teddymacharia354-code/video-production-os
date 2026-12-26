"""Knowledge-graph repository interface, in-memory mock and export for future Neo4j.

Neo4j is optional and is not connected by this module. The relational database
remains authoritative for jobs, approvals, queues and costs. The graph export is a
projection of catalogue, recipe and benchmark data that can later be loaded into
AuraDB. No credentials are read or used here.
"""

from __future__ import annotations

from typing import Any, Optional, Protocol

from video_os.core.adapters import AdapterRegistry
from video_os.core.manifest import EngineManifest
from video_os.core.recipes import Recipe
from video_os.core.registry import EngineRegistry
from video_os.core.taxonomy import CapabilityCatalogue
from video_os.db import BenchmarkRow


class GraphNotConfiguredError(Exception):
    pass


class GraphRepository(Protocol):
    def upsert_node(self, node_id: str, label: str, properties: dict[str, Any]) -> None: ...
    def upsert_relationship(self, rel_type: str, start_id: str, end_id: str,
                            properties: Optional[dict[str, Any]] = None) -> None: ...
    def nodes(self, label: Optional[str] = None) -> list[dict[str, Any]]: ...
    def relationships(self, rel_type: Optional[str] = None) -> list[dict[str, Any]]: ...
    def export(self) -> dict[str, Any]: ...
    def query_engines_by_capability(self, capabilities: list[str]) -> list[str]: ...
    def find_recipes_for_video_type(self, video_type: str) -> list[str]: ...
    def stats(self) -> dict[str, int]: ...
    def clear(self) -> None: ...


class MockGraphRepository:
    """In-memory graph repository for local development and tests."""

    def __init__(self) -> None:
        self._nodes: dict[str, dict[str, Any]] = {}
        self._rels: dict[tuple[str, str, str], dict[str, Any]] = {}

    def upsert_node(self, node_id: str, label: str, properties: dict[str, Any]) -> None:
        self._nodes[node_id] = {"id": node_id, "label": label, "properties": properties}

    def upsert_relationship(self, rel_type: str, start_id: str, end_id: str,
                            properties: Optional[dict[str, Any]] = None) -> None:
        self._rels[(rel_type, start_id, end_id)] = {
            "type": rel_type, "start": start_id, "end": end_id, "properties": properties or {},
        }

    def nodes(self, label: Optional[str] = None) -> list[dict[str, Any]]:
        vals = list(self._nodes.values())
        if label is not None:
            vals = [n for n in vals if n["label"] == label]
        return vals

    def relationships(self, rel_type: Optional[str] = None) -> list[dict[str, Any]]:
        vals = list(self._rels.values())
        if rel_type is not None:
            vals = [r for r in vals if r["type"] == rel_type]
        return vals

    def export(self) -> dict[str, Any]:
        return {"nodes": self.nodes(), "relationships": self.relationships()}

    def query_engines_by_capability(self, capabilities: list[str]) -> list[str]:
        wanted = set(capabilities)
        out: list[str] = []
        for rel in self.relationships("ENGINE_HAS_CAPABILITY"):
            cap = rel["end"].split(":", 1)[1] if rel["end"].startswith("capability:") else rel["end"]
            if cap in wanted and rel["start"] not in out:
                out.append(rel["start"])
        return out

    def find_recipes_for_video_type(self, video_type: str) -> list[str]:
        end_id = f"video_type:{video_type}"
        return [r["start"] for r in self.relationships("RECIPE_SUPPORTS_VIDEO_TYPE") if r["end"] == end_id]

    def stats(self) -> dict[str, int]:
        labels: dict[str, int] = {}
        for n in self._nodes.values():
            labels[n["label"]] = labels.get(n["label"], 0) + 1
        types: dict[str, int] = {}
        for r in self._rels.values():
            types[r["type"]] = types.get(r["type"], 0) + 1
        return {"nodes": len(self._nodes), "relationships": len(self._rels),
                "nodes_by_label": labels, "relationships_by_type": types}

    def clear(self) -> None:
        self._nodes.clear()
        self._rels.clear()


class Neo4jExportBuilder:
    """Builds a Neo4j-friendly graph projection without connecting to any database."""

    def __init__(self, registry: EngineRegistry, recipes: list[Recipe], taxonomy: CapabilityCatalogue,
                 adapters: AdapterRegistry, session_factory=None):
        self.registry = registry
        self.recipes = recipes
        self.taxonomy = taxonomy
        self.adapters = adapters
        self._sf = session_factory

    def build(self) -> dict[str, Any]:
        nodes: dict[str, dict[str, Any]] = {}
        rels: dict[tuple[str, str, str], dict[str, Any]] = {}

        def node(node_id: str, label: str, props: dict[str, Any]) -> None:
            nodes[node_id] = {"id": node_id, "label": label, "properties": props}

        def rel(rel_type: str, start: str, end: str, props: Optional[dict[str, Any]] = None) -> None:
            rels[(rel_type, start, end)] = {"type": rel_type, "start": start, "end": end, "properties": props or {}}

        # Capabilities.
        for cap in self.taxonomy.list():
            cid = f"capability:{cap.capability_id}"
            node(cid, "Capability", {"capability_id": cap.capability_id, "category": cap.category,
                                     "description": cap.description})

        # Formats.
        for fmt_token in sorted({f for e in self.registry.list() for f in (e.inputs + e.outputs)}):
            node(f"format:{fmt_token}", "Format", {"format": fmt_token})

        # Engines.
        for engine in self.registry.list():
            eid = f"engine:{engine.engine_id}"
            node(eid, "Engine", {
                "engine_id": engine.engine_id,
                "name": engine.name,
                "primary_type": engine.classification.primary_type.value,
                "lifecycle_status": engine.lifecycle_status.value,
                "evidence_level": engine.evidence.evidence_level.value,
                "licence": engine.licensing.repository_license,
                "commercial_use": engine.licensing.commercial_use.value,
                "installed": engine.installed,
                "integration_tested": engine.evidence.integration_tested,
                "production_approved": engine.production_approved,
            })
            for cap in engine.capabilities:
                rel("ENGINE_HAS_CAPABILITY", eid, f"capability:{cap}")
            for inp in engine.inputs:
                rel("ENGINE_ACCEPTS_FORMAT", eid, f"format:{inp}")
            for out in engine.outputs:
                rel("ENGINE_EXPORTS_FORMAT", eid, f"format:{out}")
            if engine.integration.adapter_id:
                aid = f"adapter:{engine.integration.adapter_id}"
                node(aid, "Adapter", {"adapter_id": engine.integration.adapter_id,
                                      "status": engine.integration.adapter_status.value})
                rel("ENGINE_REQUIRES_ADAPTER", eid, aid)
            # Render targets compatible with this engine's known hardware requirements.
            if engine.hardware.gpu_required is True:
                targets = ["ec2_gpu", "kaggle_gpu"]
            elif engine.hardware.gpu_required is False:
                targets = ["local_cpu", "ec2_cpu", "ec2_gpu", "kaggle_gpu"]
            else:
                targets = ["ec2_cpu", "ec2_gpu", "kaggle_gpu"]
            for t in targets:
                tid = f"render_target:{t}"
                node(tid, "RenderTarget", {"target": t})
                rel("ENGINE_RUNS_ON_TARGET", eid, tid)
            # Resource requirement node when at least one hardware value is known.
            hw = engine.hardware
            if any(v is not None for v in (hw.ram_gb_min, hw.gpu_required, hw.gpu_vram_gb_min)):
                rid = f"resource_requirement:{engine.engine_id}"
                node(rid, "ResourceRequirement", hw.model_dump(mode="json"))
                rel("ENGINE_REQUIRES_RESOURCE", eid, rid)

        # Adapters and their conversion edges.
        for adapter in self.adapters.list():
            aid = f"adapter:{adapter.adapter_id}"
            node(aid, "Adapter", {"adapter_id": adapter.adapter_id, "kind": adapter.kind,
                                  "status": adapter.status, "description": adapter.description})
            for out in adapter.from_formats:
                rel("ADAPTER_ACCEPTS_FORMAT", aid, f"format:{out}")
            for inp in adapter.accepts_as:
                rel("ADAPTER_OUTPUTS_FORMAT", aid, f"format:{inp}")

        # Benchmarks (authoritative store: relational DB).
        if self._sf is not None:
            with self._sf() as session:
                for row in session.query(BenchmarkRow).all():
                    bid = f"benchmark:{row.benchmark_id}"
                    node(bid, "Benchmark", {"benchmark_id": row.benchmark_id, "engine_id": row.engine_id,
                                            "environment": row.environment})
                    rel("ENGINE_HAS_BENCHMARK", f"engine:{row.engine_id}", bid)

        # Recipes.
        for recipe in self.recipes:
            rid = f"recipe:{recipe.recipe_id}"
            vt = f"video_type:{recipe.video_type}"
            node(rid, "Recipe", {"recipe_id": recipe.recipe_id, "name": recipe.name,
                                 "video_type": recipe.video_type, "tts_mode": recipe.tts.mode,
                                 "approval_required": recipe.approval_required})
            node(vt, "VideoType", {"video_type": recipe.video_type})
            rel("RECIPE_SUPPORTS_VIDEO_TYPE", rid, vt)
            for stage in recipe.stages:
                if stage.engine_id:
                    rel("RECIPE_USES_ENGINE", rid, f"engine:{stage.engine_id}", {"stage_id": stage.stage_id})
                elif stage.service_id:
                    sid = f"service:{stage.service_id}"
                    node(sid, "Service", {"service_id": stage.service_id})
                    rel("RECIPE_USES_SERVICE", rid, sid, {"stage_id": stage.stage_id})

        # Current compatibility results are edge attributes between engines.
        return {
            "format": "video-os-graph-export/1.0",
            "nodes": list(nodes.values()),
            "relationships": list(rels.values()),
            "cypher_constraints": [
                "CREATE CONSTRAINT engine_id IF NOT EXISTS FOR (e:Engine) REQUIRE e.engine_id IS UNIQUE",
                "CREATE CONSTRAINT capability_id IF NOT EXISTS FOR (c:Capability) REQUIRE c.capability_id IS UNIQUE",
                "CREATE CONSTRAINT recipe_id IF NOT EXISTS FOR (r:Recipe) REQUIRE r.recipe_id IS UNIQUE",
                "CREATE CONSTRAINT format_name IF NOT EXISTS FOR (f:Format) REQUIRE f.format IS UNIQUE",
                "CREATE CONSTRAINT adapter_id IF NOT EXISTS FOR (a:Adapter) REQUIRE a.adapter_id IS UNIQUE",
                "CREATE CONSTRAINT video_type IF NOT EXISTS FOR (v:VideoType) REQUIRE v.video_type IS UNIQUE",
                "CREATE CONSTRAINT benchmark_id IF NOT EXISTS FOR (b:Benchmark) REQUIRE b.benchmark_id IS UNIQUE",
            ],
        }


class Neo4jGraphRepository:
    """Placeholder adapter for a future Neo4j AuraDB integration.

    It deliberately never opens a network connection or reads credentials. Any
    call that would need a live database raises GraphNotConfiguredError, so the
    platform cannot silently consume AuraDB credits.
    """

    def __init__(self, *, uri: Optional[str] = None, user: Optional[str] = None, password: Optional[str] = None):
        self.configured = bool(uri and user and password)

    @staticmethod
    def _not_connected(action: str):
        raise GraphNotConfiguredError(
            f"Neo4j is not connected: '{action}' requires an explicit future integration step. "
            "No connection was attempted and no credentials were used. Use MockGraphRepository/export instead."
        )

    def upsert_node(self, node_id, label, properties):  # pragma: no cover - guard
        self._not_connected("upsert_node")

    def upsert_relationship(self, rel_type, start_id, end_id, properties=None):  # pragma: no cover
        self._not_connected("upsert_relationship")

    def export(self):  # pragma: no cover
        self._not_connected("export")

    def stats(self):  # pragma: no cover
        self._not_connected("stats")


class GraphService:
    """Syncs the catalogue projection into the mock graph repository and exposes queries."""

    def __init__(self, builder: Neo4jExportBuilder, repository: Optional[GraphRepository] = None):
        self.builder = builder
        self.repo: GraphRepository = repository or MockGraphRepository()

    def sync(self) -> dict[str, Any]:
        export = self.builder.build()
        self.repo.clear()
        for n in export["nodes"]:
            self.repo.upsert_node(n["id"], n["label"], n["properties"])
        for r in export["relationships"]:
            self.repo.upsert_relationship(r["type"], r["start"], r["end"], r["properties"])
        return {"synced": True, "repository": type(self.repo).__name__, "stats": self.repo.stats()}

    def status(self) -> dict[str, Any]:
        return {
            "repository": type(self.repo).__name__,
            "connected_to_neo4j": False,
            "note": "Neo4j AuraDB is not connected. This is the local mock graph projection only.",
            "stats": self.repo.stats(),
        }

    def export(self) -> dict[str, Any]:
        return self.builder.build()
