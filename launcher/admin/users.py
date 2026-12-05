"""Admin user management — preserves existing users, generates users.b64."""
from __future__ import annotations
import json
import base64
from typing import Any

from launcher.core.config import Config
from launcher.core.auth import AuthManager
from launcher.core.sync import SyncEngine


class UserAdmin:
    def __init__(self, config: Config, sync: SyncEngine, auth: AuthManager):
        self.config = config
        self.sync = sync
        self.auth = auth

    def upsert_user(self, name: str, password: str, role: str = "member",
                    badge: str = "", disabled: bool = False) -> dict[str, Any]:
        ok, err = self.auth.require_admin()
        if not ok:
            return err

        clean_name = (name or "").strip()
        if not clean_name:
            return {"ok": False, "error": "User name is required."}

        # Reload current users from assets
        self.auth.reload_users()
        existing = list(self.auth._users.values())  # type: ignore

        # Find existing
        idx = next((i for i, u in enumerate(existing)
                    if u["name"].casefold() == clean_name.casefold()), -1)

        if idx >= 0 and not (password or ""):
            # Update metadata only
            existing[idx]["role"] = (role or "member").lower()
            existing[idx]["badge"] = (badge or "").strip()
            existing[idx]["disabled"] = bool(disabled)
        else:
            # Create/replace with new password
            if not password:
                return {"ok": False, "error": "Password required for new user."}
            rec = self.auth.create_password_record(
                name=clean_name, password=password, role=role, badge=badge, disabled=disabled
            )
            rec_dict = rec.to_dict()
            if idx >= 0:
                existing[idx] = rec_dict
            else:
                existing.append(rec_dict)

        # Write users.b64
        b64_str = base64.b64encode(json.dumps(existing, indent=2).encode("utf-8")).decode("ascii")
        try:
            (self.config.assets_cache_dir / "users.b64").write_text(b64_str + "\n", encoding="utf-8")
        except Exception:
            pass

        # Reload into auth
        self.auth.reload_users()

        summary = [
            {"name": u.get("name"), "role": u.get("role", "member"),
             "badge": u.get("badge", ""), "disabled": bool(u.get("disabled", False))}
            for u in existing
        ]
        return {"ok": True, "users_b64": b64_str, "users": summary}

    def list_users(self) -> list[dict[str, Any]]:
        ok, err = self.auth.require_admin()
        if not ok:
            return []
        self.auth.reload_users()
        return [
            {"name": u.get("name"), "role": u.get("role", "member"),
             "badge": u.get("badge", ""), "disabled": bool(u.get("disabled", False))}
            for u in self.auth._users.values()  # type: ignore
        ]

    def delete_user(self, name: str) -> dict[str, Any]:
        ok, err = self.auth.require_admin()
        if not ok:
            return err
        self.auth.reload_users()
        key = name.strip().casefold()
        if key not in self.auth._users:  # type: ignore
            return {"ok": False, "error": "User not found."}
        del self.auth._users[key]  # type: ignore
        # Rewrite users.b64
        remaining = list(self.auth._users.values())  # type: ignore
        b64_str = base64.b64encode(json.dumps(remaining, indent=2).encode("utf-8")).decode("ascii")
        try:
            (self.config.assets_cache_dir / "users.b64").write_text(b64_str + "\n", encoding="utf-8")
        except Exception:
            pass
        return {"ok": True}
