import pytest

from gameday import create_app
from gameday.config import Config


def make_config(**overrides) -> Config:
    base = dict(
        app_version="1.2.3",
        git_sha="abc1234",
        environment="test",
        startup_delay=0.0,
        chaos_enabled=False,
        chaos_token="",
        fail_healthcheck=False,
    )
    base.update(overrides)
    return Config(**base)


@pytest.fixture
def make_client():
    def _make(**overrides):
        app = create_app(make_config(**overrides))
        app.testing = True
        return app.test_client()

    return _make


@pytest.fixture
def client(make_client):
    return make_client()
