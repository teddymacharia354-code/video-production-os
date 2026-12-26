# Engine Manifest Schema 1.0

Implemented in `src/video_os/core/manifest.py` as Pydantic v2 models (`EngineManifest` etc.).
The top-level model forbids extra fields (`extra: "forbid"`). Unknown capabilities, invalid
enums, invalid licence states and inconsistent lifecycle/readiness states raise `ValidationError`
(or `ManifestValidationError` from the registry).

## Top-level fields

| Field | Type | Required | Notes |
| --- | --- | --- | --- |
| `schema_version` | `"1.0"` | yes | only `"1.0"` accepted |
| `engine_id` | string | yes | regex `^[a-z0-9][a-z0-9_\-]{1,63}$`, unique in registry |
| `name` | string | yes | min length 1 |
| `description` | string | no | default `""` |
| `repository` | `RepositoryInfo` | yes | see below |
| `classification` | `Classification` | yes | primary and secondary types |
| `lifecycle_status` | enum | yes (default `discovered`) | see lifecycle values |
| `evidence` | `EvidenceBlock` | yes | flags, derived level, sources |
| `capabilities` | list[str] | yes | must exist in capability catalogue and match declared inputs/outputs |
| `inputs` | list[str] | yes | tokens from `INPUT_FORMATS` |
| `outputs` | list[str] | yes | tokens from `OUTPUT_FORMATS` |
| `dependencies` | list[str] | no | documented external dependencies (models, APIs, runtimes) |
| `hardware` | `HardwareInfo` | no | `cpu`, `ram_gb_min`, `gpu_required`, `gpu_vram_gb_min`, `storage_gb_estimate`, `notes` |
| `audio` | `AudioInfo` | no | `native_tts`, `tts_bypassable`, `external_audio_supported`, `audio_export`, `notes` |
| `licensing` | `LicensingInfo` | no | see below |
| `integration` | `IntegrationInfo` | no | `adapter_status`, `adapter_id`, `limitations`, `notes` |
| `benchmarks` | list | no | embedded summaries (authoritative records live in the `benchmarks` table) |
| `notes` | list[str] | no | |
| `aliases` | list[str] | no | used to record duplicate/alternative names |
| `tags`, `aspect_ratios`, `frame_rates` | lists | no | |
| `alpha_support` | bool/null | no | only `true` when documented/verified |
| `editable_output` | bool/null | no | whether output is editable or render-only |
| `installed`, `available_for_selection`, `production_approved` | bool | no (default false) | execution readiness states |
| `estimated_cost_usd_per_minute`, `estimated_runtime_minutes` | float/null | no | null until measured |
| `explicit_compatibility` | dict[str, CompatibilityLevel] | no | manual declaration when documented |
| `incompatible_with` | list[str] | no | explicit exclusions; enforced after declarations |
| `visual_family`, `supported_styles` | legacy v0 metadata | no | retained from the previous mock schema |
| `adapter`, `spec_path`, `resources_path` | optional | no | legacy pointers |

## RepositoryInfo

`url` (https), `default_branch`, `commit` (7–40 lowercase hex or null; null because nothing is
cloned), `last_checked` (datetime), `exists`, `archived`, `fork`, `upstream_url`, `last_push_at`,
`stars`, `documentation_url`.

## Classification enums

Primary/secondary types: `production_engine`, `animation_engine`, `character_animation`,
`3d_scene_engine`, `explainer_engine`, `motion_graphics`, `image_story_engine`, `video_editor`,
`composition_engine`, `orchestration_engine`, `production_skill`, `rendering_framework`,
`media_infrastructure`.

## EvidenceBlock

Flags: `repository_verified`, `documentation_reviewed`, `licence_verified`,
`implementation_tested`, `integration_tested`, `benchmarked`. Each is independent.
`sources`: list of `{type, url, checked_at, note}` where type is one of `github_repo_api`,
`readme`, `license_file`, `manual`, `test_run`, `benchmark`, `documentation`.

`evidence_level` is derived from the flags by `derive_evidence_level`:

| Level | Required flags |
| --- | --- |
| `unverified` | none |
| `repository_confirmed` | repository_verified |
| `documentation_confirmed` | + documentation_reviewed |
| `licence_confirmed` | + licence_verified |
| `installation_tested` | + implementation_tested |
| `integration_tested` | + integration_tested |
| `benchmarked` | + benchmarked |

A declared `evidence_level` that does not equal the derived level is rejected:
evidence levels must not be conflated.

## Lifecycle values and consistency rules

