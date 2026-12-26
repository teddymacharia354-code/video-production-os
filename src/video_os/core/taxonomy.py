"""Normalised capability catalogue.

Capabilities are data, not code: the seed taxonomy lives in `data/capabilities.json`
and extra capabilities can be added in `VIDEO_OS_HOME/data/capabilities.json` or at
runtime through `CapabilityCatalogue.add()` without changing application code.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Optional

from pydantic import BaseModel, Field, field_validator


class CapabilityDefinition(BaseModel):
    capability_id: str
    category: str
    description: str
    verification_requirements: list[str] = Field(default_factory=list)

    @field_validator("capability_id")
    @classmethod
    def _check_id(cls, v: str) -> str:
        import re

        if not re.match(r"^[a-z0-9][a-z0-9_]{1,63}$", v):
            raise ValueError("capability_id must be lowercase snake_case (2-64 chars)")
        return v


class UnknownCapabilitiesError(Exception):
    def __init__(self, unknown: list[str]):
        self.unknown = unknown
        super().__init__(f"unknown capabilities: {sorted(unknown)}")


class CapabilityCatalogue:
    CATEGORIES = ("visual_creation", "editing_composition", "input_output", "custom")

    def __init__(self, definitions: Optional[list[CapabilityDefinition]] = None):
        self._defs: dict[str, CapabilityDefinition] = {}
        for d in definitions or []:
            self.add(d)

    @classmethod
    def load(cls, settings=None) -> "CapabilityCatalogue":
        """Load packaged taxonomy, then merge local overrides/additions from data_dir."""
        base_defs: list[CapabilityDefinition] = []
        if settings is not None:
            seed = settings.resolve_seed("capabilities.json")
            local = Path(settings.data_dir) / "capabilities.json"
        else:
            seed = Path(__file__).resolve().parent.parent / "data" / "capabilities.json"
            local = None
        if seed.exists():
            base_defs = [CapabilityDefinition(**x) for x in json.loads(seed.read_text(encoding="utf-8"))]
        cat = cls(base_defs)
        if local is not None and local.exists():
            try:
                same = local.resolve() == seed.resolve()
            except OSError:
                same = False
            if not same:
                for x in json.loads(local.read_text(encoding="utf-8")):
                    cat.add(CapabilityDefinition(**x))
        return cat

    def add(self, definition: CapabilityDefinition | dict) -> CapabilityDefinition:
        d = definition if isinstance(definition, CapabilityDefinition) else CapabilityDefinition(**definition)
        if d.category not in self.CATEGORIES:
            raise ValueError(f"unknown capability category '{d.category}'; allowed: {self.CATEGORIES}")
        self._defs[d.capability_id] = d
        return d

    def exists(self, capability_id: str) -> bool:
        return capability_id in self._defs

    def get(self, capability_id: str) -> CapabilityDefinition:
        if capability_id not in self._defs:
            raise KeyError(f"unknown capability '{capability_id}'")
        return self._defs[capability_id]

    def list(self, category: Optional[str] = None) -> list[CapabilityDefinition]:
        items = sorted(self._defs.values(), key=lambda d: (d.category, d.capability_id))
        if category is not None:
            items = [d for d in items if d.category == category]
        return items

    def ids(self) -> set[str]:
        return set(self._defs)

    def validate_ids(self, capability_ids: list[str]) -> list[str]:
        """Return the unknown ids (empty list when all are known)."""
        return [c for c in capability_ids if c not in self._defs]

    def require_known(self, capability_ids: list[str]) -> None:
        unknown = self.validate_ids(capability_ids)
        if unknown:
            raise UnknownCapabilitiesError(unknown)

    def search(self, keyword: str) -> list[CapabilityDefinition]:
        q = keyword.strip().lower()
        if not q:
            return self.list()
        return [d for d in self.list() if q in d.capability_id or q in d.description.lower() or q in d.category]

    def export(self) -> list[dict]:
        return [d.model_dump() for d in self.list()]
