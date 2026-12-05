"""Admin pop-up message generator for messages.json."""
from __future__ import annotations
import json
import time
import random
from dataclasses import dataclass
from typing import Any

from launcher.core.config import Config
from launcher.core.auth import AuthManager
from launcher.core.sync import SyncEngine


@dataclass
class MessageEntry:
    id: str
    target: str
    from_: str
    title: str
    body: str
    style: str
    buttons: list[dict[str, str]]
    expires_at: str = ""

    def to_dict(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "target": self.target,
            "from": self.from_,
            "title": self.title,
            "body": self.body,
            "style": self.style,
            "buttons": self.buttons,
            "expires_at": self.expires_at,
        }


class MessageAdmin:
    def __init__(self, config: Config, sync: SyncEngine, auth: AuthManager):
        self.config = config
        self.sync = sync
        self.auth = auth

    def build_message(self, target: str, title: str, body: str,
                      button_labels: list[str], style: str = "info",
                      expires_at: str = "") -> dict[str, Any]:
        ok, err = self.auth.require_admin()
        if not ok:
            return err

        clean_target = (target or "ALL").strip() or "ALL"
        clean_title = (title or "Notice").strip() or "Notice"
        clean_body = (body or "").strip()
        if not clean_body:
            return {"ok": False, "error": "Message body cannot be empty."}

        labels = [str(x).strip() for x in (button_labels or []) if str(x).strip()]
        if not labels:
            labels = ["Sure"]

        entry = MessageEntry(
            id=f"msg-{int(time.time())}-{random.randint(100, 999)}",
            target=clean_target,
            from_=self.auth.current_user.name if self.auth.current_user else "ADMIN",
            title=clean_title,
            body=clean_body,
            style=style,
            buttons=[{"label": lbl, "variant": "primary" if i == 0 else "ghost"}
                     for i, lbl in enumerate(labels)],
            expires_at=expires_at,
        )
        snippet = json.dumps(entry.to_dict(), indent=2)
        return {"ok": True, "entry": entry.to_dict(), "snippet": snippet}

    def append_to_messages_json(self, entry: dict[str, Any]) -> dict[str, Any]:
        """Append entry to assets/messages.json (admin only)."""
        ok, err = self.auth.require_admin()
        if not ok:
            return err

        msg_file = self.config.assets_cache_dir / "messages.json"
        data = {"messages": []}
        if msg_file.exists():
            try:
                data = json.loads(msg_file.read_text(encoding="utf-8"))
                if not isinstance(data.get("messages"), list):
                    data = {"messages": []}
            except Exception:
                data = {"messages": []}

        data["messages"].append(entry)
        try:
            msg_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
            self.sync._load_synced_data()  # reload messages
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": str(e)}
