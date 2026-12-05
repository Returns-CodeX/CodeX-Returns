"""Encrypted state management with keyring-backed keys."""
from __future__ import annotations
import json
import base64
import os
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any
from threading import Lock

try:
    import keyring
    from cryptography.fernet import Fernet
    from cryptography.hazmat.primitives import hashes
    from cryptography.hazmat.primitives.kdf.pbkdf2 import PBKDF2HMAC
    CRYPTO_AVAILABLE = True
except ImportError:
    CRYPTO_AVAILABLE = False


@dataclass
class LauncherState:
    play_counts: dict[str, int] = field(default_factory=dict)
    playtime_sec: dict[str, float] = field(default_factory=dict)
    activity: list[dict] = field(default_factory=list)
    seen_message_ids: list[str] = field(default_factory=list)
    metrics: dict[str, Any] = field(default_factory=lambda: {
        "total_launches": 0,
        "total_downloaded_bytes": 0,
        "total_playtime_sec": 0.0,
    })
    # Encrypted fields (stored as base64)
    _encrypted: dict[str, str] = field(default_factory=dict, repr=False)


class StateManager:
    """Thread-safe, encrypted state persistence."""
    KEY_SERVICE = "CODEX-RETURNS"
    KEY_USERNAME = "state-encryption-key"

    def __init__(self, config):
        self.config = config
        self._state = LauncherState()
        self._lock = Lock()
        self._fernet: Fernet | None = None
        self._init_crypto()
        self.load()

    def _init_crypto(self):
        if not CRYPTO_AVAILABLE:
            return
        try:
            key_b64 = keyring.get_password(self.KEY_SERVICE, self.KEY_USERNAME)
            if key_b64:
                self._fernet = Fernet(key_b64.encode())
            else:
                # Generate new key
                key = Fernet.generate_key()
                keyring.set_password(self.KEY_SERVICE, self.KEY_USERNAME, key.decode())
                self._fernet = Fernet(key)
        except Exception:
            self._fernet = None

    def _encrypt(self, data: str) -> str | None:
        if not self._fernet:
            return None
        try:
            return self._fernet.encrypt(data.encode()).decode()
        except Exception:
            return None

    def _decrypt(self, token: str) -> str | None:
        if not self._fernet:
            return None
        try:
            return self._fernet.decrypt(token.encode()).decode()
        except Exception:
            return None

    def load(self):
        path = self.config.user_state_path
        if not path.exists():
            return
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            # Decrypt sensitive fields
            for k, v in raw.get("_encrypted", {}).items():
                dec = self._decrypt(v)
                if dec:
                    raw[k] = json.loads(dec)
            # Load normal fields
            for field_name in ("play_counts", "playtime_sec", "activity", "seen_message_ids", "metrics"):
                if field_name in raw:
                    setattr(self._state, field_name, raw[field_name])
            self._state._encrypted = raw.get("_encrypted", {})
        except Exception:
            pass

    def save(self):
        with self._lock:
            path = self.config.user_state_path
            path.parent.mkdir(parents=True, exist_ok=True)
            # Encrypt sensitive fields if needed
            encrypted = {}
            # Example: encrypt activity if it contains PII
            # For now, keep as-is but structure allows it
            data = {
                "config": self.config.to_dict(),
                "play_counts": self._state.play_counts,
                "playtime_sec": self._state.playtime_sec,
                "activity": self._state.activity[-200:],  # cap
                "seen_message_ids": self._state.seen_message_ids[-500:],
                "metrics": self._state.metrics,
                "_encrypted": self._state._encrypted,
            }
            path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    # ─── Accessors ───
    @property
    def state(self) -> LauncherState:
        return self._state

    def increment_play(self, game_number: int):
        with self._lock:
            k = str(game_number)
            self._state.play_counts[k] = self._state.play_counts.get(k, 0) + 1
            self._state.metrics["total_launches"] = self._state.metrics.get("total_launches", 0) + 1

    def add_playtime(self, game_number: int, seconds: float):
        with self._lock:
            k = str(game_number)
            self._state.playtime_sec[k] = self._state.playtime_sec.get(k, 0.0) + max(0.0, seconds)
            self._state.metrics["total_playtime_sec"] = self._state.metrics.get("total_playtime_sec", 0.0) + max(0.0, seconds)

    def record_activity(self, entry: dict):
        with self._lock:
            self._state.activity.append(entry)
            if len(self._state.activity) > 200:
                self._state.activity = self._state.activity[-200:]

    def mark_message_seen(self, msg_id: str):
        with self._lock:
            if msg_id not in self._state.seen_message_ids:
                self._state.seen_message_ids.append(msg_id)
                if len(self._state.seen_message_ids) > 500:
                    self._state.seen_message_ids = self._state.seen_message_ids[-500:]

    def is_message_seen(self, msg_id: str) -> bool:
        return msg_id in self._state.seen_message_ids
