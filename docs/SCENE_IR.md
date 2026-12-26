# Common Production Scene IR (v1.0)

Implemented in `src/video_os/core/ir.py`. Versioned (`schema_version: "1.0"`, extra fields
forbidden), independent of any engine, validated by `validate_scene_ir(scene) -> IRValidationReport`
(`valid`, `errors`, `warnings`; errors are also copied into `scene.validation_errors`). The same
report is stored in `validation_warnings`.

Purpose: let different engines contribute assets to one final video. Engines are not assumed to
understand this format; adapters translate it (`GenericEngineRequestAdapter` translates the IR into
a generic engine request for a target's accepted layer kinds; engine-specific adapters can wrap it).

## Structure

`SceneIR` fields: `schema_version` (`"1.0"`), generated `ir_id`, `video_id`, `scene_id`, `title`,
`duration_seconds` (0–3600, > 0), `fps` (1–120, default 24), `aspect_ratio` (`"16:9"` style),
`resolution` (`"1920x1080"` style), `layers`, `camera` (optional), `audio`, `transition`
(optional), `provenance`, `output_requirements`, `validation_errors`, `validation_warnings`.
There is no separate colour-space/alpha scene-level metadata object; colour and alpha live on
assets and layers (see below).

### Layers

`Layer`: `layer_id`, `kind` (`image`, `video`, `svg`, `html`, `transparent_video`,
`image_sequence`, `3d_sequence`, `audio`, `text`), `order` (>= 0, unique), `asset` (`AssetRef`,
required except for `text`), `source_engine_id`, `position` (`LayerPosition`: normalised `x`, `y`,
`scale`, `rotation_degrees`, `crop` (`CropBox` with normalised `left/top/right/bottom`), `fit`
`cover|contain|fill`, `opacity`), `start_seconds`, `duration_seconds` (> 0), `blend_mode`
(`normal|screen|multiply|over`), `alpha_channel` (nullable; `transparent_video` cannot set false),
`colour_space` (`srgb|linear|unknown`), `keyframes` (`EffectKeyframe`: `time_seconds`, `property`
in `opacity|scale|x|y`, `value`, `easing`), `text`. A `text` layer requires `text`; other kinds
require an asset on the model (asset checksum is checked during validation).

### Assets

`AssetRef`: `uri`, `checksum_sha256` (optional on the model, validated format when present; missing
checksum is a validation warning), `mime_type`, `source_engine_id`, `width`, `height`.

### Camera

`CameraInstruction`: `keyframes` (at least one, strictly increasing `time_seconds`) and `easing`
(`linear|ease_in|ease_out|ease_in_out`). `CameraKeyframe`: `time_seconds` (>= 0), normalised
`x`, `y` (0..1), `zoom` (> 0, <= 20). Presets: `camera_for_purpose(purpose, duration_seconds)`
supports `establishing`, `establishing_wide`, `character_reaction`, `reveal`, `detail_hold`,
`emotional_beat`, `suspense`, `explanation` (unknown purposes fall back to `explanation`).

```json
{
  "camera": {
    "keyframes": [
      {"time_seconds": 0, "x": 0.5, "y": 0.5, "zoom": 1.0},
      {"time_seconds": 5, "x": 0.68, "y": 0.43, "zoom": 1.35}
    ],
    "easing": "ease_in_out"
  }
}
```

### Transitions

`Transition`: `type` (`cut|fade|xfade|wipe|dissolve`, default cut), `duration_seconds` (>= 0),
`easing`. Describes the transition at the end of the scene / into the next scene.

### Audio

`AudioTrack`: `track_id`, `role` (`narration|music|sfx`), `asset` (`AssetRef`, required),
`offset_seconds` (>= 0), `duration_seconds` (> 0), `volume` (0..1), `fade_in_seconds`,
`fade_out_seconds`, `ducking_under_narration`. Audio can therefore be offset, timed, faded and
ducked; preview rendering only muxes one external narration track.

### Provenance and output requirements

`SceneProvenance`: `engine_id`, `adapter_id`, `stage_id`, `notes`. Layers and assets also carry
`source_engine_id`.

`SceneOutputRequirements`: `format` (default `mp4`; must be a known output token), `resolution`,
`aspect_ratio`, `fps` (1–120), `video_codec`, `audio_codec`, `captions` (default false).

## Validation (`validate_scene_ir`)

Errors: no layers; duplicate layer order or ids; layer end beyond scene duration (+ tolerance
0.05 s); layer longer than the scene; asset-less layer keyframe beyond layer duration; camera
keyframes ending after scene duration; transition longer than the scene; duplicate audio track
ids. Warnings: missing asset checksum; missing engine provenance on a layer; `transparent_video`
without declared alpha; unexpected video mime type; missing camera instruction; camera starting
after 0 s or ending before the scene ends; non-cut transition with zero duration or cut with
non-zero duration; audio extending > 0.5 s past scene; resolution/aspect mismatch (> 0.02);
missing scene `provenance.engine_id`.

Validation mutates nothing except copying the resulting messages into the scene's
`validation_errors` / `validation_warnings`.

## Adapters

`GenericEngineRequestAdapter.translate(scene, target_accepts)` returns a request dictionary
including scenario identity, canvas, accepted layers with their normalised properties,
`unsupported_layer_kinds` (reported, never dropped silently), camera keyframes/easing, audio
tracks, transition, provenance and the IR schema version. This is a generic bridge; it does not
prove a specific engine can execute it and compatibility still reports `adapter_required` /
`conversion_required` until a real adapter is installed and tested.

## Preview renderer (not production)

`core/preview_render.py` (`render_scenes`, `render_scene_segment`) drives local `ffmpeg`/`ffprobe`:

- one background image per scene with `zoompan` camera driven by camera keyframes (piecewise
  linear x/y/zoom in output-frame time),
- one optional overlay layer (lowest `order > 0`, kind `image`) composited at its normalised
  position with scale and opacity,
- `xfade` transitions between scenes (cut/fade/xfade/dissolve map to ffmpeg `fade`),
- optional external audio track muxed as AAC (`apad`, `-t total`).

It is a demonstration harness used by the e2e test and `scripts/render_sample.py`
(`examples/out/sample_hybrid.mp4`: 1280x720, 24 fps, 2 scenes + 0.5 s xfade, h264 + aac, synthetic
narration tone). It does not execute any catalogue engine and is not a production renderer: no
nested layers, no layer keyframes, no audio mixing/ducking, no easing, no colour management.
