"""Adapter registry: conversion and bridge adapters that change compatibility levels."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from typing import Literal, Optional

from pydantic import BaseModel, Field, field_validator
from sqlalchemy import select

from video_os.config import Settings
from video_os.core import formats as fmt
from video_os.db import AdapterRow


class AdapterDefinition(BaseModel):
    adapter_id: str
    name: str
    description: str = ""
    kind: Literal["conversion", "bridge"] = "conversion"
    from_formats: list[str] = Field(default_factory=list)
    accepts_as: list[str] = Field(default_factory=list)
    status: Literal["available", "unavailable", "planned"] = "planned"
    evidence: str = ""

    @field_validator("from_formats")
    @classmethod
    def _check_from(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_output_tokens(v)
        if bad:
            raise ValueError(f"unknown source format token(s): {bad}")
        return v

    @field_validator("accepts_as")
    @classmethod
    def _check_accepts(cls, v: list[str]) -> list[str]:
        bad = fmt.validate_input_tokens(v)
        if bad:
            raise ValueError(f"unknown accepted input token(s): {bad}")
        return v


class AdapterRegistry:
    def __init__(self, session_factory, settings: Settings):
        self._sf = session_factory
        self.settings = settings

    def load_seed(self, reset: bool = False) -> int:
        path = self.settings.resolve_seed("adapters.json")
        if not path.exists():
            return 0
        rows = json.loads(path.read_text(encoding="utf-8"))
        count = 0
        with self._sf() as session:
            for raw in rows:
                d = AdapterDefinition(**raw)
                existing = session.get(AdapterRow, d.adapter_id)
                if existing is not None and not reset:
                    continue
                if existing is None:
                    session.add(AdapterRow(adapter_id=d.adapter_id, payload=d.model_dump(mode="json"), status=d.status))
                else:
                    existing.payload = d.model_dump(mode="json")
                    existing.status = d.status
                count += 1
            session.commit()
        return count

    def register(self, definition: AdapterDefinition | dict, replace: bool = True) -> AdapterDefinition:
        d = definition if isinstance(definition, AdapterDefinition) else AdapterDefinition(**definition)
        with self._sf() as session:
            existing = session.get(AdapterRow, d.adapter_id)
            if existing is not None and not replace:
                raise ValueError(f"adapter '{d.adapter_id}' already exists")
            if existing is None:
                session.add(AdapterRow(adapter_id=d.adapter_id, payload=d.model_dump(mode="json"), status=d.status))
            else:
                existing.payload = d.model_dump(mode="json")
                existing.status = d.status
                existing.updated_at = datetime.now(timezone.utc)
            session.commit()
        return d

    def set_status(self, adapter_id: str, status: str) -> AdapterDefinition:
        if status not in {"available", "unavailable", "planned"}:
            raise ValueError("status must be available, unavailable or planned")
        with self._sf() as session:
            row = session.get(AdapterRow, adapter_id)
            if row is None:
                raise KeyError(f"unknown adapter '{adapter_id}'")
            payload = dict(row.payload)
            payload["status"] = status
            row.payload = payload
            row.status = status
            session.commit()
            return AdapterDefinition(**payload)

    def get(self, adapter_id: str) -> AdapterDefinition:
        with self._sf() as session:
            row = session.get(AdapterRow, adapter_id)
            if row is None:
                raise KeyError(f"unknown adapter '{adapter_id}'")
            return AdapterDefinition(**row.payload)

    def list(self, status: Optional[str] = None) -> list[AdapterDefinition]:
        with self._sf() as session:
            rows = session.execute(select(AdapterRow).order_by(AdapterRow.adapter_id)).scalars().all()
            out = [AdapterDefinition(**r.payload) for r in rows]
        if status is not None:
            out = [a for a in out if a.status == status]
        return out
