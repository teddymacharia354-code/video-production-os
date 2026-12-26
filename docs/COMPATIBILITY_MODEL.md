# Compatibility Model

Implemented in `src/video_os/core/compatibility.py` plus `formats.py` and `adapters.py`.
Compatibility is a real rule-based service, not a manual matrix.

## Direction

`evaluate(source, target)` answers: "can output from `source` feed input to `target`?"
`A -> B` and `B -> A` are evaluated independently. Example from the seed catalogue:
`story-to-handdrawn-video -> hyperframes` is `direct` (png/mp4 -> image/video), while
`hyperframes -> story-to-handdrawn-video` is `custom_integration_required` through the planned
`ffmpeg-frame-extractor` adapter. Shared language or shared use of ffmpeg is never a criterion.

## Levels

| Level | Meaning |
| --- | --- |
| `direct` | at least one declared source output is accepted directly by a target input |
| `conversion_required` | an available conversion adapter bridges outputs to inputs; preferred over a bridge |
| `adapter_required` | an available bridge adapter (no conversion adapter) covers the pair |
| `custom_integration_required` | only a planned/in-progress/unavailable adapter exists; custom code needed |
| `incompatible` | no direct path and no registered adapter, or blocked by licence/alpha/explicit exclusion |
| `unknown` | I/O is undocumented, or evidence/licence is not confirmed |

Ranking for recipe bridging uses the order direct < conversion < adapter < custom < unknown <
incompatible.

## Rule order in `CompatibilityService.evaluate`

1. **Licence (commercial context)**: `commercial_use: prohibited` on either side → `incompatible`.
   `restricted` adds a limitation requiring legal review. `unknown` licence/commercial use →
   downgrade to `unknown` (unless already incompatible) with reason naming the engine. Context
   `commercial_use=false` (personal mode) skips prohibition but evidence still applies.
2. **Format/adapter transfer**: direct acceptance table (`ACCEPTANCE`); else registered adapters
   where `from_formats ∩ source.outputs` and `accepts_as ∩ target.inputs`; available adapters are
   sorted conversion-first; planned/unavailable adapters give `custom_integration_required`; none
   gives `incompatible`. If either side declares no outputs/inputs the raw level is `unknown`.
3. **Explicit declaration**: `explicit_compatibility` on either manifest overrides the computed
   level (not licence rules); the reason records the declaration. `incompatible_with` overrides
   everything to `incompatible`.
4. **Alpha requirement** (`require_alpha=true`): source must have `alpha_support: true` or declare
   `transparent_video` output, otherwise `incompatible`.
5. **Evidence**: if either engine lacks repository/documentation verification, the result is
   downgraded to `unknown` and the reason says I/O is not confirmed. Unknown evidence is never
   reported as confirmed.
6. **Test status**: `not_tested`, `passed` or `failed` read from the `compatibility_tests` table,
   direction-specific (`source_engine_id`, `target_engine_id`). A pass adds a limitation note
   "pair passed an integration test (direction-specific)" and never changes evidence level.

Each result records `source_engine_id`, `target_engine_id`, `compatibility`,
`raw_format_compatibility`, `reason`, `required_adapter`, `evidence_level`
(`unverified` | `repository_only` | `documented`), `test_status`, `limitations`, `checked_at`.

## What the rules still do NOT model (known limitations)

- Frame rate, resolution, timing precision and colour space are not yet compared numerically;
  they are expected to be checked by adapters and recipe output validation. `CompatibilityContext`
  currently only carries `commercial_use` and `require_alpha`.
- Hardware/runtime dependencies influence recipes and queries, not pair compatibility.
- "Editable vs render-only" is recorded (`editable_output`) but not enforced in pair rules.
- Alpha is only checked when the caller sets `require_alpha`.

## Adapter availability changes results

`POST /api/adapters/{id}/status` (or `AdapterRegistry.set_status`) changes pair results immediately
and on re-validation of recipes. Default seed: `mock-media-encoder` is `available`; the six real
adapters (`ffmpeg-media-encoder`, `ffmpeg-frame-extractor`, `svg-rasteriser`,
`html-frame-renderer`, `canvas-frame-renderer`, `scene-ir-bridge`) are `planned`.

`mock-media-encoder` is deliberately permissive (it is a mock conversion unit): formats include
`png`, `jpeg`, `webp`, `image_sequence`, `svg`, `html`, `canvas`, `wav`, `mp3`, `script`,
`storyboard`, `text`, mapped to `video`, `image`, `image_sequence`, `audio`, `script`, `storyboard`,
`text`. Because it is available, some pairs that would otherwise need a planned adapter currently
report `conversion_required` via `mock-media-encoder` (for example `what-if-animation ->
explainer-video`: svg/mp4 to script). Tests for planned-adapter behaviour use format pairs outside
the mock's coverage (`webgl -> image`, `webgl -> audio`, `webgl -> script`).

## Matrix and reports

- `GET /api/compatibility?source=&target=&commercial_use=&require_alpha=`
- `GET /api/compatibility/matrix?scope=catalogue|mock|all&fmt=cells|full&commercial_use=&require_alpha=`
  returns every ordered pair except self-pairs (catalogue scope = 27 × 26 = 702 cells).
- `GET /api/compatibility/report/{engine_id}` lists outgoing and incoming results with a legend.
- `POST /api/compatibility/tests` records a direction-specific integration test result
  (`source_engine_id`, `target_engine_id`, `passed`, `environment`, `notes`).
- CLI: `python -m video_os.cli compat <source> <target> [--personal]`.

No pair between catalogue engines has a recorded test (`test_status: not_tested` for all of them).
