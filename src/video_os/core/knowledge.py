"""Progressive engine knowledge loading.

Level 1: compact registry entry (always cheap; used during selection)
Level 2: engine specification markdown (loaded only for shortlisted engines)
Level 3: full engine resources folder (loaded only for install/debug/execution)
"""

from __future__ import annotations

from pathlib import Path
from typing import Optional

from video_os.config import Settings
from video_os.core.registry import EngineRegistry


class KnowledgeError(Exception):
    pass


class KnowledgeLoader:
    def __init__(self, registry: EngineRegistry, settings: Settings):
        self.registry = registry
        self.settings = settings

    def level1(self, engine_ids: Optional[list[str]] = None) -> list[dict]:
        engines = self.registry.list()
        if engine_ids is not None:
            wanted = set(engine_ids)
            engines = [e for e in engines if e.engine_id in wanted]
        return [e.level1_compact() for e in engines]

    def _safe_path(self, relative: str) -> Path:
        base = Path(self.settings.data_dir).resolve()
        seed_base = self.settings.seed_dir.resolve()
        for root in (base, seed_base):
            candidate = (root / relative).resolve()
            if str(candidate).startswith(str(root)) and candidate.exists():
                return candidate
        raise KnowledgeError(f"knowledge resource not found: {relative}")

    def level2(self, engine_id: str) -> str:
        m = self.registry.get(engine_id)
        if m.spec_path:
            try:
                p = self._safe_path(m.spec_path)
                if p.is_file():
                    return p.read_text(encoding="utf-8")
            except KnowledgeError:
                pass
        # Synthesised fallback spec from manifest fields only.
        lines = [
            f"# {m.name} ({m.engine_id})",
            "",
            m.description,
            "",
            "## Capabilities",
            ", ".join(m.capabilities) or "(none declared)",
            "## Limitations",
            *([f"- {x}" for x in m.integration.limitations] or ["- (none declared)"]),
            "## Notes",
            *([f"- {x}" for x in m.notes] or ["- (none)"]),
            "",
            "No Level-2 specification file is present. Add one and set `spec_path` in the manifest.",
        ]
        return "\n".join(lines)

    def level3(self, engine_id: str) -> dict:
        m = self.registry.get(engine_id)
        if not m.resources_path:
            return {"engine_id": engine_id, "resources_path": None, "files": []}
        try:
            root = self._safe_path(m.resources_path)
        except KnowledgeError:
            return {"engine_id": engine_id, "resources_path": m.resources_path, "files": [], "missing": True}
        if root.is_file():
            return {"engine_id": engine_id, "resources_path": m.resources_path,
                    "files": [{"path": root.name, "size": root.stat().st_size}]}
        files = []
        for p in sorted(root.rglob("*")):
            if p.is_file():
                files.append({"path": str(p.relative_to(root)), "size": p.stat().st_size})
        return {"engine_id": engine_id, "resources_path": m.resources_path, "files": files}

    def level3_read(self, engine_id: str, relative_file: str) -> str:
        m = self.registry.get(engine_id)
        if not m.resources_path:
            raise KnowledgeError("engine has no resources_path")
        root = self._safe_path(m.resources_path)
        target = (root / relative_file).resolve()
        if not str(target).startswith(str(root.resolve())):
            raise KnowledgeError("path escapes engine resources folder")
        if not target.is_file():
            raise KnowledgeError(f"resource file not found: {relative_file}")
        return target.read_text(encoding="utf-8", errors="replace")
