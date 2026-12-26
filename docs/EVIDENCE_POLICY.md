# Evidence and Licence Verification Policy

## Principles

- Evidence is tracked per engine and never conflated across levels.
- A repository existing is not proof of functionality. A README claim is not a test result.
- No engine is marked installed, tested, integrated, benchmarked or compatible without evidence.
- Unknown information is recorded as unknown and lowers confidence; it is never silently assumed.
- Commercial rights are never inferred from a README badge or from a detected SPDX id alone; the
  licence file and third-party assets/dependencies must be inspected.

## Evidence levels

`unverified` → `repository_confirmed` → `documentation_confirmed` → `licence_confirmed` →
`installation_tested` → `integration_tested` → `benchmarked`.

Flags: `repository_verified`, `documentation_reviewed`, `licence_verified`,
`implementation_tested`, `integration_tested`, `benchmarked`. The level is derived from flags and
the manifest validator rejects any declared level that does not equal the derived one. A project
can be `documentation_confirmed` with an unverified licence (`remotion-skills`).

## What each flag means here

| Flag | Evidence required | Current catalogue status |
| --- | --- | --- |
| `repository_verified` | GitHub API metadata: exists, archived, fork, default branch, last push, stars; recorded in `research/` | true for all 27 (checked 2026-12-25) |
| `documentation_reviewed` | README excerpt read to confirm identity and documented functionality; capabilities inferred conservatively | true for all 27 |
| `licence_verified` | GitHub API SPDX plus LICENSE file inspection where available | true for 26; false for `remotion-skills` |
| `implementation_tested` | Repository code installed and run locally in this project | false for all catalogue entries (9 mocks true) |
| `integration_tested` | An end-to-end integration test with another component passed and recorded | false for all catalogue entries (9 mocks true) |
| `benchmarked` | Real measurements recorded in the benchmark table | false everywhere; no benchmark values exist |

Each engine records: repository URL, existence, last verification date, default branch, commit
(null: nothing cloned, no commit inspected), repository activity (`last_push_at`, `stars`),
archived status, documentation URL, licence name and source, licence verification date,
commercial-use status, external model/API dependencies (`dependencies`, audio notes), third-party
asset licensing status (`asset_licences_reviewed: false` everywhere), documented hardware
requirements (nullable), and actual test results (none for catalogue engines).

## Licence rules

- Licences are normalised to a fixed allowed set; unknown strings are rejected. `NOASSERTION` /
  `none` map to `unknown`.
- `repository_license: unknown` requires `commercial_use: unknown`, no `licence_verified_at`, and
  `licence_verified: false`.
- Any known licence requires `licence_verified: true` with `licence_source` and
  `licence_verified_at`; evidence and licensing are cross-validated.
- Global AGPL engines (`openchatcut`, `openmontage`, `pireel`) are `restricted` with a
  legal-review note; compatibility in commercial mode adds a limitation and recipes add a
  "legal review is required" note.
- `remotion-skills`: GitHub API returns no licence and no LICENSE file was found. Kept `unknown`;
  evidence level `documentation_confirmed`; outputs are empty rather than invented; excluded by
  `require_verified_licence` queries and downgraded to `unknown` compatibility in commercial mode.
- `claude-3d-animated-shorts` and `paint-mv-skills`: API reported NOASSERTION/none; their LICENSE
  files were inspected and confirm MIT, so they are recorded as MIT with a `license_file` source.
- Third-party assets, downloaded models and external API terms were **not** reviewed for any
  engine; every entry carries `asset_licences_reviewed: false` and a note saying so.

## Adding new evidence

1. Append an `EvidenceSource` (`type`, `url`, `checked_at`, `note`) to the manifest.
2. Update flags via `EngineRegistry.update_evidence` / `record_tests` (or manifest edit), letting
   the registry re-derive the level.
3. Lifecycle only advances through allowed transitions (`update_lifecycle`), and production
   approval additionally requires installed + available + implementation + integration tested.
4. Never edit `evidence_level` directly to a value not supported by flags.

## Lifecycle vs evidence

Lifecycle (`discovered` … `benchmarked`, `rejected`, `deprecated`) tracks workflow position.
Evidence tracks what is known. Execution readiness (`installed`, `available_for_selection`,
`production_approved`) tracks whether the Production Director may use the engine. The three are
validated for consistency but remain distinct in API responses and dashboard badges.

## Compatibility and evidence

- If either engine is not repository/documentation verified, pair compatibility is downgraded to
  `unknown` (the raw format result is still shown as `raw_format_compatibility`).
- No pair is considered proven without a direction-specific integration test record; a passed
  test sets `test_status: passed` and adds a limitation note, while evidence level remains based on
  the engine flags.
- Benchmark results are only comparable within the same environment
  (`local_cpu | ec2_cpu | ec2_gpu | kaggle_gpu | other`); mixed-environment comparison returns
  `comparable: false`.
