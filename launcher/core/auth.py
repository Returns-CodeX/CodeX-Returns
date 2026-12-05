"""Authentication with PBKDF2-SHA256, rate limiting, and session management."""
from __future__ import annotations
import base64
import hashlib
import hmac
import os
import time
import threading
from dataclasses import dataclass
from typing import Any
from pathlib import Path

from launcher.core.config import Config
from launcher.core.state import StateManager


@dataclass
class UserRecord:
    name: str
    salt: str           # base64
    password_hash: str  # hex
    iterations: int
    role: str           # "member" | "admin"
    badge: str = ""
    disabled: bool = False

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "UserRecord":
        return cls(
            name=str(data.get("name", "")).strip(),
            salt=str(data.get("salt", "")),
            password_hash=str(data.get("password_hash", "")).lower(),
            iterations=int(data.get("iterations", 200_000)),
            role=str(data.get("role", "member")).lower(),
            badge=str(data.get("badge", "")),
            disabled=bool(data.get("disabled", False)),
        )

    def to_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "salt": self.salt,
            "password_hash": self.password_hash,
            "iterations": self.iterations,
            "role": self.role,
            "badge": self.badge,
            "disabled": self.disabled,
        }


@dataclass
class SessionUser:
    name: str
    role: str
    badge: str = ""


class AuthManager:
    MIN_ITERATIONS = 50_000
    DEFAULT_ITERATIONS = 200_000
    LOCKOUT_THRESHOLD = 3
    LOCKOUT_BASE_SECONDS = 2.0
    MAX_LOCKOUT_SECONDS = 300.0

    def __init__(self, config: Config, state: StateManager):
        self.config = config
        self.state = state
        self._users: dict[str, UserRecord] = {}  # lower_name -> UserRecord
        self._session: SessionUser | None = None
        self._failed_attempts: dict[str, tuple[int, float]] = {}  # lower_name -> (count, locked_until)
        self._lock = threading.RLock()
        self._load_users_from_assets()

    def _load_users_from_assets(self):
        users_b64 = self.config.assets_cache_dir / "users.b64"
        if not users_b64.exists():
            return
        try:
            raw = users_b64.read_text(encoding="utf-8").strip()
            raw = "".join(raw.split())  # remove whitespace
            decoded = base64.b64decode(raw).decode("utf-8")
            users_list = json.loads(decoded)
            for u in users_list:
                if isinstance(u, dict) and u.get("name"):
                    rec = UserRecord.from_dict(u)
                    self._users[rec.name.casefold()] = rec
        except Exception:
            pass

    def reload_users(self):
        with self._lock:
            self._users.clear()
            self._load_users_from_assets()

    # ─── User lookup ───
    def find_user(self, name: str) -> UserRecord | None:
        with self._lock:
            return self._users.get(name.strip().casefold())

    def list_users(self) -> list[UserRecord]:
        with self._lock:
            return list(self._users.values())

    # ─── Password hashing ───
    @staticmethod
    def create_password_record(name: str, password: str, role: str = "member",
                               badge: str = "", disabled: bool = False,
                               iterations: int = DEFAULT_ITERATIONS) -> UserRecord:
        clean_name = name.strip()
        if not clean_name:
            raise ValueError("Name required")
        if not password:
            raise ValueError("Password required")
        role = (role or "member").lower()
        if role not in ("member", "admin"):
            role = "member"
        iters = max(AuthManager.MIN_ITERATIONS, int(iterations))
        salt = os.urandom(16)
        derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iters)
        return UserRecord(
            name=clean_name,
            salt=base64.b64encode(salt).decode(),
            password_hash=derived.hex(),
            iterations=iters,
            role=role,
            badge=badge.strip(),
            disabled=disabled,
        )

    @staticmethod
    def verify_password(password: str, salt_b64: str, expected_hash: str, iterations: int) -> bool:
        if not password or not salt_b64 or not expected_hash:
            return False
        try:
            salt = base64.b64decode(salt_b64.encode())
            derived = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
            return hmac.compare_digest(derived.hex(), expected_hash.strip().lower())
        except Exception:
            return False

    # ─── Login / Session ───
    def check_user_name(self, name: str) -> dict[str, Any]:
        clean = name.strip()
        if not clean:
            return {"ok": False, "error": "Enter your registered name."}
        rec = self.find_user(clean)
        if not rec:
            return {"ok": False, "error": f'"{clean}" is not a registered user.'}
        if rec.disabled:
            return {"ok": False, "error": "This account is disabled."}
        return {"ok": True, "name": rec.name}

    def verify_login(self, name: str, password: str) -> dict[str, Any]:
        clean = name.strip()
        key = clean.casefold()
        now = time.monotonic()

        with self._lock:
            # Check lockout
            attempts, locked_until = self._failed_attempts.get(key, (0, 0.0))
            if now < locked_until:
                wait = int(locked_until - now) + 1
                return {"ok": False, "error": f"Too many failed attempts. Try again in {wait}s."}

            rec = self.find_user(clean)
            if not rec:
                return {"ok": False, "error": "User not found."}
            if rec.disabled:
                return {"ok": False, "error": "This account is disabled."}

            ok = self.verify_password(password, rec.salt, rec.password_hash, rec.iterations)
            if not ok:
                attempts += 1
                if attempts >= self.LOCKOUT_THRESHOLD:
                    cooldown = min(self.MAX_LOCKOUT_SECONDS,
                                   self.LOCKOUT_BASE_SECONDS ** min(attempts, 6))
                    locked_until = now + cooldown
                else:
                    locked_until = 0.0
                self._failed_attempts[key] = (attempts, locked_until)
                extra = f" (cooldown {int(cooldown)}s)" if locked_until > 0 else ""
                return {"ok": False, "error": f"Incorrect password.{extra}"}

            # Success
            self._failed_attempts.pop(key, None)
            self._session = SessionUser(
                name=rec.name,
                role=rec.role,
                badge=rec.badge,
            )
            return {
                "ok": True,
                "user": {
                    "name": self._session.name,
                    "role": self._session.role,
                    "badge": self._session.badge,
                },
            }

    def logout(self):
        with self._lock:
            self._session = None

    @property
    def current_user(self) -> SessionUser | None:
        with self._lock:
            return self._session

    def require_auth(self) -> tuple[bool, dict[str, Any]]:
        if not self._session:
            return False, {"ok": False, "error": "Authentication required."}
        return True, {}

    def require_admin(self) -> tuple[bool, dict[str, Any]]:
        ok, err = self.require_auth()
        if not ok:
            return False, err
        if self._session.role != "admin":
            return False, {"ok": False, "error": "Admin privileges required."}
        return True, {}
