# Unresolved and Unverified Items

## Repository verification failures and gaps

- **Paper Vinyl** — searched on GitHub on 2026-12-25; no exact source repository was established.
  No catalogue entry was invented. `mock_paper_vinyl` in the mock engines file is a built-in
  mock adapter, not a claim about that project. Evidence: `research/repo_verification_extra.json`.
- **OpenChatCut canonical source** — the supplied URL `https://github.com/Kimsoo0119/openchatcut`
  exists but is a fork (parent `Avalonbtc/openchatcut`, source `0xsline/OpenChatCut`). The supplied
  URL is kept as `repository.url`, with `fork: true`, `upstream_url` and notes. Which repository is
  canonical is unresolved; no substitution was made.
- **Commit inspection** — nothing was cloned, so `repository.commit` is `null` for every engine
  and `last_push_at`/`stars` are the only activity indicators.
- **Redirects** — all 23 supplied URLs returned HTTP 200 through the GitHub API at check time;
  any HTTP-level rename redirects by GitHub were not separately measured beyond resolving
  metadata for the URL's repository.
- **Archived status** — false for all 27 at check time; may change.

## Licence uncertainties

- **`remotion-skills`** — GitHub API returns no licence and no LICENSE file was found. Recorded as
  `unknown` / commercial use `unknown` / `licence_verified: false`, evidence level
  `documentation_confirmed`, outputs empty. Commercial use is not assumed.
- **AGPL-3.0 engines** (`openchatcut`, `openmontage`, `pireel`) — repository-level AGPL-3.0
  confirmed; commercial use is marked `restricted` with a legal-review requirement. Distribution
  and network-use obligations were not analysed legally. `pireel` notes an Apache-2.0 connector
  component separately.
- **Third-party assets, models, datasets and external API terms** — not reviewed for any engine;
  `asset_licences_reviewed: false` everywhere. README mentions of downloads, hosted models, LLM
  API keys, stock media or character/IP workflows were not verified.
- **README vs LICENSE consistency** — not audited beyond the README excerpt and licence metadata/
  file inspection.

## Capability and hardware uncertainties

- Capabilities, inputs, outputs, hardware needs and audio/TTS metadata were inferred conservatively
  from repository description + README excerpt; notes on each record say they were not audited
  from source code. `native_tts` is `null`/unknown for most engines.
- GPU requirement is unknown for nearly all catalogue engines (for example `manim-skill`,
  `story-to-handdrawn-video`), so CPU queries include them with missing-information flags and
  reduced confidence. RAM/storage/VRAM values for catalogue engines are mostly null.
- No engine has been installation-tested, integration-tested or benchmarked; all benchmark fields
  are null until measured.

## Functional gaps (documented or mocked only)

- **Recipes** validate as plans; execution, dispatch, retries, cost capture and QA output checks
  are not implemented. `output_validation.required_qa_checks` is schema/description only.
- **Compatibility** does not compare frame rate, resolution, timing precision or colour space;
  alpha is only enforced when `require_alpha=true`; hardware/editable-output hints are not rules.
- **Adapters**: only permissive `mock-media-encoder` is available. The six planned adapters
  (`ffmpeg-media-encoder`, `ffmpeg-frame-extractor`, `svg-rasteriser`, `html-frame-renderer`,
  `canvas-frame-renderer`, `scene-ir-bridge`) are definitions without implementation. Because
  `mock-media-encoder` is permissive, some pairs report `conversion_required` via it rather than
  their planned real adapter.
- **Scene IR**: camera easing is not honoured by the preview renderer (linear interpolation only);
  only background images, one image overlay and simple transitions are rendered; layer keyframes,
  cropping, blend modes, multi-track audio mixing and text layers are represented/validated but
  not rendered.
- **TTS**: no provider integration exists; only capability metadata and audio policy interfaces.
  Per-channel voice profiles/backend selection remain configuration placeholders.
- **Neo4j**: not connected; guard-only repository. `Channel`, `QAResult`,
  `CHANNEL_SUPPORTS_VIDEO_TYPE`, `ENGINE_COMPATIBLE_WITH_ENGINE`, `RECIPE_PRODUCED_RESULT` are not
  produced in the graph projection; no Aura loader exists.
- **Dashboard**: served and API-backed; browser visual layout/interactions were not reviewed in
  this stage, and the admin token input only matters when the backend has an admin token set.
- **Legacy foundation**: existing job/plan tables and modules are preserved but untouched by this
  stage; no job execution pipeline was built.

## No cloud, paid or external execution

No AWS resource, Neo4j Aura instance, paid API or external engine clone/install was used. The
sample MP4 is a local ffmpeg preview from Scene IR with placeholder assets and a synthetic tone.
