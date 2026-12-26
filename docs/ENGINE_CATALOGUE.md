# Engine Catalogue

Source of truth: `src/video_os/data/engines/catalogue.json` (27 external records) and
`src/video_os/data/engines/mock_engines.json` (9 built-in mock adapters). Machine-readable export:
`exports/catalogue.json` (via `python -m video_os.cli export` or `GET /api/catalogue/export`).
Raw verification evidence: `research/repo_verification.json` and `research/repo_verification_extra.json`.

## Honesty rules applied

- All 23 supplied discovery URLs were checked through the GitHub API on 2026-12-25: every one
  exists (HTTP 200), none is archived.
- Capabilities, inputs and outputs were inferred conservatively from repository description and
  README excerpt; notes on each entry say so. Nothing is installed, tested, integrated or
  benchmarked, and no benchmark values exist.
- Every catalogue entry is `lifecycle_status: evidence_verified`, `installed: false`,
  `available_for_selection: false`, `production_approved: false`, `adapter_status: not_started`.
- Evidence level is derived and validated: 26 entries are `licence_confirmed`;
  `remotion-skills` is `documentation_confirmed` because no LICENSE file exists.
- Duplicates resolve to one canonical record. Similar projects stay separate where functionality
  differs (for example `claude-animation-base`, `claude-3d-animated-shorts`, `cartoon-shorts-kit`).

## Catalogue records

| engine_id | Name | Primary type | Licence | Commercial | Evidence | Lifecycle | Outputs | Inputs |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| book-video-production-skill | Book Video Production Skill | production_skill | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, text, image |
| cartoon-shorts-kit | Cartoon Shorts Kit | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, storyboard, reference_image |
| claude-3d-animated-shorts | Claude 3D Animated Shorts | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, png | script, storyboard, reference_image |
| claude-animation-base | Claude Animation Base | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, png | script, storyboard |
| create-blender-story-video | Create Blender Story Video | production_skill | MIT | allowed | licence_confirmed | evidence_verified | blender_project, mp4, png | script, storyboard, reference_image |
| explainer-video | Explainer Video | explainer_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script |
| faceless-shorts-creator | Faceless Shorts Creator | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, png | script, reference_image, image |
| firered-openstoryline | FireRed OpenStoryline | video_editor | Apache-2.0 | allowed | licence_confirmed | evidence_verified | mp4, script | script, text, video, image, audio |
| huashu-art-motion | Huashu Art Motion | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script |
| hyperframes | HyperFrames | video_editor | Apache-2.0 | allowed | licence_confirmed | evidence_verified | mp4 | video, image, html, audio |
| lumreels | LumReels | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, html, svg, canvas, webgl | script, video, audio |
| manim-skill | Manim Skill | explainer_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script |
| map-shorts | Map Shorts | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, text |
| openchatcut | OpenChatCut | video_editor | AGPL-3.0 | restricted | licence_confirmed | evidence_verified | mp4, wav, project_file | video, audio, image |
| openmontage | OpenMontage | orchestration_engine | AGPL-3.0 | restricted | licence_confirmed | evidence_verified | mp4 | script, text, video, image, audio |
| paint-mv-skills | Paint MV Skills | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | audio, script |
| pireel | Pireel | video_editor | AGPL-3.0 | restricted | licence_confirmed | evidence_verified | mp4, project_file | video, audio, image |
| remotion-skills | Remotion Skills | production_skill | unknown | unknown | documentation_confirmed | evidence_verified | - | script |
| stickman-skill | Stickman Skill | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, audio, storyboard |
| stickman-video-director | Stickman Video Director | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script |
| story-to-handdrawn-video | Story to Handdrawn Video | image_story_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, png, image_sequence | script, image, reference_image |
| story-video-skill | Story Video Skill | image_story_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, image, reference_image |
| style-short | Style Short | production_skill | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, video, reference_image |
| toon-pov | Toon POV | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, audio |
| vocaloid-style-mv-pipeline | Vocaloid Style MV Pipeline | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, image_sequence | audio, script, image, reference_image |
| vox-director | Vox Director | explainer_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4 | script, text |
| what-if-animation | What If Animation | animation_engine | MIT | allowed | licence_confirmed | evidence_verified | mp4, svg | script |

Full repository URLs, secondary types, capabilities, hardware/audio fields, dependencies,
limitations and evidence sources are in the JSON files and export. Note: `openchatcut` points at the
supplied URL `Kimsoo0119/openchatcut`, which is a fork of `Avalonbtc/openchatcut` (source
`0xsline/OpenChatCut`); `repository.fork=true` and `upstream_url` are recorded. Canonical upstream
is unresolved.

## Built-in mock adapters (not external projects)

| engine_id | Purpose | Outputs | Inputs | Notes |
| --- | --- | --- | --- | --- |
| mock_what_if_animation | What-if explainer mock | png, mp4 | script, reference_image | CPU, 2 GB; used by `what_if_lab` template |
| mock_stickman | Stickman mock | png, mp4 | script, storyboard | CPU |
| mock_paper_vinyl | Paper-cut mock | png, mp4 | script, reference_image | CPU |
| mock_html_explainer | HTML explainer mock | png, svg, html, mp4 | script | CPU, 2 GB |
| mock_manim | Manim-style math mock | png, mp4 | script | CPU |
| mock_painterly | Painterly scene mock | png | script, reference_image | CPU |
| mock_blender_cinematic | Cinematic 3D mock | mp4, png, blender_project | script, storyboard, reference_image | GPU 12 GB VRAM, 16 GB RAM, 30 GB storage |
| mock_wan_video | Image-to-video mock | mp4 | image, reference_image, script | GPU 16 GB VRAM |
| mock_faceless_shorts | Faceless shorts mock | png, mp4 | script | native TTS capability, bypassable |

All mocks have `lifecycle_status: integrated`, `installed: true`, `production_approved: true`,
`adapter_status: installed`, `evidence_level: integration_tested`, `repository.url: null`, and
evidence sources and notes that state they are built-in mocks exercised by this repository's tests.

## Projects searched but not added

`Paper Vinyl` was searched on GitHub on 2026-12-25; no exact repository was established. No entry
was invented. The built-in `mock_paper_vinyl` adapter is **not** a catalogue entry for that project.
See [UNRESOLVED.md](UNRESOLVED.md).

## Verification details per repository

Each manifest records `repository.exists`, `archived`, `fork`, `default_branch`, `last_push_at`,
`stars`, `documentation_url`, `last_checked`, `commit: null` (no clone, so no inspected commit), and
evidence sources of type `github_repo_api`, `readme`, and where applicable `license_file`. Licence
metadata came from the GitHub API SPDX field; `claude-3d-animated-shorts` and `paint-mv-skills`
were reported as NOASSERTION and corrected to MIT after inspecting their LICENSE files.
`remotion-skills` has API licence `null` and no LICENSE file, so it is `unknown`.
