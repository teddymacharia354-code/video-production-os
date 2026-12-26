"""Channel management: independent channel profiles stored in the operations DB."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path

from sqlalchemy import select

from video_os.config import Settings
from video_os.core.schemas import ChannelProfile
from video_os.db import ChannelRow


class ChannelError(Exception):
    pass


class ChannelNotFound(ChannelError):
    pass


class ChannelService:
    def __init__(self, session_factory, settings: Settings):
        self._sf = session_factory
        self.settings = settings

    def templates(self) -> list[ChannelProfile]:
        out: list[ChannelProfile] = []
        folder = Path(self.settings.resolve_seed("channels"))
        if folder.exists():
            for path in sorted(folder.glob("*.json")):
                data = json.loads(path.read_text(encoding="utf-8"))
                data["is_template"] = True
                out.append(ChannelProfile(**data))
        return out

    def create_from_template(self, template_id: str, channel_id: str | None = None,
                             overrides: dict | None = None) -> ChannelProfile:
        for t in self.templates():
            if t.channel_id == template_id:
                data = t.model_dump()
                if channel_id:
                    data["channel_id"] = channel_id
                data["is_template"] = False
                if overrides:
                    data.update(overrides)
                return self.create(ChannelProfile(**data), allow_template=False)
        raise ChannelError(f"unknown channel template '{template_id}'")

    def create(self, profile: ChannelProfile | dict, allow_template: bool = False) -> ChannelProfile:
        p = profile if isinstance(profile, ChannelProfile) else ChannelProfile(**profile)
        if p.is_template and not allow_template:
            raise ChannelError("channel profiles created from templates must set is_template=false")
        with self._sf() as session:
            if session.get(ChannelRow, p.channel_id) is not None:
                raise ChannelError(f"channel '{p.channel_id}' already exists")
            session.add(ChannelRow(channel_id=p.channel_id, payload=p.model_dump(mode="json")))
            session.commit()
        return p

    def upsert(self, profile: ChannelProfile | dict) -> ChannelProfile:
        p = profile if isinstance(profile, ChannelProfile) else ChannelProfile(**profile)
        with self._sf() as session:
            row = session.get(ChannelRow, p.channel_id)
            if row is None:
                session.add(ChannelRow(channel_id=p.channel_id, payload=p.model_dump(mode="json")))
            else:
                row.payload = p.model_dump(mode="json")
                row.updated_at = datetime.now(timezone.utc)
            session.commit()
        return p

    def get(self, channel_id: str) -> ChannelProfile:
        with self._sf() as session:
            row = session.get(ChannelRow, channel_id)
            if row is None:
                raise ChannelNotFound(f"unknown channel '{channel_id}'")
            return ChannelProfile(**row.payload)

    def list(self) -> list[ChannelProfile]:
        with self._sf() as session:
            rows = session.execute(select(ChannelRow).order_by(ChannelRow.channel_id)).scalars().all()
            return [ChannelProfile(**r.payload) for r in rows]

    def ensure_templates(self) -> list[ChannelProfile]:
        """Create demo channels from templates when they do not exist yet (no overwrite)."""
        created = []
        for t in self.templates():
            try:
                self.get(t.channel_id)
            except ChannelNotFound:
                data = t.model_dump()
                data["is_template"] = False
                created.append(self.create(ChannelProfile(**data)))
        return created
