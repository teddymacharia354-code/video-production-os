# Benchmarking Interface

Implemented by `BenchmarkRecord` (`src/video_os/core/manifest.py`), `BenchmarkService`
(`src/video_os/core/benchmarks.py`) and the `benchmarks` table. **No real benchmark values exist
and none were fabricated.** Every unmeasured field is `null`.

## Record fields

Identity: `benchmark_id` (generated `bench_<10 hex>` if omitted), `engine_id`, `engine_version`,
`commit` (7–40 lowercase hex or null).

Scenario: `scenario` (text), `environment` (`local_cpu | ec2_cpu | ec2_gpu | kaggle_gpu | other`),
`hardware_environment` (free text, for example CPU/GPU model, RAM), `measured_at` (defaults to now
when recorded), `notes`.

Measurements (all optional / nullable): `input_dimensions`, `output_dimensions`,
`media_duration_seconds`, `fps`, `render_time_seconds`, `peak_ram_mb`, `cpu_utilization_pct`,
`gpu_utilization_pct`, `vram_mb`, `disk_usage_mb`, `failure_rate`, `quality_assessment`,
`estimated_cost_usd`.

Validation: numeric measurements must be >= 0; percentages (`cpu_utilization_pct`,
`gpu_utilization_pct`, `failure_rate`) must be 0–100; invalid values return 422 from the API.

## Recording and reading

- `container.benchmarks.record(engine_id, record_dict_or_model)` — unknown engine raises
  `RegistryError`; returns the stored record with assigned `benchmark_id`.
- `container.benchmarks.list(engine_id=None, environment=None)`, `get(benchmark_id)`.
- `POST /api/engines/{id}/benchmarks` (admin) body = record fields, for example
  `{"scenario": "dry run", "environment": "local_cpu"}` — records a null-valued placeholder honest
  about not being measured.
- `GET /api/engines/{id}/benchmarks`, `GET /api/benchmarks?engine_id=&environment=` (includes
  `comparison`).
- CLI: none dedicated; use the API or Python service. Exports include stored benchmarks.
- Graph: `ENGINE_HAS_BENCHMARK` edges are added to the projection when the graph is refreshed.

## Comparison rules

`BenchmarkService.compare(records)`:

- empty list → `comparable: false, reason: "no benchmark records supplied"`.
- one environment → `comparable: true`, `environments: [env]`, grouped `benchmark_ids`.
- multiple environments → `comparable: false`, grouped by environment, `reason` states records
  "must not be compared as directly equivalent", plus a warning to compare only within one
  environment or normalise with measured cost/time ratios.

`GET /api/benchmarks` computes this comparison over the filtered records. The dashboard shows
records with "not measured" for nulls.

## How to benchmark an engine later

1. Install the engine locally or on an approved temporary environment (never silently consume
   cloud credits).
2. Record engine version and commit, scenario, input/output dimensions, duration, hardware.
3. Measure render time, peak RAM, CPU/GPU utilisation, VRAM, disk usage, failure rate, quality
   assessment, estimated cost.
4. Post the record with the matching `environment` value. Use `ec2_cpu`/`ec2_gpu` only for
   temporary EC2 runs actually performed.
5. Compare only records from the same environment.
6. Advance the engine to `benchmarked` via lifecycle only when benchmark evidence exists and the
   `evidence.benchmarked` flag is set by the registry; benchmark records alone do not set
   lifecycle.

## Current state

- Catalogue engines: no benchmark records; `benchmarked: false`.
- Mock engines: no benchmark records.
- Tests cover null-valued records, validation failures, unknown engine rejection, filtering and
  same/different-environment comparison. They do not measure any engine.
