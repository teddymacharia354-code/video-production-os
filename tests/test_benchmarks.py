"""Benchmark record, storage and comparison tests."""

from __future__ import annotations

import pytest
from pydantic import ValidationError

from video_os.core.benchmarks import BenchmarkError, BenchmarkService
from video_os.core.manifest import BenchmarkRecord
from video_os.core.registry import RegistryError


def test_null_benchmark_record_is_stored_honestly(container):
    rec = container.benchmarks.record("mock_manim", {"scenario": "dry run", "environment": "local_cpu"})
    assert rec.benchmark_id
    assert rec.engine_id == "mock_manim"
    assert rec.render_time_seconds is None
    assert rec.peak_ram_mb is None
    assert rec.gpu_utilization_pct is None
    assert rec.estimated_cost_usd is None
    assert rec.quality_assessment is None
    fetched = container.benchmarks.get(rec.benchmark_id)
    assert fetched.benchmark_id == rec.benchmark_id
    assert fetched.render_time_seconds is None


def test_unknown_engine_benchmark_is_rejected(container):
    with pytest.raises(RegistryError):
        container.benchmarks.record("does-not-exist", {"scenario": "x"})


def test_benchmark_validation_rejects_invalid_values():
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="x", render_time_seconds=-0.1)
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="x", cpu_utilization_pct=101)
    with pytest.raises(ValidationError):
        BenchmarkRecord(scenario="x", environment="unknown_hardware")


def test_comparison_only_within_same_environment(container):
    a = container.benchmarks.record("mock_manim", {"scenario": "a", "environment": "local_cpu",
                                                   "render_time_seconds": 12.5})
    b = container.benchmarks.record("mock_manim", {"scenario": "b", "environment": "local_cpu",
                                                   "render_time_seconds": 11.0})
    cmp_same = BenchmarkService.compare([a, b])
    assert cmp_same["comparable"] is True
    assert cmp_same["environments"] == ["local_cpu"]

    c = container.benchmarks.record("mock_manim", {"scenario": "c", "environment": "ec2_gpu",
                                                   "render_time_seconds": 3.0})
    cmp_mixed = BenchmarkService.compare([a, c])
    assert cmp_mixed["comparable"] is False
    assert "not directly equivalent" in cmp_mixed["reason"] or "must not be compared" in cmp_mixed["reason"]
    assert len(cmp_mixed["groups"]) == 2

    empty = BenchmarkService.compare([])
    assert empty["comparable"] is False


def test_list_filters(container):
    container.benchmarks.record("mock_manim", {"scenario": "cpu", "environment": "local_cpu"})
    container.benchmarks.record("mock_blender_cinematic", {"scenario": "gpu", "environment": "ec2_gpu"})
    assert len(container.benchmarks.list()) == 2
    assert len(container.benchmarks.list(engine_id="mock_manim")) == 1
    assert len(container.benchmarks.list(environment="ec2_gpu")) == 1
    with pytest.raises(BenchmarkError):
        container.benchmarks.get("missing-benchmark")
