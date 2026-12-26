# Architecture

## Scope and constraints

Video OS stays a modular monolith: one Python package, one FastAPI app, SQLite (SQLAlchemy) for
persistence and static dashboard assets. No microservices were added. The module runs in
local/mock mode by default: `NEO4J_MODE=off`, `LLM_PROVIDER=mock`, `AWS_MODE=mock`, `S3_MODE=mock`.
No catalogue operation requires credentials.

## Components

```
CLI (cli.py) ─┐
API (api.py) ─┼─► Container (container.py)
Dashboard ────┘        │
                       ├─ Settings (config.py)            env-driven, VIDEO_OS_HOME, admin token
                       ├─ SQLite via create_session_factory (db.py)   authoritative operational store
                       ├─ CapabilityCatalogue (core/taxonomy.py)      data/capabilities.json
                       ├─ EngineRegistry (core/registry.py)           manifest validation, lifecycle
                       ├─ AdapterRegistry (core/adapters.py)          data/adapters.json + DB status
                       ├─ CompatibilityService (core/compatibility.py) directional rules + test records
                       ├─ RecipeService + RecipeValidator (core/recipes.py)
                       ├─ EngineQueryService (core/query.py)          constraint-based discovery
                       ├─ BenchmarkService (core/benchmarks.py)       benchmark rows + comparison
                       ├─ ChannelService (core/channels.py)           existing foundation preserved
                       ├─ KnowledgeLoader (core/knowledge.py)         L1/L2/L3 progressive context
                       └─ GraphService (core/graph.py)                export -> MockGraphRepository
```

`Container.bootstrap()` loads seed data idempotently (catalogue, mock engines, adapters, channel
templates, recipes) and syncs the mock graph projection. The relational database remains
authoritative for every operational record; the graph is a rebuildable projection.

## Data flow

1. **Registry**: manifests validated by Pydantic (`EngineManifest` v1.0). Evidence level is derived
   from boolean flags and must match the declared level. Lifecycle, installation, availability and
   production approval are enforced by explicit rules and an allowed-transition table; every change
   writes a `LifecycleEventRow`.
2. **Capabilities**: normalised catalogue with category, description and optional verification
   requirements. Engine manifests and taxonomy are validated against each other; new capabilities
   are added by editing `data/capabilities.json` only.
3. **Compatibility**: rules over declared outputs/inputs, the direct acceptance table and the adapter
   registry, then licence, alpha, evidence and test-status rules. Results are directional
   (`source -> target`) and are never based on shared languages or use of ffmpeg.
4. **Scene IR**: versioned common scene contract with layers, camera keyframes, transitions, audio
   tracks, assets + checksums, colour/alpha metadata, provenance. Independent validation; adapters
   translate IR to/from engine requests (`GenericEngineRequestAdapter`).
5. **Recipes**: multi-stage plans validated against the registry, compatibility, resource
   constraints, licence rules and the narration/TTS/caption policy.
6. **Query**: filtered, ranked candidates with score, confidence, supporting evidence, missing
   information, limitations and state flags. Unknown facts reduce confidence and are listed.
7. **Benchmarks**: nulls allowed until measured; comparison groups by environment and refuses to
   treat different hardware as directly comparable.
8. **Graph**: `Neo4jExportBuilder` produces labelled nodes/relationships and Cypher constraints.
   `MockGraphRepository` stores and queries this projection in memory. `Neo4jGraphRepository` is a
   guard-only placeholder that raises `GraphNotConfiguredError` and never opens a connection.
9. **Preview renderer** (`core/preview_render.py`): consumes Scene IR with local ffmpeg to produce a
   small preview (zoompan camera keyframes, xfade transitions, optional PNG overlay layer, optional
   audio track). It is a demonstration harness, not a production engine.

## State model

Three independent booleans describe execution readiness, separate from evidence and lifecycle:

- `installed`: engine code/assets present on this machine.
- `available_for_selection`: installed and enabled for the Production Director.
- `production_approved`: installed + available + integration-tested + explicitly approved.

Lifecycle values: `discovered`, `research_pending`, `evidence_verified`, `approved_for_testing`,
`installation_pending`, `installed`, `integration_pending`, `integrated`, `benchmarked`,
`rejected`, `deprecated`. Evidence levels: `unverified`, `repository_confirmed`,
`documentation_confirmed`, `licence_confirmed`, `installation_tested`, `integration_tested`,
`benchmarked`. The dashboard shows separate badges; green is only used for installed / tested /
integrated / approved states.

## Existing foundation preserved

`config.py`, `db.py`, `container.py`, `core/channels.py`, `core/knowledge.py`, `core/schemas.py`
and channel templates remain. The database module was extended with new tables
(`adapters`, `recipes`, `benchmarks`, `lifecycle_events`, `compatibility_tests`, plus engine
records); existing job/plan tables are untouched and unused by this stage. Channel templates still
reference the migrated mock engines and load through `ChannelService`.

## What is real vs mock

| Area | Status |
| --- | --- |
| Manifest validation, evidence derivation, licence checks | Real, tested |
| Catalogue records for 27 external repositories | Verified metadata + README excerpt + licence where available; not installed |
| Compatibility rules, adapters, recipes, query, benchmarks | Real logic, tested; adapter availability affects results |
| Neo4j | Export + mock only; no connection |
| External engines | None cloned or executed |
| Sample hybrid MP4 | Local ffmpeg preview from Scene IR with placeholder assets; not an engine run |
| Audio/TTS | Policy and capability metadata only; no TTS provider integration added |
