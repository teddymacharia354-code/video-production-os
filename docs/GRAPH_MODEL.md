# Graph Model (future Neo4j AuraDB; not connected)

Implemented in `src/video_os/core/graph.py`. Neo4j is optional (`neo4j` extra in `pyproject.toml`)
and **no connection is ever opened** in this stage: `Neo4jGraphRepository` is a guard placeholder
that raises `GraphNotConfiguredError` ("No connection was attempted and no credentials were
used") on `upsert_node`, `upsert_relationship`, `export` and `stats`. `GraphService.status()` always
reports `connected_to_neo4j: false`. No Aura instance was launched and no credits were consumed.

The relational database stays authoritative for operational jobs, approvals, queues, lifecycle
events, compatibility test records and benchmark rows. The graph is a rebuildable projection.

## Nodes produced by `Neo4jExportBuilder.build()`

| Label | Key property | Notes |
| --- | --- | --- |
| `Engine` | `engine_id` | id `engine:<engine_id>`; properties include name, primary_type, lifecycle_status, evidence_level, licence, commercial_use, installed, integration_tested, production_approved |
| `Capability` | `capability_id` | category, description |
| `Format` | `format` | every input/output token in use |
| `Adapter` | `adapter_id` | from adapter registry, plus referenced engine adapter ids |
| `Recipe` | `recipe_id` | name, video_type, tts_mode, approval_required |
| `VideoType` | `video_type` | from recipes |
| `RenderTarget` | `target` | `local_cpu`, `ec2_cpu`, `ec2_gpu`, `kaggle_gpu` (created as reached) |
| `ResourceRequirement` | properties from hardware block | id `resource_requirement:<engine_id>` when any hardware value is known |
| `Service` | `service_id` | platform services in recipes (central-audio-service, media-encoder) |
| `Benchmark` | `benchmark_id` | read from the benchmarks table; engine_id, environment |

Not yet produced: `Channel`, `QAResult`.

## Relationships produced

| Type | Start → End |
| --- | --- |
| `ENGINE_HAS_CAPABILITY` | Engine → Capability |
| `ENGINE_ACCEPTS_FORMAT` | Engine → Format (inputs) |
| `ENGINE_EXPORTS_FORMAT` | Engine → Format (outputs) |
| `ENGINE_REQUIRES_ADAPTER` | Engine → Adapter (only when `integration.adapter_id` is set) |
| `ENGINE_RUNS_ON_TARGET` | Engine → RenderTarget (GPU-required engines: `ec2_gpu`, `kaggle_gpu`; known CPU engines: all four; GPU-unknown engines: `ec2_cpu`, `ec2_gpu`, `kaggle_gpu` — local CPU is not assumed) |
| `ENGINE_REQUIRES_RESOURCE` | Engine → ResourceRequirement |
| `ADAPTER_ACCEPTS_FORMAT` | Adapter → Format (`from_formats`) |
| `ADAPTER_OUTPUTS_FORMAT` | Adapter → Format (`accepts_as`) |
| `RECIPE_USES_ENGINE` | Recipe → Engine (stage_id property) |
| `RECIPE_USES_SERVICE` | Recipe → Service (stage_id property) |
| `RECIPE_SUPPORTS_VIDEO_TYPE` | Recipe → VideoType |
| `ENGINE_HAS_BENCHMARK` | Engine → Benchmark |

Not yet produced from the brief's future list: `CHANNEL_SUPPORTS_VIDEO_TYPE`,
`ENGINE_COMPATIBLE_WITH_ENGINE`, `RECIPE_PRODUCED_RESULT`, `QAResult`, and the `Channel` and
`QAResult` nodes. Compatibility pairs are computed live by `CompatibilityService` and are not
materialised as graph edges.

## Export and Cypher constraints

`GET /api/graph/export` / `container.graph.export()` returns
`{format: "video-os-graph-export/1.0", nodes, relationships, cypher_constraints}`. Unique
constraints are emitted for `Engine.engine_id`, `Capability.capability_id`, `Recipe.recipe_id`,
`Format.format`, `Adapter.adapter_id`, `VideoType.video_type`, `Benchmark.benchmark_id`.
The export can be loaded later into AuraDB using those constraints and MERGE statements; no
loader script is included and no credentials are read.

## Mock repository and queries

`MockGraphRepository` stores nodes and relationships in memory; `GraphService.sync()` clears and
rebuilds it from the builder (called on bootstrap, after engine registration, and via
`POST /api/graph/sync`). Current stats: 150 nodes / 709 relationships with seed data (benchmarks
added later appear after sync). Query methods:

- `query_engines_by_capability(["map_animation"])` → `["engine:map-shorts"]`
- `find_recipes_for_video_type("explainer")` → recipe node ids
- `stats()`, `nodes(label)`, `relationships(type)`, `export()`, `clear()`.
