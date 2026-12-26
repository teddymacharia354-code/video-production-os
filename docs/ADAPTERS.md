# Implementing an Adapter

Adapters bridge output formats to input formats and translate the common Scene IR to/from
engine-specific requests. They are the only sanctioned way a pair becomes
`adapter_required` / `conversion_required`; shared languages or shared ffmpeg usage never count.

## Adapter definition and registry

`AdapterDefinition` (`src/video_os/core/adapters.py`, seed `src/video_os/data/adapters.json`):

```json
{
  "adapter_id": "ffmpeg-media-encoder",
  "name": "FFmpeg media encoder",
  "description": "...",
  "kind": "conversion",
  "from_formats": ["png", "jpeg", "webp", "image_sequence", "wav", "mp3"],
  "accepts_as": ["video", "image_sequence", "audio"],
  "status": "planned",
  "evidence": "..."
}
```

- `kind`: `conversion` (preferred when available) or `bridge`.
- `from_formats`: output tokens from `OUTPUT_FORMATS`; `accepts_as`: input tokens from
  `INPUT_FORMATS` (validated; unknown tokens rejected).
- `status`: `planned` | `available` | `unavailable`. Only `available` adapters raise pair
  compatibility to `conversion_required` / `adapter_required`; `planned`/`unavailable` yield
  `custom_integration_required` and a recipe warning.
- `evidence`: what has actually been verified (leave empty/unverified until tested).

Registry methods: `load_seed`, `register`, `get`, `list`, `set_status`. Change status with
`POST /api/adapters/{id}/status` body `{"status": "available" | "unavailable" | "planned"}` (admin;
unknown id 404, invalid status 422), or `AdapterRegistry.set_status`. Compatibility results and
recipe validation change immediately (stored recipe validation is refreshed via
`RecipeService.refresh_validation`).

## Seed adapters

| adapter_id | kind | status | from_formats | accepts_as |
| --- | --- | --- | --- | --- |
| mock-media-encoder | conversion | available | png, jpeg, webp, image_sequence, svg, html, canvas, wav, mp3, script, storyboard, text | video, image, image_sequence, audio, script, storyboard, text |
| ffmpeg-media-encoder | conversion | planned | png, jpeg, webp, image_sequence, wav, mp3 | video, image_sequence, audio |
| ffmpeg-frame-extractor | conversion | planned | mp4, webm, transparent_video | image_sequence, image, audio |
| svg-rasteriser | conversion | planned | svg | image, image_sequence |
| html-frame-renderer | conversion | planned | html | image, image_sequence, video |
| canvas-frame-renderer | conversion | planned | canvas | image, image_sequence, video |
| scene-ir-bridge | bridge | planned | svg, html, canvas, webgl, threejs, blender_project, transparent_video | video, image, image_sequence, transparent_video |

Only `mock-media-encoder` is actually available; it is a permissive mock used to prove that
availability changes results. Its coverage means some pairs (for example `wav -> image` or
`svg -> image`) report `conversion_required` via `mock-media-encoder`. Test planned-adapter paths
with formats outside its coverage (`webgl -> image` via `scene-ir-bridge`; `webgl -> audio` /
`webgl -> script` are incompatible).

## Implementing a real adapter

1. **Choose the boundary**: format conversion (file-in/file-out), bridge (translate IR to engine
   request and engine output back to assets), or both. Register separate ids if needed.
2. **Translate from Scene IR when the target consumes scenes**: start from
   `GenericEngineRequestAdapter.translate(scene, target_accepts)`; it returns accepted layers,
   `unsupported_layer_kinds` (never drop silently), camera keyframes/easing, audio tracks,
   transition and provenance. Preserve per-layer `source_engine_id`, asset checksums and alpha.
   Engine-native TTS must be bypassable: pass external narration as audio input and never trigger
   engine TTS unless the central audio policy asks for it.
3. **Command/API wrapper**: keep it local and deterministic where possible (for example the
   preview renderer uses local ffmpeg with explicit filters). Do not call paid APIs or cloud
   services by default; do not download large models implicitly.
4. **Validate outputs**: check existence, codec/resolution/fps/duration, audio stream, alpha when
   requested, and non-empty output. Record failures honestly.
5. **Register and test**:
   - add the definition to `data/adapters.json` (status `planned` or `unavailable` until proven),
   - write an integration test that runs the adapter locally (skip clearly only if the local tool
     is absent),
   - on success update the engine's `integration.adapter_status` (`planned -> in_progress ->
     ready -> installed`) and `integration.adapter_id`; record implementation/integration test
     evidence through the registry; only then set adapter status `available`/`installed`.
6. **Re-validate recipes and refresh export** (`RecipeService.refresh_validation`,
   `python -m video_os.cli export`).

Compatibility only becomes `direct` when the target natively accepts the source output; adapters
never rewrite the direct acceptance table.

## Current implementation status

- `mock-media-encoder` is the only available adapter; it is a mock and does not render video.
- The six named real adapters are definitions only (no adapter code exists yet). Their
  `planned` status makes pair results `custom_integration_required`, which is the honest state.
- Real local rendering exists only in `core/preview_render.py` (ffmpeg preview from Scene IR) and
  is not registered as a production adapter.
