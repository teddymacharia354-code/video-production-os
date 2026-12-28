"""Environment-driven configuration. No credentials are ever stored in code."""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

from video_os.dotenv_free_loader import load_env_file


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def provider_secret(env_key: str, region: str) -> dict | str | None:
    secret_name = os.environ.get(env_key)
    if not secret_name:
        return None
    try:
        import boto3
        from botocore.config import Config
        from botocore.exceptions import BotoCoreError, ClientError
    except ImportError:
        return None
    try:
        data = boto3.client("secretsmanager", region_name=region, config=Config(
            connect_timeout=3, read_timeout=4, retries={"total_max_attempts": 1},
        )).get_secret_value(SecretId=secret_name)["SecretString"].strip()
        return json.loads(data) if data.startswith("{") else data or None
    except (BotoCoreError, ClientError, KeyError, ValueError):
        return None


def _secret_value(data, *fields, single=False) -> str | None:
    if isinstance(data, str):
        return data if single else None
    if not isinstance(data, dict):
        return None
    values = {''.join(c for c in str(key).casefold() if c.isalnum()): value
              for key, value in data.items() if isinstance(value, str) and value.strip()}
    for field in fields:
        key = ''.join(c for c in field.casefold() if c.isalnum())
        if key in values:
            return values[key].strip()
    return next(iter(values.values())).strip() if single and len(values) == 1 else None


