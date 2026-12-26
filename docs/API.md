# API Documentation

FastAPI app in `src/video_os/api.py`; create with `create_app(settings=None, container=None)`.
Run locally with `python -m video_os.cli serve` (default `127.0.0.1:8000`). OpenAPI UI at `/docs`,
dashboard at `/`. No authentication is needed in local mode (no admin token configured). If
`VIDEO_OS_ADMIN_TOKEN` is set, admin routes require header `X-Admin-Token`; missing/wrong token
returns 401.

## Meta and exports

| Method & path | Purpose |
| --- | --- |
| `GET /` | Dashboard (`index.html`) |
| `GET /api/health` | `{status, mode, counts{engines, catalogue_engines, capabilities, adapters, recipes}, external_services}` |
| `GET /api/channels` | Channel profiles (3 templates) |
| `GET /api/catalogue/export` | Machine-readable export: capabilities, adapters, engines, benchmarks, recipes with validation, `unresolved` |
| `GET /api/graph/status` | Mock graph stats; `connected_to_neo4j: false` always |
| `POST /api/graph/sync` | Rebuild mock graph projection |
| `GET /api/graph/export` | Nodes, relationships, `cypher_constraints` for future Neo4j import |

## Engines

| Method & path | Purpose |
| --- | --- |
| `GET /api/engines` | List/summary. Query params: `include_mock` (default true), `capability` (unknown → 422), `lifecycle` (invalid → 422), `type`, `evidence_level`, `licence`, `q`, `installed`, `production_approved`, `documented`, `tested`, `integrated`. Each row includes state flags `documented, verified, licence_verified, installed, tested, integrated, production_approved` and `is_mock`. |
| `GET /api/engines/{id}` | Full manifest, `status_flags`, capability details, `benchmarks`; 404 if unknown |
| `POST /api/engines` | Register a manifest (admin). 422 invalid (including unknown capabilities), 409 duplicate. Stored `production_approved` is stripped. |
| `GET /api/engines/{id}/evidence` | Evidence flags, licensing, readiness, lifecycle events |
| `GET /api/engines/{id}/benchmarks` | Stored benchmark records for the engine |
| `POST /api/engines/{id}/benchmarks` | Record a benchmark (`scenario`, `environment`, optional measured fields; nulls allowed). 422 invalid values |
| `POST /api/engines/{id}/lifecycle` | Body `{status, note?}` (admin). Enforces legal transition table and evidence; illegal → 400; 404 unknown |
| `POST /api/engines/query` | Constraint query (see below) |

Constraint query body (`EngineQueryService.search`): optional `text`, `capabilities_all`,
`capabilities_any`, `primary_types`, `secondary_types`, `inputs_all`, `accepts_any_inputs`,
`outputs_any`, `cpu_only`, `gpu_required`, `max_ram_gb_min`, `commercial_use_ok` (default true),
`require_verified_licence`, `installed_only`, `integration_tested_only`, `include_mock` (default
true), `limit`. Response: `{count, candidates:[{engine_id, name, primary_type, lifecycle_status,
evidence_level, licence, commercial_use, installed, available_for_selection,
production_approved, integration_tested, matched, missing_information, limitations, hardware,
confidence, score}], notes}`. Unknown facts appear in `missing_information` and lower `confidence`.

## Capabilities

| Method & path | Purpose |
| --- | --- |
| `GET /api/capabilities` | All capabilities with `engine_count`; params `q`, `category` |
| `GET /api/engines?capability=<id>` | Engines claiming a capability |

## Compatibility

| Method & path | Purpose |
| --- | --- |
| `GET /api/compatibility?source=&target=&commercial_use=&require_alpha=` | Directional result + legend. 404 for unknown engine, 422 missing params |
| `GET /api/compatibility/matrix?scope=all|catalogue|mock&fmt=cells|full&commercial_use=&require_alpha=` | Ordered pairs excluding self-pairs; `cells` default (702 for catalogue scope), `full` includes full results |
| `GET /api/compatibility/report/{engine_id}` | Outgoing and incoming results |
| `POST /api/compatibility/tests` | Record integration test `{source_engine_id, target_engine_id, passed, environment?, notes?}`; affects `test_status` for that direction only |
| `GET /api/adapters` | Adapter registry |
| `POST /api/adapters/{id}/status` | Body `{status}` among `available|unavailable|planned` (admin; unknown adapter 404, invalid status 422); changes compatibility immediately |

## Recipes

| Method & path | Purpose |
| --- | --- |
| `GET /api/recipes` | Recipe summaries (`video_type`, engines, services, valid, tts_mode, resource requirements...) |
| `GET /api/recipes/{id}` | Recipe, current validation result, audio plans (`default`, `external_narration`, `captions_requested`) |
| `GET /api/recipes/{id}/audio-plan?supplied_narration=&captions_requested=` | Resolved audio plan; 404 unknown |
| `POST /api/recipes/validate` | Validate a recipe body; returns 200 with `valid` false and errors/missing_engines when invalid |
| `POST /api/recipes` | Create valid recipe (admin). 400 invalid or duplicate |

## Benchmarks

| Method & path | Purpose |
| --- | --- |
| `GET /api/engines/{id}/benchmarks` | Per-engine records |
| `POST /api/engines/{id}/benchmarks` | Record a benchmark |
| `GET /api/benchmarks?engine_id=&environment=` | All records plus `comparison` (same-environment only; mixed environments → `comparable: false`) |

## Errors and validation

Pydantic/FastAPI validation failures return 422 with details. Domain errors map to 404 (unknown
engine/recipe/adapter/benchmark), 409 (duplicate engine), 400 (invalid recipe create, illegal
lifecycle transition), 401 (admin token). All JSON responses are UTC timestamps in ISO format.

## Example

```bash
curl -s "http://127.0.0.1:8000/api/compatibility?source=what-if-animation&target=explainer-video"
curl -s "http://127.0.0.1:8000/api/engines?capability=map_animation&include_mock=false"
curl -s -X POST "http://127.0.0.1:8000/api/engines/query" -H 'Content-Type: application/json' \
  -d '{"capabilities_all":["map_animation"],"cpu_only":true}'
```

## Admin routes

When `VIDEO_OS_ADMIN_TOKEN` is set, these routes require `X-Admin-Token` and return 401 without a
matching token: `POST /api/engines`, `POST /api/engines/{id}/benchmarks`,
`POST /api/engines/{id}/lifecycle`, `POST /api/compatibility/tests`,
`POST /api/adapters/{id}/status`, `POST /api/recipes`, `POST /api/graph/sync`. All other routes are
read/validate-only and never require credentials.