`discovered`, `research_pending`, `evidence_verified`, `approved_for_testing`,
`installation_pending`, `installed`, `integration_pending`, `integrated`, `benchmarked`,
`rejected`, `deprecated`.

- `lifecycle_status` in `installed`, `integration_pending`, `integrated`, `benchmarked` forces
  `installed: true`; `installed: true` is rejected for any other lifecycle.
- `lifecycle_status: evidence_verified` requires `repository_verified` and
  `documentation_reviewed`; `approved_for_testing` requires `repository_verified`.
- `lifecycle_status: integrated` requires `evidence.integration_tested` and
  `integration.adapter_status` of `ready` or `installed`; `benchmarked` requires
  `evidence.benchmarked`.
- An installed lifecycle additionally requires either a non-`not_started` adapter status or
  `evidence.implementation_tested`.
- `available_for_selection: true` requires `installed: true`.
- `production_approved: true` requires `installed`, `available_for_selection`,
  `evidence.implementation_tested` and `evidence.integration_tested`.
- Capability existence is checked against the loaded capability catalogue at registration and
  seed load (`ManifestValidationError` lists unknown ids). Capability/format coherence (for
  example `mp4_output` with `mp4` in `outputs`) is curated in seed data and reviewed when adding
  an engine; it is not enforced automatically. Commercial-use policy for AGPL licences is also
  curated (`restricted`), not derived by the validator.

## LicensingInfo

- `repository_license`: normalised SPDX-like identifier from a fixed allowed set, or `unknown`.
  Aliases such as `mit`, `apache-2.0`, `noassertion` are normalised. Unknown strings are rejected.
- `commercial_use`: `allowed`, `restricted`, `prohibited`, `unknown`.
- `licence_source`, `licence_verified_at`: required when `evidence.licence_verified` is true.
- `asset_licences_reviewed` (bool, default false): third-party assets/models/APIs.
- `notes`: list[str].
- Rules: `licence_verified: true` requires a known licence plus source and date; a known
  `repository_license` requires `evidence.licence_verified: true` (otherwise use `unknown`);
  `repository_license: unknown` requires `commercial_use: unknown`; a known licence cannot be
  `commercial_use: unknown`; `commercial_use: allowed` is not accepted for AGPL/GPL/LGPL licences
  (they are at most `restricted`). `prohibited` is accepted only for `Proprietary`/`Other`.

## IntegrationInfo and AdapterStatus

`adapter_status`: `not_started`, `planned`, `in_progress`, `ready`, `installed`; optional
`adapter_id` referencing `data/adapters.json`.

## Validation entry points

`EngineManifest(**data)` enforces all of the above. `EngineRegistry.register` additionally checks
unique ids, capability existence against the loaded catalogue (raising `UnknownCapabilitiesError`
with the unknown ids) and strips `production_approved` from direct registration. `POST /api/engines`
returns 422 on validation errors, 409 on duplicate ids.

## Example (catalogue entry, abbreviated)

```json
{
  "schema_version": "1.0",
  "engine_id": "map-shorts",
  "name": "Map Shorts",
  "repository": {
    "url": "https://github.com/ozguryrr-design/map-shorts",
    "default_branch": "main", "commit": null, "last_checked": "2026-12-25T23:00:00Z",
    "exists": true, "archived": false, "fork": false
  },
  "classification": {"primary_type": "animation_engine", "secondary_types": []},
  "lifecycle_status": "evidence_verified",
  "evidence": {
    "repository_verified": true, "documentation_reviewed": true, "licence_verified": true,
    "implementation_tested": false, "integration_tested": false, "benchmarked": false,
    "evidence_level": "licence_confirmed",
    "sources": [{"type": "github_repo_api", "url": "https://api.github.com/repos/ozguryrr-design/map-shorts", "checked_at": "2026-12-25T23:00:00Z"}]
  },
  "capabilities": ["map_animation", "data_visualization", "rendering", "encoding", "script_input", "mp4_output"],
  "inputs": ["script", "text"],
  "outputs": ["mp4"],
  "licensing": {
    "repository_license": "MIT", "commercial_use": "allowed",
    "licence_source": "GitHub API license.spdx_id: MIT", "licence_verified_at": "2026-12-25T23:00:00Z",
    "asset_licences_reviewed": false
  },
  "integration": {"adapter_status": "not_started", "limitations": []},
  "installed": false, "available_for_selection": false, "production_approved": false
}
```

See the real record in `src/video_os/data/engines/catalogue.json` for the complete field set
(capabilities list above is illustrative, not exact).
