"""Benchmark records and comparison interface.

Nothing is fabricated: unmeasured fields stay null. Results from different
hardware environments are never treated as directly equivalent.
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy import select

from video_os.core.manifest import BenchmarkRecord
from video_os.db import BenchmarkRow


class BenchmarkError(Exception):
    pass


class BenchmarkService:
    def __init__(self, session_factory, registry=None):
        self._sf = session_factory
        self.registry = registry

    def record(self, engine_id: str, record: BenchmarkRecord | dict) -> BenchmarkRecord:
        rec = record if isinstance(record, BenchmarkRecord) else BenchmarkRecord(**record)
        if self.registry is not None:
            self.registry.get(engine_id)  # raises for unknown engines
        import uuid

        data = rec.model_dump(mode="json")
        data["engine_id"] = engine_id
        data["benchmark_id"] = rec.benchmark_id or f"bench_{uuid.uuid4().hex[:10]}"
        data["measured_at"] = (rec.measured_at or datetime.now(timezone.utc)).isoformat() if isinstance(
            rec.measured_at, datetime) else data.get("measured_at")
        with self._sf() as session:
            session.add(BenchmarkRow(
                benchmark_id=data["benchmark_id"], engine_id=engine_id,
                environment=data["environment"], payload=data,
            ))
            session.commit()
        return BenchmarkRecord(**data)

    def list(self, engine_id: Optional[str] = None, environment: Optional[str] = None) -> list[BenchmarkRecord]:
        with self._sf() as session:
            stmt = select(BenchmarkRow).order_by(BenchmarkRow.id)
            if engine_id:
                stmt = stmt.where(BenchmarkRow.engine_id == engine_id)
            if environment:
                stmt = stmt.where(BenchmarkRow.environment == environment)
            rows = session.execute(stmt).scalars().all()
            return [BenchmarkRecord(**r.payload) for r in rows]

    def get(self, benchmark_id: str) -> BenchmarkRecord:
        with self._sf() as session:
            row = session.execute(
                select(BenchmarkRow).where(BenchmarkRow.benchmark_id == benchmark_id)
            ).scalars().first()
            if row is None:
                raise BenchmarkError(f"unknown benchmark '{benchmark_id}'")
            return BenchmarkRecord(**row.payload)

    @staticmethod
    def compare(records: list[BenchmarkRecord]) -> dict[str, Any]:
        """Report whether records can be compared and group them by environment."""
        if not records:
            return {"comparable": False, "reason": "no benchmark records supplied", "groups": []}
        environments = sorted({r.environment for r in records})
        groups: dict[str, list[str]] = {}
        for r in records:
            groups.setdefault(r.environment, []).append(r.benchmark_id or "(unsaved)")
        comparable = len(environments) == 1
        result: dict[str, Any] = {
            "comparable": comparable,
            "environments": environments,
            "groups": [{"environment": env, "benchmark_ids": ids} for env, ids in groups.items()],
        }
        if not comparable:
            result["reason"] = (
                "Benchmark records come from different hardware environments ("
                + ", ".join(environments)
                + "). They must not be compared as directly equivalent."
            )
            result["warnings"] = [
                "Compare only within one environment, or normalise with measured cost/time ratios."
            ]
        else:
            result["reason"] = f"all records come from one environment ({environments[0]})"
        return result
