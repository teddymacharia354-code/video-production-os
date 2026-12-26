import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

from video_os.config import Settings  # noqa: E402
from video_os.container import Container  # noqa: E402


@pytest.fixture
def settings(tmp_path):
    return Settings.from_env(
        home=tmp_path / "home",
        llm_provider="mock",
        s3_mode="mock",
        aws_mode="mock",
        neo4j_mode="off",
        admin_token=None,
    )


@pytest.fixture
def container(settings):
    return Container(settings)


@pytest.fixture
def admin_settings(tmp_path):
    return Settings.from_env(home=tmp_path / "home_admin", admin_token="test-secret-token", neo4j_mode="off")


@pytest.fixture
def admin_container(admin_settings):
    return Container(admin_settings)
