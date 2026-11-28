"""Flask application factory and routes."""

from __future__ import annotations

import hmac
import logging
import os
import signal
import threading
import time
from datetime import UTC, datetime

from flask import Flask, g, jsonify, request

from .config import Config
from .logging_setup import configure_logging
from .store import GameStore, ValidationError

log = logging.getLogger("gameday")


class Runtime:
    """Mutable process state shared by the routes (health flags, timings)."""

    def __init__(self, config: Config) -> None:
        self.config = config
        self.started_monotonic = time.monotonic()
        self.started_at = datetime.now(UTC).isoformat(timespec="seconds")
        self.forced_unhealthy = False
        self.injected_latency_ms = 0
        self._lock = threading.Lock()

    @property
    def uptime(self) -> float:
        return time.monotonic() - self.started_monotonic

    @property
    def ready(self) -> bool:
        return self.uptime >= self.config.startup_delay

    @property
    def healthy(self) -> bool:
        if self.config.fail_healthcheck or self.forced_unhealthy:
            return False
        fail_after = self.config.fail_after_seconds
        return not (fail_after > 0 and self.uptime >= fail_after)

    def set_unhealthy(self, value: bool) -> None:
        with self._lock:
            self.forced_unhealthy = value

    def set_latency(self, ms: int) -> None:
        with self._lock:
            self.injected_latency_ms = ms


def _crash_process(delay: float = 0.2) -> None:
    """Kill the serving process shortly after the HTTP response is sent.

    Under gunicorn the parent is the master process; killing it takes the
    whole container down (exit 137), which is what a real crash looks like to
    Docker's restart policy and to the watchdog. The deploy script runs the
    container with ``--init`` so the master is not PID 1 and SIGKILL lands.
    """

    def _kill() -> None:
        time.sleep(delay)
        target = os.getppid() if os.getppid() > 1 else os.getpid()
        log.error("chaos: crashing process", extra={"target_pid": target})
        os.kill(target, signal.SIGKILL)

    threading.Thread(target=_kill, daemon=True).start()


def create_app(config: Config | None = None) -> Flask:
    config = config or Config.from_env()
    configure_logging(os.environ.get("LOG_LEVEL", "INFO"))

    app = Flask(__name__)
    app.config["JSON_SORT_KEYS"] = False
    runtime = Runtime(config)
    store = GameStore()
    app.extensions["gameday.runtime"] = runtime
    app.extensions["gameday.store"] = store

    # ------------------------------------------------------------------ hooks
    @app.before_request
    def _start_timer():
        g.t0 = time.perf_counter()
        if runtime.injected_latency_ms and request.path.startswith("/api/"):
            time.sleep(runtime.injected_latency_ms / 1000)

    @app.after_request
    def _access_log(response):
        if request.path not in ("/health", "/ready"):
            log.info(
                "request",
                extra={
                    "method": request.method,
                    "path": request.path,
                    "status": response.status_code,
                    "latency_ms": round((time.perf_counter() - g.t0) * 1000, 2),
                    "version": config.app_version,
                },
            )
        response.headers["X-App-Version"] = config.app_version
        return response

    @app.errorhandler(ValidationError)
    def _validation(err):
        return jsonify(error=str(err)), 400

    @app.errorhandler(404)
    def _not_found(_err):
        return jsonify(error="not found"), 404

    @app.errorhandler(405)
    def _bad_method(_err):
        return jsonify(error="method not allowed"), 405

    # ----------------------------------------------------------- operational
    @app.get("/health")
    def health():
        if not runtime.healthy:
            return jsonify(status="unhealthy", version=config.app_version), 503
        return jsonify(status="ok", version=config.app_version)

    @app.get("/ready")
    def ready():
        if not runtime.ready:
            return jsonify(ready=False, uptime_s=round(runtime.uptime, 2)), 503
        return jsonify(ready=True)

    @app.get("/version")
    def version():
        return jsonify(
            version=config.app_version,
            git_sha=config.git_sha,
            environment=config.environment,
            started_at=runtime.started_at,
            uptime_s=round(runtime.uptime, 2),
        )

    # -------------------------------------------------------------- business
    @app.get("/")
    def index():
        return jsonify(service="gameday", version=config.app_version, docs="/api/games")

    @app.get("/api/games")
    def list_games():
        status = request.args.get("status")
        games = [gm.to_dict() for gm in store.list() if not status or gm.status == status]
        return jsonify(games=games, count=len(games))

    @app.post("/api/games")
    def create_game():
        body = request.get_json(silent=True) or {}
        game = store.create(body.get("home", ""), body.get("away", ""))
        return jsonify(game.to_dict()), 201

    @app.get("/api/games/<int:game_id>")
    def get_game(game_id: int):
        game = store.get(game_id)
        if game is None:
            return jsonify(error="game not found"), 404
        return jsonify(game.to_dict())

    @app.post("/api/games/<int:game_id>/score")
    def score(game_id: int):
        body = request.get_json(silent=True) or {}
        game = store.score(game_id, body.get("team", ""), body.get("points", 1))
        if game is None:
            return jsonify(error="game not found"), 404
        return jsonify(game.to_dict())

    @app.post("/api/games/<int:game_id>/status")
    def set_status(game_id: int):
        body = request.get_json(silent=True) or {}
        game = store.set_status(game_id, body.get("status", ""))
        if game is None:
            return jsonify(error="game not found"), 404
        return jsonify(game.to_dict())

    # ----------------------------------------------------------------- chaos
    def _chaos_allowed() -> bool:
        if not config.chaos_enabled or not config.chaos_token:
            return False
        supplied = request.headers.get("X-Chaos-Token", "")
        return hmac.compare_digest(supplied, config.chaos_token)

    @app.post("/chaos/<action>")
    def chaos(action: str):
        if not _chaos_allowed():
            return jsonify(error="not found"), 404
        log.warning("chaos action", extra={"action": action})
        if action == "crash":
            _crash_process()
            return jsonify(chaos="crash", note="process will exit in ~200ms"), 202
        if action == "unhealthy":
            runtime.set_unhealthy(True)
            return jsonify(chaos="unhealthy")
        if action == "recover":
            runtime.set_unhealthy(False)
            runtime.set_latency(0)
            return jsonify(chaos="recovered")
        if action == "latency":
            ms = request.args.get("ms", default=500, type=int)
            runtime.set_latency(max(0, min(ms, 10_000)))
            return jsonify(chaos="latency", ms=runtime.injected_latency_ms)
        return jsonify(error="unknown chaos action"), 400

    log.info(
        "service started",
        extra={"version": config.app_version, "git_sha": config.git_sha, "env": config.environment},
    )
    return app
