"""Thread-safe in-memory store for games.

State is per-container on purpose: the service is stateless from the
pipeline's point of view, so a crashed or rolled-back container can be
replaced without a data migration.
"""

from __future__ import annotations

import itertools
import threading
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime


class ValidationError(ValueError):
    pass


@dataclass
class Game:
    id: int
    home: str
    away: str
    home_score: int = 0
    away_score: int = 0
    status: str = "scheduled"  # scheduled | live | final
    updated_at: str = field(default_factory=lambda: _now())

    def to_dict(self) -> dict:
        return asdict(self)


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


VALID_STATUSES = ("scheduled", "live", "final")


class GameStore:
    def __init__(self) -> None:
        self._games: dict[int, Game] = {}
        self._ids = itertools.count(1)
        self._lock = threading.Lock()

    def list(self) -> list[Game]:
        with self._lock:
            return list(self._games.values())

    def get(self, game_id: int) -> Game | None:
        with self._lock:
            return self._games.get(game_id)

    def create(self, home: str, away: str) -> Game:
        home, away = (home or "").strip(), (away or "").strip()
        if not home or not away:
            raise ValidationError("'home' and 'away' are required")
        if home.lower() == away.lower():
            raise ValidationError("a team cannot play itself")
        if len(home) > 64 or len(away) > 64:
            raise ValidationError("team names must be 64 characters or fewer")
        with self._lock:
            game = Game(id=next(self._ids), home=home, away=away)
            self._games[game.id] = game
            return game

    def score(self, game_id: int, team: str, points: int) -> Game | None:
        if team not in ("home", "away"):
            raise ValidationError("'team' must be 'home' or 'away'")
        if not isinstance(points, int) or isinstance(points, bool) or not 1 <= points <= 10:
            raise ValidationError("'points' must be an integer from 1 to 10")
        with self._lock:
            game = self._games.get(game_id)
            if game is None:
                return None
            if game.status == "final":
                raise ValidationError("game is final")
            if team == "home":
                game.home_score += points
            else:
                game.away_score += points
            game.status = "live"
            game.updated_at = _now()
            return game

    def set_status(self, game_id: int, status: str) -> Game | None:
        if status not in VALID_STATUSES:
            raise ValidationError(f"'status' must be one of {', '.join(VALID_STATUSES)}")
        with self._lock:
            game = self._games.get(game_id)
            if game is None:
                return None
            game.status = status
            game.updated_at = _now()
            return game
