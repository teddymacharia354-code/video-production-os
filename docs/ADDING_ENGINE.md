# Adding a New Engine

For adding a capability first, see [CAPABILITY_TAXONOMY.md](CAPABILITY_TAXONOMY.md).

## 1. Verify the source before writing anything

Record evidence first (see [EVIDENCE_POLICY.md](EVIDENCE_POLICY.md)):

- Check the exact repository URL (HTTP status, redirects, canonical owner/name). A different URL
  is only added as a separate record or explicitly recorded as unresolved; never silently
  substitute another project.
- Capture GitHub API metadata: `exists`, `archived`, `fork`, `default_branch`, `pushed_at`,
  `stargazers_count`, detected `license.spdx_id`.
- Read the README to confirm project identity and documented functionality.
- Inspect the actual LICENSE file (and third-party assets/models/APIs) before claiming a licence
  or commercial rights. NOASSERTION/none means `unknown` unless the file proves otherwise.
- Decide canonicality: duplicates/forks resolve to one canonical record (record aliases and
  `repository.fork`/`upstream_url`); projects with materially different functionality stay separate.
- Store raw evidence (for example under `research/`) and cite sources in the manifest.

Do not clone or install the repository as part of adding a catalogue record.

## 2. Write the manifest

Create a JSON object matching schema 1.0 ([MANIFEST_SCHEMA.md](MANIFEST_SCHEMA.md)). Minimal
honest catalogue entry:

```json
{
  "schema_version": "1.0",
  "engine_id": "my-new-engine",
  "name": "My New Engine",
  "repository": {
    "url": "https://github.com/owner/repo",
    "default_branch": "main",
    "commit": null,
    "last_checked": "2026-12-25T23:00:00Z",
    "exists": true,
    "archived": false,
    "fork": false,
    "last_push_at": "2026-11-01T12:00:00Z",
    "stars": 42,
    "documentation_url": "https://github.com/owner/repo#readme"
  },
  "classification": {"primary_type": "animation_engine", "secondary_types": []},
  "lifecycle_status": "evidence_verified",
  "evidence": {
    "repository_verified": true,
    "documentation_reviewed": true,
    "licence_verified": true,
    "implementation_tested": false,
    "integration_tested": false,
    "benchmarked": false,
    "evidence_level": "licence_confirmed",
    "sources": [
      {"type": "github_repo_api", "url": "https://api.github.com/repos/owner/repo", "checked_at": "2026-12-25T23:00:00Z", "note": "Metadata checked."},
      {"type": "readme", "url": "https://github.com/owner/repo#readme", "checked_at": "2026-12-25T23:00:00Z", "note": "README excerpt reviewed."},
      {"type": "license_file", "url": "https://github.com/owner/repo/blob/main/LICENSE", "checked_at": "2026-12-25T23:00:00Z", "note": "LICENSE text inspected."}
    ]
  },
  "capabilities": ["2d_character_animation", "rendering", "encoding", "script_input", "mp4_output"],
  "inputs": ["script"],
  "outputs": ["mp4"],
  "dependencies": [],
  "hardware": {"cpu": "unknown", "ram_gb_min": null, "gpu_required": null, "gpu_vram_gb_min": null, "storage_gb_estimate": null, "notes": []},
  "audio": {"native_tts": null, "tts_bypassable": null, "external_audio_supported": null, "audio_export": [], "notes": []},
  "licensing": {
    "repository_license": "MIT",
    "commercial_use": "allowed",
    "licence_source": "GitHub API license.spdx_id: MIT; LICENSE file inspected",
    "licence_verified_at": "2026-12-25T23:00:00Z",
    "asset_licences_reviewed": false,
    "notes": ["Third-party assets not reviewed."]
  },
  "integration": {"adapter_status": "not_started", "limitations": []},
  "benchmarks": [],
  "notes": ["Capabilities inferred from README excerpt; confirm before integration."],
  "installed": false,
  "available_for_selection": false,
  "production_approved": false
}
```

If the licence is unknown, set `repository_license: "unknown"`, `commercial_use: "unknown"`,
`licence_verified: false`, no `licence_verified_at`, and evidence level reflects only the verified
flags (for example `documentation_confirmed`).

## 3. Add the record

Options:

- Add the JSON object to `src/video_os/data/engines/catalogue.json` and run:
  `PYTHONPATH=src .venv/bin/python -m video_os.cli seed`
  (Existing rows are skipped unless `--reset`; `--reset` overwrites operator state changes.)
- Or register through the API: `POST /api/engines` with the manifest body (admin; returns 422 on
  schema/capability errors, 409 on duplicate id; `production_approved` is stripped on registration).

The registry validates unknown capabilities against `capabilities.json` and rejects capability
ids containing characters outside lowercase snake_case.

## 4. Lifecycle from evidence to production

Transitions are enforced by `LIFECYCLE_TRANSITIONS` in `src/video_os/core/registry.py`:

- `discovered -> research_pending | evidence_verified | rejected`
- `research_pending -> evidence_verified | rejected`
- `evidence_verified -> approved_for_testing | installation_pending | rejected | deprecated`
- `approved_for_testing -> installation_pending | installed | rejected`
- `installation_pending -> installed | rejected`
- `installed -> integration_pending | rejected | deprecated`
- `integration_pending -> integrated | rejected`
- `integrated -> benchmarked | deprecated`
- `benchmarked -> deprecated`
- `rejected -> discovered | research_pending`
- `deprecated -> research_pending`

`POST /api/engines/{id}/lifecycle` (admin) or `EngineRegistry.update_lifecycle` enforces these and
records a lifecycle event. Key helper transitions:

- `record_tests(engine_id, implementation_passed, integration_passed=None)` sets test flags and
  re-derives evidence; it never advances lifecycle beyond moving installed/integration_pending to
  integration_pending when both tests pass.
- `mark_installed(engine_id)` requires adapter status ready/installed or recorded implementation
  test evidence.
- `set_available(engine_id, True)` requires installed.
- `approve_production(engine_id)` requires installed + available + implementation_tested +
  integration_tested; revoking approval is `revoke_production`.

## 5. Add to recipes, adapters, docs and export

- Implement or register an adapter before relying on pair compatibility
  ([ADAPTERS.md](ADAPTERS.md)); update `data/adapters.json` if a reusable adapter applies.
- Add recipe stages only after engines exist and validate them with `recipe validate`.
- Refresh `exports/catalogue.json` with `python -m video_os.cli export` (it lives in git and should
  stay in sync).
- Add tests (manifest, catalogue honesty, compatibility or recipe coverage as applicable) and run
  `PYTHONPATH=src:. .venv/bin/pytest -q`.
- Never mark `implementation_tested`/`integration_tested`/`benchmarked` from a README claim; only
  from an executed test in this project. Benchmark fields stay `null` until measured.
