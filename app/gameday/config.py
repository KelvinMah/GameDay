"""Runtime configuration, read once from environment variables."""

from __future__ import annotations

import os
from dataclasses import dataclass


def _bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None:
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on"}


def _float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, default))
    except ValueError:
        return default


@dataclass(frozen=True)
class Config:
    app_version: str
    git_sha: str
    environment: str
    # Seconds before /ready reports ready (simulates cache warm-up).
    startup_delay: float
    # Fault injection.
    chaos_enabled: bool
    chaos_token: str
    # Ship a deliberately broken build: /health always returns 503.
    # Used to prove the deploy gate rolls back a bad release.
    fail_healthcheck: bool
    # Start healthy, then fail /health after N seconds (0 = off). Simulates a
    # release that passes the deploy gate but degrades in production, which
    # exercises the watchdog / bake-period rollback path.
    fail_after_seconds: float = 0.0

    @classmethod
    def from_env(cls) -> Config:
        return cls(
            app_version=os.environ.get("APP_VERSION", "dev"),
            git_sha=os.environ.get("GIT_SHA", "unknown"),
            environment=os.environ.get("APP_ENV", "local"),
            startup_delay=_float("STARTUP_DELAY_SECONDS", 0.0),
            chaos_enabled=_bool("CHAOS_ENABLED"),
            chaos_token=os.environ.get("CHAOS_TOKEN", ""),
            fail_healthcheck=_bool("FAIL_HEALTHCHECK"),
            fail_after_seconds=_float("FAIL_AFTER_SECONDS", 0.0),
        )
