# Hybrid Recipe Specification

Implemented in `src/video_os/core/recipes.py`; seed recipes in `src/video_os/data/recipes/`.

The Production Director chooses a recipe. Deterministic services enforce compatibility, resource
constraints, audio policy and output validation. A recipe is a **plan**; validation never implies
that engines are installed or executed.

## Recipe fields (`Recipe`, schema 1.0)

| Field | Meaning |
| --- | --- |
| `recipe_id`, `name`, `video_type` | identity and the video type it serves |
| `description`, `tags`, `notes` | documentation |
| `stages` | non-empty ordered list of `RecipeStage` |
| `tts` | `{mode: optional|disabled|required, provider, fallback_allowed}`; `fallback_allowed` must stay false (no silent TTS fallback) |
| `narration` | `{external_narration_priority}`; must stay true (user narration takes priority) |
| `captions_available`, `captions_default` | `captions_default` must stay false; captions are opt-in per job/channel |
| `approval_required` | default true |
| `estimated_cost`, `estimated_duration_seconds` | nullable, stay null until measured |
| `resource_requirements` | `render_target` (`local_cpu|ec2_cpu|ec2_gpu|kaggle_gpu`), `cpu_cores_min`, `ram_gb_min`, `gpu_required`, `vram_gb_min`, `storage_gb_min` |
| `failure_policy` | `on_failure: abort|retry_stage|skip_optional`, `max_retries` 0–5 |
| `output_validation` | `required_outputs` (default `["mp4"]`), `required_qa_checks` (default `file_exists`, `video_probe`, `duration_match`), `require_non_empty` |

`RecipeStage`: `stage_id` (unique), `description`, `mode` (`sequential|parallel|conditional`),
`condition` (required for conditional stages), exactly one of `engine_id` or `service_id`,
`inputs`, `external_inputs`, `outputs`, `wait_for` (dependencies for parallel/ordering, cycles
rejected), `optional`.

Services are platform stages, not engines: `central-audio-service` (inputs `script, audio`;
output `wav`) and `media-encoder` (inputs `video, audio, image, image_sequence, transparent_video`;
output `mp4`).

Input/output tokens: see `formats.py`. External inputs are `script`, `text`, `reference_image`,
`storyboard`, plus any token listed in a stage's `external_inputs` (for example `audio` on the
audio stage for user-supplied narration).

## Validation semantics (`RecipeValidator.validate`)

Pipeline: stages are ordered by `wait_for` (stable topological order). Then for each stage:

1. Unknown `engine_id` → error `unknown engine '<id>'`; recorded in `missing_engines`.
2. Licence: `commercial_use: prohibited` → error; `restricted` → note "legal review is required";
   `unknown` → warning "do not assume commercial rights".
3. Resource checks against the engine's declared hardware: GPU required but target not GPU or
   `gpu_required` false → error; VRAM/RAM/storage below declared minimum → error; GPU requirement
   `unknown` on a CPU target → warning (not silently assumed). CPU-only is never inferred for an
   engine whose GPU requirement is unknown.
4. Unverified evidence (neither repo nor docs verified) → warning that I/O is not confirmed.
5. Inputs: external tokens are noted as supplied by user/Director. Other tokens must be produced
   by an earlier stage. For each token the validator evaluates `bridge_formats(prev_outputs,
   [token])` for all earlier producers, picks the best rank (direct < conversion < adapter <
   custom < unknown; **the most recent stage wins ties**), records a `compatibility_edges` entry
   (from/to stage, from/to engine/service, `via_input`, compatibility, required_adapter, reason).
   No producer → error. `custom_integration_required` → warning (adapter not available);
   `unknown` → warning; conversion/adapter → note naming the adapter; direct → note.
6. `required_outputs` must be produced by at least one stage, else error.
7. `tts.mode: required` without an audio stage that can provide TTS → error.

`RecipeValidationResult`: `valid`, `errors`, `warnings`, `stage_checks`, `compatibility_edges`,
`required_engines`, `missing_engines`, and three audio plans:
`audio_plan_without_narration`, `audio_plan_with_external_narration`,
`audio_plan_captions_requested`.

## Audio, narration, TTS and caption policy

`resolve_audio_plan(recipe, supplied_narration=False, captions_requested=False) -> AudioPlan`:

- User-supplied narration (`supplied_narration=true`) → `use_external_narration=true`,
  `use_tts=false`; note "user-supplied narration bypasses TTS".
- No supplied narration: `use_tts` is true only if the recipe has a `central-audio-service` stage
  and `tts.mode != disabled`. With `mode=disabled` or no audio stage, the plan is silent unless
  narration is supplied externally, and says so in notes.
- `tts_fallback_allowed` is always false; schema rejects `fallback_allowed: true`.
- `captions_enabled` is true only when requested and `captions_available`; default false.
- Per-channel TTS voice profiles and the configurable backend are represented by
  `tts.provider` (seed uses `central_default`) and must be resolved by the central audio service
  when it is implemented. No TTS provider integration exists in this stage.

## Seed recipes

| recipe_id | video_type | stages (engines / services) | target | notes |
| --- | --- | --- | --- | --- |
| `illustrated-story-hybrid` | `narrated_illustrated_story` | `story-to-handdrawn-video` (visual), `cartoon-shorts-kit` (character, parallel), `central-audio-service`, `hyperframes`, `media-encoder` | local_cpu, 4 cores, 8 GB RAM, 10 GB storage | TTS optional; captions available, off by default |
| `explainer-data-hybrid` | `explainer` | `mock_manim`, `mock_html_explainer` (or mock_* only), `central-audio-service`, `media-encoder` | local_cpu | TTS disabled by recipe; supply narration externally |
| `mock-cinematic-gpu-hybrid` | `cinematic_trailer` | `mock_blender_cinematic`, `mock_wan_video`, `central-audio-service`, `media-encoder` | ec2_gpu, 16 GB RAM, 12 GB VRAM, 30 GB storage | valid with zero warnings; requires GPU target |

All three validate as `valid: true`. Catalogue engines have undocumented GPU requirements, so
recipes targeting CPU produce explicit warnings about unknown GPU requirements rather than
assuming CPU execution. None of the catalogue engines is installed.

## API

- `GET /api/recipes` (list summaries)
- `GET /api/recipes/{id}` (recipe + validation + audio plans)
- `GET /api/recipes/{id}/audio-plan?supplied_narration=true&captions_requested=false`
- `POST /api/recipes/validate` (body = recipe JSON; returns validation result even when invalid)
- `POST /api/recipes` (creates only valid recipes; 400 invalid/duplicate)
- CLI: `recipe list`, `recipe validate <id>`

## Failure handling and execution

`failure_policy` and `output_validation` are schema-validated and stored. Recipe **execution**
(dispatch, retries, QA checks, cost capture) is not implemented in this stage: no engine is
installed, and the QA/worker layer belongs to a later stage. The sample renderer demonstrates the
IR-to-video boundary only.
