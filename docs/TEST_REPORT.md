# Test Report

Command: `PYTHONPATH=src:. .venv/bin/pytest` (pytest with `tests` as `testpaths`, `-q` addopts).

## Result

**101 passed, 0 failed, 0 skipped** on 2026-12-25/26 (local workspace, Python 3.12, SQLite
temporary DB per test, local ffmpeg/ffprobe available). Only warning: a Starlette deprecation
warning about `httpx` in `fastapi.testclient` (dependency, not project code).

The pipeline/serve check was separate: `python -m video_os.cli serve` started uvicorn and returned
HTTP 200 for `/`, `/api/health`, `/api/compatibility` and `/docs`.

## Tests by file

| File | Count | Coverage |
| --- | --- | --- |
| `tests/test_manifest.py` | 17 | valid/invalid manifests, identifiers, mandatory fields, unknown capabilities, null benchmarks, invalid licence states, evidence-level derivation, capability taxonomy loading/custom capability, lifecycle transitions and evidence rules, production approval |
| `tests/test_compatibility.py` | 13 | direct, directional reverse, adapter availability changes, unsupported formats, unknown evidence not confirmed, unknown I/O, licence restrictions/prohibition/personal mode, alpha requirement, explicit declarations/exclusions, matrix/report shape, test-status recording |
| `tests/test_ir.py` | 12 | camera keyframes/presets, layers/crop/position, audio, transitions, assets/checksums, provenance, validation errors and warnings, generic adapter translation |
| `tests/test_recipes.py` | 16 | seed recipes valid, missing engines, incompatible stages, planned/available adapter changes, required outputs, schema rejections, optional TTS, external narration bypass, captions default off/opt-in, unsafe audio policies rejected, resource constraints (GPU/VRAM/RAM/storage), unknown GPU warning, licence rules, recipe create/list/validate |
| `tests/test_query.py` | 6 | capability search and ranking, CPU-only exclusion and unknown-GPU flagging, confidence ordering, GPU/RAM filters, I/O and type filters, commercial/verified-licence filters, installed/tested filters |
| `tests/test_benchmarks.py` | 5 | null-valued records stored honestly, unknown engine rejected, invalid values rejected, same environment comparable vs mixed environments not comparable, filters |
| `tests/test_graph.py` | 3 | export labels/relationship types/Cypher constraints, mock queries, Neo4j repository never connects (guard) |
| `tests/test_catalogue_seed.py` | 9 | 27 canonical unique catalogue entries, all 23 supplied URLs present, 4 located projects, honest evidence/state flags, licence tracking (AGPL restricted, Remotion unknown, MIT corrections, no asset review claimed), openchatcut fork note, capability normalisation, 9 mock labels, duplicate/separate resolution |
| `tests/test_api.py` | 12 | health/meta, catalogue listing and filters/search, detail/evidence, register validation, capability explorer, compatibility lookup/matrix/report, recipe endpoints + create/validate, benchmark endpoints + adapter status changes, lifecycle update with and without admin token, open local mode, graph/catalogue export/channels, query API |
| `tests/test_existing_foundation.py` | 4 | channel templates and CRUD, channel engine selection honouring production approval, progressive knowledge loading, packaged seed files |
| `tests/test_e2e_hybrid.py` | 4 | hybrid recipe validation + Scene IR construction with story/character/composition layers and external narration, audio/caption policy per recipe, GPU recipe resource rules, real local sample render via ffmpeg |

## End-to-end hybrid scenario (`tests/test_e2e_hybrid.py`)

Covers: story engine (`story-to-handdrawn-video`, illustrated scenes), animation engine
(`cartoon-shorts-kit`, character layer), composition engine (`hyperframes`, camera moves and scene
assembly), external narration supplied by the user (bypasses TTS), and mock/ffmpeg media encoder.

- `test_hybrid_recipe_validation_and_scene_ir_construction` proves the plan can be constructed and
  validated without installing external engines: recipe valid, compatibility edges direct for the
  character clip -> composition and composition -> encoding, audio stage -> composition; required
  engines exist and are not installed; Scene IR validates with two layers from different engines,
  camera keyframes and external narration; generic adapter reports no unsupported layer kinds.
- `test_external_narration_and_caption_policy_per_recipe` proves supplied narration sets
  `use_tts=false`, captions stay off unless requested, and the TTS-disabled explainer recipe does
  not use TTS.
- `test_mock_gpu_hybrid_recipe_resource_rules` proves GPU requirements are enforced.
- `test_e2e_hybrid_sample_render` renders two 640x360 scenes with Pillow-generated placeholder
  images, a Pillow-generated character overlay, a synthetic narration tone, camera keyframes,
  xfade transition and AAC audio using local ffmpeg. It asserts H.264/AAC output, dimensions and
  duration (~3.7 s). It would `skip` only if ffmpeg/ffprobe were missing; they were present and
  the test passed with a real render.

## Sample render (manual, real local run)

`PYTHONPATH=src .venv/bin/python scripts/render_sample.py` produced
`examples/out/sample_hybrid.mp4` (and `sample_hybrid_report.json` / `sample_assets/`):

- 1280x720, 24 fps, 2 scenes x 2.5 s with a 0.5 s xfade → 4.5 s
- H.264 video + AAC audio, 922,827 bytes, verified with ffprobe through the renderer
- placeholder illustrations + synthetic 220 Hz tone as narration placeholder; **no catalogue
  engine was executed and no TTS was used**.

## What the tests do not prove

- No external engine repository was cloned, installed or executed; no catalogue engine is
  installed, tested, integrated, approved or benchmarked.
- The preview renderer is not a production renderer and does not execute the recipe stages; the
  recipe is validated as a plan and Scene IR is rendered locally with ffmpeg.
- No TTS provider, AWS service, Neo4j connection or paid API was exercised or called.
- No real-world performance/cost measurements exist; benchmark tests only use synthetic/null data.
- Dashboard rendering was verified only by HTTP 200 for the HTML shell and API tests; no browser
  visual review was done.
