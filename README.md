# Video Production OS

A channel workspace for research, production planning, editing, and delivery. The live workspace manages channel profiles, saves niche assessments, stages and verifies private assets, queues approved plans, exports MP4s, and records QA. The original engine catalogue and evidence records remain available at `/catalogue`.

See [operations and setup](docs/OPERATIONS.md) for the running coordinator, login, research, production, temporary workers, and recovery. The [intelligence and hybrid production guide](docs/INTELLIGENCE.md) covers vidIQ, Aura, engine readiness, scene strategies, and timed speech.

## Quick start

```bash
python3.11 -m venv .venv
.venv/bin/pip install -e ".[dev]"
.venv/bin/python -m video_os.cli seed       # loads 27 catalogue + 9 mock engines, 7 adapters, 3 recipes, 3 channels
.venv/bin/python -m video_os.cli serve      # http://127.0.0.1:8000/  (dashboard + API, /docs for OpenAPI)
```

Useful commands:

```bash
.venv/bin/python -m video_os.cli status
.venv/bin/python -m video_os.cli engines --capability map_animation --no-mock
.venv/bin/python -m video_os.cli compat story-to-handdrawn-video hyperframes
.venv/bin/python -m video_os.cli recipe validate illustrated-story-hybrid
.venv/bin/python -m video_os.cli export --out exports/catalogue.json
PYTHONPATH=src:. .venv/bin/pytest -q
PYTHONPATH=src .venv/bin/python scripts/render_sample.py   # needs local ffmpeg/ffprobe
```

Configuration is read from environment variables (`.env` is optional): `VIDEO_OS_HOME`
(default `./var`), `VIDEO_OS_DB_URL`, `VIDEO_OS_ADMIN_TOKEN`, `NEO4J_MODE=off`,
`LLM_PROVIDER=mock`, `AWS_MODE=mock`, `S3_MODE=mock`. No credentials are needed for browsing,
query, compatibility or recipe validation.

## What is in the repository

| Path | Purpose |
| --- | --- |
| `src/video_os/core/manifest.py` | Versioned manifest v1.0, enums, evidence derivation and consistency validators |
| `src/video_os/core/registry.py` | Engine registry: seed load, register, lifecycle/evidence/readiness transitions |
| `src/video_os/core/taxonomy.py` | Capability catalogue (59 capabilities, loadable from JSON without code changes) |
| `src/video_os/core/formats.py` | Format tokens, direct acceptance table, recipe service formats |
| `src/video_os/core/adapters.py` | Adapter definitions/registry; only `mock-media-encoder` is available by default |
| `src/video_os/core/compatibility.py` | Directional, rule-based, evidence-aware compatibility service |
| `src/video_os/core/ir.py` | Common production Scene IR (v1.0), validation and generic translation adapter |
| `src/video_os/core/query.py` | Constraint-based engine discovery with explicit missing-information reporting |
| `src/video_os/core/recipes.py` | Hybrid recipe schema, validator, audio/TTS/caption policy and service |
| `src/video_os/core/benchmarks.py` | Benchmark record storage and same-environment comparison |
| `src/video_os/core/graph.py` | Graph repository interface, in-memory mock and Neo4j-shaped export (never connects) |
| `src/video_os/core/channels.py`, `knowledge.py`, `schemas.py` | Existing foundation: channel profiles, progressive knowledge loading, job schemas |
| `src/video_os/core/preview_render.py` | Small local ffmpeg renderer that consumes Scene IR (preview only) |
| `src/video_os/api.py`, `cli.py`, `container.py`, `db.py`, `config.py` | FastAPI app, CLI, wiring, SQLite persistence, settings |
| `src/video_os/dashboard/` | Static dashboard: catalogue, capabilities, compatibility matrix, recipes, verification, benchmarks |
| `src/video_os/data/` | Seed data: catalogue, mock engines, capabilities, adapters, recipes, channels, pricing |
| `research/` | Raw repository verification evidence used to build the catalogue |
| `scripts/` | Catalogue seed builder and sample render script |
| `exports/catalogue.json` | Machine-readable export of engines, capabilities, adapters, recipes, benchmarks, unresolved items |
| `examples/out/sample_hybrid.mp4` | Local preview render produced from Scene IR (placeholder assets + synthetic tone) |
| `docs/` | Architecture, schema, taxonomy, compatibility, recipe, API, evidence, adapter, benchmarks, test report, unresolved items |

Documentation index:

- [Architecture](docs/ARCHITECTURE.md)
- [Engine catalogue](docs/ENGINE_CATALOGUE.md) and [manifest schema](docs/MANIFEST_SCHEMA.md)
- [Capability taxonomy](docs/CAPABILITY_TAXONOMY.md) and [compatibility model](docs/COMPATIBILITY_MODEL.md)
- [Scene IR](docs/SCENE_IR.md) and [hybrid recipes](docs/HYBRID_RECIPES.md)
- [API](docs/API.md) and [dashboard](docs/DASHBOARD.md)
- [Evidence & licence policy](docs/EVIDENCE_POLICY.md)
- [Adding an engine](docs/ADDING_ENGINE.md), [implementing an adapter](docs/ADAPTERS.md), [benchmarking](docs/BENCHMARKS.md)
- [Graph model](docs/GRAPH_MODEL.md)
- [Test report](docs/TEST_REPORT.md) and [unresolved / unverified items](docs/UNRESOLVED.md)

## Catalogue seed status

- The 27 catalogue engines were verified as repositories (existence, metadata, README excerpt,
  archived/fork status) and their licence files where available. None has been cloned, installed,
  executed, integration-tested or benchmarked. All are `evidence_verified` and not approved.
- Three projects are AGPL-3.0 (`openchatcut`, `openmontage`, `pireel`) and are marked
  `commercial_use: restricted`; legal review is required. `remotion-skills` has no LICENSE file,
  so its licence and commercial use are `unknown` and it is documented-only with no declared outputs.
- Nine `mock_*` engines are built-in adapters in this repository, clearly labelled as mocks and
  `integrated` only against this codebase. They are not external projects.
- The sample MP4 is a **preview renderer** demonstration of Scene IR -> ffmpeg, using placeholder
  images and a tone. It is not an execution of any catalogue engine and no TTS was used.
- This section describes the original catalogue seed and sample. See the operations guide for the coordinator deployment and current service requirements.
