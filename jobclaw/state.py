"""Persistent run state for JobClaw.

Tracks which job URLs have been seen (so we don't re-score on every run),
the current day's application count, and when the last run occurred.
Saved as a JSON file alongside the database.
"""

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

logger = logging.getLogger(__name__)

_DEFAULT_STATE = Path(__file__).parent.parent / "jobclaw_state.json"


class RunState:
    def __init__(self, state_file: Optional[Path] = None):
        self._path = state_file or _DEFAULT_STATE
        self._data = self._load()

    # ── persistence ───────────────────────────────────────────────────────────

    def _load(self) -> dict:
        if self._path.exists():
            try:
                with open(self._path) as f:
                    return json.load(f)
            except Exception:
                logger.warning("State file corrupt — starting fresh")
        return {"seen_urls": [], "last_run": None, "consecutive_failures": 0}

    def save(self) -> None:
        with open(self._path, "w") as f:
            json.dump(self._data, f, indent=2)

    # ── seen URLs ─────────────────────────────────────────────────────────────

    @property
    def seen_urls(self) -> set[str]:
        return set(self._data.get("seen_urls", []))

    def mark_seen(self, urls: list[str]) -> None:
        existing = self.seen_urls
        existing.update(urls)
        # Keep at most 5000 to avoid unbounded growth
        self._data["seen_urls"] = list(existing)[-5000:]

    def is_seen(self, url: str) -> bool:
        return url in self.seen_urls

    # ── run metadata ──────────────────────────────────────────────────────────

    @property
    def last_run(self) -> Optional[str]:
        return self._data.get("last_run")

    def record_run(self) -> None:
        self._data["last_run"] = datetime.now(timezone.utc).isoformat()

    # ── failure tracking ──────────────────────────────────────────────────────

    @property
    def consecutive_failures(self) -> int:
        return self._data.get("consecutive_failures", 0)

    def record_failure(self) -> None:
        self._data["consecutive_failures"] = self.consecutive_failures + 1

    def reset_failures(self) -> None:
        self._data["consecutive_failures"] = 0