@dataclass
class Settings:
    # Paths
    home: Path = field(default_factory=lambda: Path(os.environ.get("VIDEO_OS_HOME", "var")).resolve())
    data_dir: Optional[Path] = None            # seed catalogue, pricing, channels templates
    archive_dir: Optional[Path] = None         # mock S3 root
    work_dir: Optional[Path] = None            # local job sandboxes
    out_dir: Optional[Path] = None             # demo outputs / reports
    db_url: Optional[str] = field(default=None, repr=False)

    # Modes
    llm_provider: str = "mock"                 # mock | anthropic | openai
    llm_model: Optional[str] = None
    anthropic_api_key: Optional[str] = field(default=None, repr=False)
    openai_api_key: Optional[str] = field(default=None, repr=False)
    openai_base_url: str = "https://api.openai.com/v1"

    s3_mode: str = "mock"                      # mock | aws
    s3_bucket: str = "production-archive"
    s3_region: str = "eu-central-1"

    aws_mode: str = "mock"                     # mock | real
    aws_region: str = "eu-central-1"
    aws_worker_subnet_id: Optional[str] = None
    aws_worker_security_group_id: Optional[str] = None
    aws_worker_ami_id: Optional[str] = None
    aws_worker_instance_profile: Optional[str] = None
    aws_worker_key_name: Optional[str] = None

    kaggle_enabled: bool = False
    kaggle_token: Optional[str] = field(default=None, repr=False)
    kaggle_gpu_verified: bool = False
    kaggle_mock_enabled: bool = False
    kaggle_username: Optional[str] = None
    kaggle_key_file: Optional[str] = None

    neo4j_uri: Optional[str] = None
    neo4j_user: Optional[str] = None
    neo4j_password: Optional[str] = field(default=None, repr=False)
    neo4j_database: str = "neo4j"
    neo4j_mode: str = "auto"                   # auto | mock | live | off

    tts_default_provider: str = "mock_local"
    tts_kokoro_cmd: Optional[str] = None
    tts_piper_cmd: Optional[str] = None
    tts_openai_api_key: Optional[str] = field(default=None, repr=False)
    tts_elevenlabs_api_key: Optional[str] = field(default=None, repr=False)

    youtube_api_key: Optional[str] = field(default=None, repr=False)
    vidiq_api_key: Optional[str] = field(default=None, repr=False)

    allow_local_execution: bool = True
    local_gpu_available: bool = False
    auto_approve_default: bool = False
    admin_token: Optional[str] = field(default=None, repr=False)
    secure_deployment: bool = False
    hybrid_enabled: bool = False
    polly_enabled: bool = False

    @classmethod
    def from_env(cls, **overrides) -> "Settings":
        base = Path(os.environ.get("VIDEO_OS_HOME", "var")).resolve()
        region = os.environ.get("AWS_REGION", "us-east-1")
        graph_mode = os.environ.get("NEO4J_MODE", "auto").lower()
        aura = provider_secret("VIDEO_OS_AURA_SECRET", region) if graph_mode == "live" else None
        vidiq = provider_secret("VIDEO_OS_VIDIQ_SECRET", region)
        kaggle = provider_secret("VIDEO_OS_KAGGLE_SECRET", region) if _bool("KAGGLE_ENABLED") else None
        s = cls(
            home=base,
            db_url=os.environ.get("VIDEO_OS_DB_URL"),
            llm_provider=os.environ.get("LLM_PROVIDER", "mock").lower(),
            llm_model=os.environ.get("LLM_MODEL") or None,
            anthropic_api_key=os.environ.get("ANTHROPIC_API_KEY") or None,
            openai_api_key=os.environ.get("OPENAI_API_KEY") or None,
            openai_base_url=os.environ.get("OPENAI_BASE_URL", "https://api.openai.com/v1"),
            s3_mode=os.environ.get("S3_MODE", "mock").lower(),
            s3_bucket=os.environ.get("S3_BUCKET", "production-archive"),
            s3_region=region,
            aws_mode=os.environ.get("AWS_MODE", "mock").lower(),
            aws_region=region,
            aws_worker_subnet_id=os.environ.get("AWS_WORKER_SUBNET_ID") or None,
            aws_worker_security_group_id=os.environ.get("AWS_WORKER_SECURITY_GROUP_ID") or None,
            aws_worker_ami_id=os.environ.get("AWS_WORKER_AMI_ID") or None,
            aws_worker_instance_profile=os.environ.get("AWS_WORKER_INSTANCE_PROFILE") or None,
            aws_worker_key_name=os.environ.get("AWS_WORKER_KEY_NAME") or None,
            kaggle_enabled=_bool("KAGGLE_ENABLED"),
            kaggle_token=_secret_value(kaggle, "kaggle", "token", "api_token", single=True),
            kaggle_gpu_verified=_bool("VIDEO_OS_KAGGLE_GPU_VERIFIED"),
            kaggle_mock_enabled=_bool("KAGGLE_MOCK_ENABLED", True),
            kaggle_username=os.environ.get("KAGGLE_USERNAME") or None,
            kaggle_key_file=os.environ.get("KAGGLE_KEY_FILE") or None,
            neo4j_uri=os.environ.get("NEO4J_URI") or _secret_value(aura, "uri", "NEO4J_URI", "connection_uri"),
            neo4j_user=os.environ.get("NEO4J_USERNAME") or os.environ.get("NEO4J_USER") or _secret_value(aura, "username", "user", "NEO4J_USERNAME"),
            neo4j_password=os.environ.get("NEO4J_PASSWORD") or _secret_value(aura, "password", "NEO4J_PASSWORD", single=True),
            neo4j_database=os.environ.get("NEO4J_DATABASE") or _secret_value(aura, "database", "NEO4J_DATABASE") or "neo4j",
            neo4j_mode=graph_mode,
            tts_default_provider=os.environ.get("TTS_DEFAULT_PROVIDER", "mock_local"),
            tts_kokoro_cmd=os.environ.get("TTS_KOKORO_CMD") or None,
            tts_piper_cmd=os.environ.get("TTS_PIPER_CMD") or None,
            tts_openai_api_key=os.environ.get("TTS_OPENAI_API_KEY") or None,
            tts_elevenlabs_api_key=os.environ.get("TTS_ELEVENLABS_API_KEY") or None,
            youtube_api_key=os.environ.get("YOUTUBE_API_KEY") or _secret_value(
                provider_secret("VIDEO_OS_YOUTUBE_SECRET", region), "api_key", "YOUTUBE_API_KEY", single=True
            ),
            vidiq_api_key=os.environ.get("VIDIQ_API_KEY") or _secret_value(vidiq, "api_key", "VIDIQ_API_KEY", "token", single=True),
            allow_local_execution=_bool("ALLOW_LOCAL_EXECUTION", True),
            local_gpu_available=_bool("LOCAL_GPU_AVAILABLE", False),
            auto_approve_default=_bool("AUTO_APPROVE_DEFAULT", False),
            admin_token=os.environ.get("VIDEO_OS_ADMIN_TOKEN") or None,
            secure_deployment=_bool("VIDEO_OS_SECURE_DEPLOYMENT"),
            hybrid_enabled=_bool("VIDEO_OS_HYBRID"),
            polly_enabled=_bool("VIDEO_OS_POLLY"),
        )
        for k, v in overrides.items():
            setattr(s, k, v)
        s.finalize()
        return s

    def finalize(self) -> None:
        self.home = Path(self.home).resolve()
        if self.data_dir is None:
            self.data_dir = self.home / "data"
        if self.archive_dir is None:
            self.archive_dir = self.home / "archive"
        if self.work_dir is None:
            self.work_dir = self.home / "work"
        if self.out_dir is None:
            self.out_dir = self.home / "out"
        if self.db_url is None:
            self.db_url = f"sqlite:///{(self.home / 'video_os.db').as_posix()}"
        if self.secure_deployment:
            if not self.admin_token or len(self.admin_token) < 32:
                raise ValueError("Secure deployment requires a strong VIDEO_OS_ADMIN_TOKEN")
            if not self.db_url.startswith("postgresql+psycopg://"):
                raise ValueError("Secure deployment requires PostgreSQL")
        for p in (self.home, self.data_dir, self.archive_dir, self.work_dir, self.out_dir):
            Path(p).mkdir(parents=True, exist_ok=True)

    @property
    def seed_dir(self) -> Path:
        """Seed catalogue shipped inside the package (read-only)."""
        return Path(__file__).parent / "data"

    def resolve_seed(self, *parts: str) -> Path:
        """Look in VIDEO_OS_HOME/data first, then the packaged seed data."""
        candidate = Path(self.data_dir, *parts)
        if candidate.exists():
            return candidate
        return self.seed_dir.joinpath(*parts)


def load_dotenv(path: str | Path = ".env") -> None:
    p = Path(path)
    if p.exists():
        load_env_file(p)
