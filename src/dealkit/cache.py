"""Tiny JSON file cache with per-call TTL.

EDGAR's companyfacts payloads run to several MB per company and the SEC asks
for no more than 10 requests/second, so re-running comps should not re-hit
the API. Default location: ``~/.cache/dealkit`` (override with
``DEALKIT_CACHE_DIR``).
"""
from __future__ import annotations

import hashlib
import json
import os
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional


def default_cache_dir() -> Path:
    env = os.environ.get("DEALKIT_CACHE_DIR")
    if env:
        return Path(env).expanduser()
    return Path.home() / ".cache" / "dealkit"


class Cache:
    def __init__(self, directory: Optional[Path] = None, enabled: bool = True):
        self.directory = Path(directory) if directory else default_cache_dir()
        self.enabled = enabled
        self.directory.mkdir(parents=True, exist_ok=True)

    def _path(self, key: str) -> Path:
        digest = hashlib.sha1(key.encode("utf-8")).hexdigest()
        return self.directory / f"{digest}.json"

    def get(self, key: str, ttl: timedelta) -> Optional[Any]:
        """Return the cached payload, or None if absent, expired or disabled."""
        if not self.enabled:
            return None
        path = self._path(key)
        if not path.exists():
            return None
        try:
            with path.open("r", encoding="utf-8") as fh:
                envelope = json.load(fh)
            stored_at = datetime.fromisoformat(envelope["stored_at"])
        except (OSError, ValueError, KeyError, json.JSONDecodeError):
            return None
        if datetime.now(timezone.utc) - stored_at > ttl:
            return None
        return envelope.get("data")

    def set(self, key: str, data: Any) -> None:
        envelope = {
            "key": key,
            "stored_at": datetime.now(timezone.utc).isoformat(),
            "data": data,
        }
        tmp = self._path(key).with_suffix(".tmp")
        with tmp.open("w", encoding="utf-8") as fh:
            json.dump(envelope, fh)
        tmp.replace(self._path(key))

    def clear(self) -> int:
        n = 0
        for p in self.directory.glob("*.json"):
            p.unlink()
            n += 1
        return n
