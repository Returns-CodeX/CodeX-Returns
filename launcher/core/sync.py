"""GitHub asset/game synchronization with SHA-based incremental updates."""
from __future__ import annotations
import json
import hashlib
import threading
import time
from pathlib import Path
from dataclasses import dataclass
from typing import Any
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests


@dataclass
class SyncResult:
    ok: bool
    synced: int = 0
    used_cache: bool = False
    updated_self: bool = False
    message: str = ""
    error: str | None = None


class SyncEngine:
    MIN_INTERVAL = 15.0  # seconds between forced syncs

    def __init__(self, config, auth):
        self.config = config
        self.auth = auth
        self.session = self._build_session()
        self._last_sync = 0.0
        self._lock = threading.RLock()
        self.games_meta: dict[str]
        for field_name in ("play_counts", "playtime_sec", "activity", "seen_message_ids", "metrics"):
            if field_name in raw:
                setattr(self._state, field_name, raw[field_name])
        self._state._encrypted = raw.get("_encrypted", {})

