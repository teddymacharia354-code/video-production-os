# Capability Taxonomy

Source of truth: `src/video_os/data/capabilities.json`, loaded by `CapabilityCatalogue`
(`src/video_os/core/taxonomy.py`). It contains **59** capabilities in 4 categories: 21
`visual_creation`, 15 `editing_composition`, 21 `input_output` and 2 `custom`
(`project_file_output`, `script_output`, added to describe real declared outputs of catalogue
engines). `GET /api/capabilities` returns the full list with `engine_count` usage.

Each record: `capability_id` (regex `^[a-z0-9][a-z0-9_]{1,63}$`), `name`, `category`
(`visual_creation`, `editing_composition`, `input_output`, `custom`), `description`, optional
`verification_requirements` (list of strings describing how a claim can be verified, for example
integration test or output inspection).

## Adding a capability without code changes

Append an object to `src/video_os/data/capabilities.json` (or provide your own file through
`CapabilityCatalogue.load(settings, path=...)`). No Python change is required; the registry and API
pick it up at startup. The capability becomes valid in manifests and recipes immediately.
Unknown capabilities in a manifest or registration are rejected with the list of unknown ids.

## Categories

### Visual creation
`2d_character_animation`, `3d_character_animation`, `character_rigging`, `character_expression`,
`character_acting`, `lip_sync`, `3d_environment_generation`, `2d_environment_generation`,
`painterly_visuals`, `hand_drawn_visuals`, `paper_cut_visuals`, `stickman_animation`,
`infographic_generation`, `scientific_visualization`, `map_animation`, `data_visualization`,
`kinetic_typography`, `music_video_visuals`, `image_animation`, `image_sequence_generation`,
`video_generation`

### Editing and composition
`scene_composition`, `multi_layer_compositing`, `camera_zoom`, `camera_pan`, `camera_reframing`,
`keyframe_animation`, `motion_tracking`, `scene_transitions`, `timeline_editing`, `audio_mixing`,
`visual_effects`, `subtitles`, `rendering`, `encoding`, `quality_assurance`

### Input and output
`image_input`, `video_input`, `audio_input`, `script_input`, `storyboard_input`,
`reference_image_input`, `html_output`, `svg_output`, `canvas_output`, `webgl_output`,
`threejs_output`, `blender_project_output`, `png_output`, `jpeg_output`, `webp_output`,
`transparent_video_output`, `image_sequence_output`, `mp4_output`, `webm_output`, `wav_output`,
`mp3_output`

### Custom additions
`project_file_output` (editable project file such as FCPXML/timeline JSON) and `script_output`
(script/narration text output) were added because real catalogue engines declare those outputs
(`openchatcut`, `pireel`, `firered-openstoryline`). Category: `custom`.

Note on audio: `wav_output`/`mp3_output` are output capabilities; `audio_input` is an input
capability only.

## Consistency with formats

`formats.py` maps output/input tokens and the direct acceptance table. Seed manifests keep
capabilities and formats coherent (for example `map-shorts` declares `map_animation`,
`data_visualization`, `rendering`, `encoding`, `script_input`, `mp4_output` with inputs
`script, text` and outputs `mp4`). Coherence is curated and covered by
`tests/test_catalogue_seed.py`; the validator itself enforces capability existence, not the
implied-format mapping.

## Capability queries

- `GET /api/capabilities?q=map&category=input_output`
- `GET /api/engines?capability=map_animation`
- `POST /api/engines/query` with `capabilities_all` / `capabilities_any`
- Graph: `ENGINE_HAS_CAPABILITY` edges, `MockGraphRepository.query_engines_by_capability([...])`
