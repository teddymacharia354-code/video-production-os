"""Private, channel-scoped storage for validated media and production artifacts."""

import base64
import hashlib
import shutil
from pathlib import Path
from uuid import uuid4

import av

from sqlalchemy import select
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy.types import BigInteger, String

from video_os.db import Base


class AssetRow(Base):
    __tablename__ = "assets"
    asset_id: Mapped[str] = mapped_column(String(32), primary_key=True)
    channel_id: Mapped[str] = mapped_column(String(80), index=True)
    name: Mapped[str] = mapped_column(String(250))
    mime: Mapped[str] = mapped_column(String(80))
    size: Mapped[int] = mapped_column(BigInteger)
    sha256: Mapped[str] = mapped_column(String(64))
    key: Mapped[str] = mapped_column(String(240), unique=True)


class ArchiveError(Exception):
    pass


MAX_ASSET_BYTES = 64 * 1024 * 1024
MEDIA = {"image/png": ".png", "image/jpeg": ".jpg", "audio/wav": ".wav", "audio/flac": ".flac",
         "audio/mpeg": ".mp3", "video/mp4": ".mp4", "application/json": ".json"}


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


def probe_media(path: Path) -> dict:
    try:
        with av.open(str(path), options={"protocol_whitelist": "file"}, timeout=(5, 10)) as media:
            streams = []
            for stream in media.streams:
                if stream.type not in {"video", "audio", "subtitle"}:
                    continue
                stream_info = {"codec_type": stream.type, "codec_name": stream.codec_context.name}
                if stream.type == "video":
                    stream_info.update(width=stream.width, height=stream.height)
                streams.append(stream_info)
            duration = float(media.duration or 0) / av.time_base
            return {"streams": streams, "format": {"format_name": media.format.name, "duration": duration}}
    except (av.FFmpegError, OSError, ValueError):
        raise ArchiveError("The media could not be read.") from None


def inspect_upload(path: Path, mime: str) -> None:
    if mime in {"image/png", "image/jpeg"}:
        from PIL import Image, UnidentifiedImageError

        try:
            with Image.open(path) as image:
                expected = "PNG" if mime == "image/png" else "JPEG"
                if image.format != expected or image.width * image.height > 24_000_000:
                    raise ArchiveError("Image type or dimensions are invalid.")
                image.verify()
        except (UnidentifiedImageError, OSError, SyntaxError, Image.DecompressionBombError):
            raise ArchiveError("The image could not be validated.") from None
        return

    accepted = {"audio/wav": ("wav", "audio"), "audio/mpeg": ("mp3", "audio"), "audio/flac": ("flac", "audio"),
                "video/mp4": ("mp4", "video")}
    if mime not in accepted:
        raise ArchiveError("Upload PNG, JPEG, WAV, MP3 or MP4 media.")
    fmt, stream_type = accepted[mime]
    media = probe_media(path)
    formats = media.get("format", {}).get("format_name", "").split(",")
    if fmt not in formats or not any(s["codec_type"] == stream_type for s in media.get("streams", [])):
        raise ArchiveError("The file content does not match its media type.")


class Archive:
    def __init__(self, sessions, directory: Path, bucket: str | None = None, region: str | None = None):
        self.sessions = sessions
        self.directory = directory
        self.bucket = bucket
        self.client = None
        if bucket is not None:
            import boto3
            from botocore.config import Config

            self.client = boto3.client("s3", region_name=region, config=Config(
                connect_timeout=5, read_timeout=30, retries={"max_attempts": 2}
            ))

    @staticmethod
    def public(asset: AssetRow) -> dict:
        return {key: getattr(asset, key) for key in ("asset_id", "channel_id", "name", "mime", "size", "sha256")}

    def get(self, channel_id: str, asset_id: str) -> AssetRow:
        with self.sessions() as session:
            row = session.get(AssetRow, asset_id)
            if row is None or row.channel_id != channel_id:
                raise ArchiveError("Asset was not found in this channel.")
            return row

    def list(self, channel_id: str) -> list[dict]:
        with self.sessions() as session:
            rows = session.scalars(select(AssetRow).where(AssetRow.channel_id == channel_id).limit(250))
            return [self.public(row) for row in rows]

    def publish(self, channel_id: str, name: str, mime: str, source: Path, *, verified_upload=False) -> dict:
        size = source.stat().st_size
        if not size or size > MAX_ASSET_BYTES:
            raise ArchiveError("Assets must be between 1 byte and 64 MiB.")
        if verified_upload:
            inspect_upload(source, mime)
        asset_id = uuid4().hex
        key = f"assets/{channel_id}/{asset_id}{MEDIA[mime]}"
        sha = digest(source)
        if self.client:
            checksum = base64.b64encode(bytes.fromhex(sha)).decode("ascii")
            with source.open("rb") as body:
                self.client.put_object(Bucket=self.bucket, Key=key, Body=body, ContentType=mime,
                                       ContentLength=size, ChecksumSHA256=checksum)
            attrs = self.client.head_object(Bucket=self.bucket, Key=key, ChecksumMode="ENABLED")
            if attrs.get("ChecksumSHA256") != checksum or attrs.get("ContentLength") != size:
                raise ArchiveError("S3 did not confirm this upload's size and SHA-256.")
        else:
            target = self.directory / key
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(source, target)
            if digest(target) != sha:
                raise ArchiveError("Archive checksum verification failed.")
        row = AssetRow(asset_id=asset_id, channel_id=channel_id, name=name[:250] or asset_id,
                       mime=mime, size=size, sha256=sha, key=key)
        with self.sessions.begin() as session:
            session.add(row)
        return self.public(row)

    def download(self, channel_id: str, asset_id: str, target: Path) -> AssetRow:
        asset = self.get(channel_id, asset_id)
        if self.client:
            with target.open("wb") as out:
                self.client.download_fileobj(self.bucket, asset.key, out)
        else:
            shutil.copyfile(self.directory / asset.key, target)
        if digest(target) != asset.sha256:
            raise ArchiveError("Downloaded artifact failed SHA-256 verification.")
        return asset
