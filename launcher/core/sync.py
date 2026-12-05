"""GitHub asset sync — only users.b64, status.json, config.json, messages.json."""
from __future__ import annotations
import json
import hashlib
import threading
import time
import base64
from pathlib import Path
from dataclasses import dataclass
from typing import Any
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from launcher.core.config import Config
from launcher.core.auth import AuthManager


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

    def __init__(self, config: Config, auth: AuthManager):
        self.config = config
        self.auth = auth
        self.session = self._build_session()
        self._last_sync = 0.0
        self._lock = threading.RLock()

        # Remote synced state
        self._maintenance: dict = {"enabled": False, "message": "", "eta": "", "allow_admin_bypass": True}
        self._announcement: str = ""
        self._quotes: list[tuple[str, str]] = []
        self._remote_messages: list[dict] = []
        self._last_msg_poll = 0.0
        self._msg_backoff_until = 0.0

    def _build_session(self) -> requests.Session:
        workers = max(1, min(64, self.config.max_workers))
        s = requests.Session()
        s.headers.update({
            "User-Agent": "CODEX-RETURNS-Launcher/2.0",
            "Accept": "application/vnd.github+json",
        })
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=workers, pool_maxsize=workers, max_retries=2
        )
        s.mount("https://", adapter)
        s.mount("http://", adapter)
        return s

    # ─── Asset URLs ───
    def _raw_asset_url(self, rel_path: str) -> str:
        clean = rel_path.lstrip("/")
        encoded = "/".join(requests.utils.quote(p) for p in clean.split("/"))
        owner, repo = self.config.assets_owner_repo
        return f"https://raw.githubusercontent.com/{owner}/{repo}/{self.config.assets_branch}/{encoded}"

    def _api_tree_url(self, owner: str, repo: str, branch: str) -> str:
        return f"https://api.github.com/repos/{owner}/{repo}/git/trees/{branch}?recursive=1"

    # ─── Public: Full asset sync ───
    def sync_assets(self, force: bool = False, allow_self_update: bool = True) -> SyncResult:
        with self._lock:
            now = time.monotonic()
            if not force and self._last_sync > 0 and (now - self._last_sync) < self.MIN_INTERVAL:
                wait = round(self.MIN_INTERVAL - (now - self._last_sync), 1)
                self._load_synced_data()
                return SyncResult(
                    ok=True, used_cache=True,
                    message=f"Using cached assets (next scan in {wait}s)."
                )

            self.config.assets_cache_dir.mkdir(parents=True, exist_ok=True)
            sha_file = self.config.assets_cache_dir / ".codex_assets_shas.json"
            cached_shas: dict[str, str] = {}
            if sha_file.exists():
                try:
                    cached_shas = json.loads(sha_file.read_text(encoding="utf-8"))
                except Exception:
                    cached_shas = {}

            synced = 0
            used_cache = False
            updated_self = False
            msg = "Assets scanned."

            try:
                remote_tree = self._fetch_assets_tree()
                self._last_sync = time.monotonic()

                # Self-update check
                if allow_self_update and "main.py" in remote_tree:
                    if self._maybe_self_update(remote_tree["main.py"]):
                        updated_self = True

                asset_entries = {k: v for k, v in remote_tree.items() if k != "main.py"}

                # Determine what to download
                to_download: list[tuple[str, str]] = []
                for rel, remote_sha in sorted(asset_entries.items()):
                    dest = self.config.assets_cache_dir / rel
                    if force or not dest.exists() or not remote_sha or cached_shas.get(rel) != remote_sha:
                        to_download.append((rel, remote_sha))

                # Remove orphaned files
                for existing in self.config.assets_cache_dir.rglob("*"):
                    if existing.is_file() and existing.name != ".codex_assets_shas.json":
                        rel = existing.relative_to(self.config.assets_cache_dir).as_posix()
                        if rel not in asset_entries:
                            existing.unlink(missing_ok=True)
                            cached_shas.pop(rel, None)

                # Download in parallel
                if to_download:
                    def dl(item: tuple[str, str]) -> tuple[str, str]:
                        rel, rsha = item
                        data = self.session.get(self._raw_asset_url(rel), timeout=30).content
                        out = (self.config.assets_cache_dir / rel).resolve()
                        if not str(out).startswith(str(self.config.assets_cache_dir.resolve())):
                            raise RuntimeError(f"Unsafe path: {rel}")
                        out.parent.mkdir(parents=True, exist_ok=True)
                        out.write_bytes(data)
                        return rel, rsha

                    with ThreadPoolExecutor(max_workers=min(self.config.max_workers, len(to_download))) as pool:
                        futures = {pool.submit(dl, pair): pair for pair in to_download}
                        for fut in as_completed(futures):
                            rel, sha = fut.result()
                            if sha:
                                cached_shas[rel] = sha
                            synced += 1

                sha_file.write_text(json.dumps(cached_shas, indent=2), encoding="utf-8")
                msg = f"Scanned {len(asset_entries)} file(s) — updated {synced}." if synced else f"Scanned {len(asset_entries)} file(s) — up to date."

            except Exception as e:
                self._last_sync = time.monotonic()
                used_cache = True
                msg = f"Using cached assets ({e})"

            self._ensure_ui_files()
            self._load_synced_data()
            return SyncResult(
                ok=True, synced=synced, used_cache=used_cache,
                updated_self=updated_self, message=msg
            )

    def _fetch_assets_tree(self) -> dict[str, str]:
        owner, repo = self.config.assets_owner_repo
        url = self._api_tree_url(owner, repo, self.config.assets_branch)
        resp = self.session.get(url, timeout=25)
        if resp.status_code in (403, 429):
            self._msg_backoff_until = time.monotonic() + 180.0
            raise RuntimeError("GitHub API rate limit reached.")
        resp.raise_for_status()
        data = resp.json()
        if data.get("truncated"):
            raise RuntimeError("Assets repository tree exceeded GitHub API limit.")
        return {item["path"]: item.get("sha", "") for item in data.get("tree", []) if item.get("type") == "blob"}

    def _maybe_self_update(self, remote_sha: str) -> bool:
        """Update main.py in-place when running as .py and SHA differs."""
        import sys
        if getattr(sys, "frozen", False):
            return False
        main_py = Path(sys.argv[0]).resolve()
        if main_py.suffix.lower() != ".py":
            return False
        try:
            current_bytes = main_py.read_bytes()
            current_sha = hashlib.sha1(f"blob {len(current_bytes)}\0".encode() + current_bytes).hexdigest()
            if current_sha.lower() == remote_sha.strip().lower():
                return False
            remote_bytes = self.session.get(self._raw_asset_url("main.py"), timeout=30).content
            if not remote_bytes or b"class LauncherAPI" not in remote_bytes:
                return False
            if remote_bytes == current_bytes:
                return False
            tmp = main_py.with_suffix(".py.tmp")
            tmp.write_bytes(remote_bytes)
            tmp.replace(main_py)
            return True
        except Exception:
            return False

    def _ensure_ui_files(self):
        ui_dir = self.config.assets_cache_dir / "ui"
        ui_dir.mkdir(parents=True, exist_ok=True)
        index = ui_dir / "index.html"
        css = ui_dir / "styles.css"
        js = ui_dir / "app.js"
        execute_py = ui_dir / "execute.py"
        if not index.exists():
            index.write_text(self._get_embedded_html(), encoding="utf-8")
        if not css.exists():
            css.write_text(self._get_embedded_css(), encoding="utf-8")
        if not js.exists():
            js.write_text(self._get_embedded_js(), encoding="utf-8")
        if not execute_py.exists():
            execute_py.write_text(self._get_embedded_execute_py(), encoding="utf-8")

    # ─── Load synced data (users, messages, config, status) ───
    def _load_synced_data(self):
        # 1. Users (users.b64)
        users_b64 = self.config.assets_cache_dir / "users.b64"
        users = []
        if users_b64.exists():
            try:
                raw = "".join(users_b64.read_text(encoding="utf-8").split())
                decoded = base64.b64decode(raw).decode("utf-8")
                parsed = json.loads(decoded)
                if isinstance(parsed, list):
                    users = [u for u in parsed if isinstance(u, dict) and u.get("name")]
            except Exception:
                pass
        # Update auth's internal user dict
        self.auth._users = {u["name"].casefold(): u for u in users}  # type: ignore

        # 2. Status (maintenance, announcement)
        status_file = self.config.assets_cache_dir / "status.json"
        if status_file.exists():
            try:
                st = json.loads(status_file.read_text(encoding="utf-8"))
                if isinstance(st.get("maintenance"), dict):
                    self._maintenance.update(st["maintenance"])
                self._announcement = str(st.get("announcement") or "").strip()
            except Exception:
                pass

        # 3. Config (quotes, poll interval)
        cfg_file = self.config.assets_cache_dir / "config.json"
        if cfg_file.exists():
            try:
                rcfg = json.loads(cfg_file.read_text(encoding="utf-8"))
                if isinstance(rcfg.get("quotes"), list):
                    parsed = []
                    for item in rcfg["quotes"]:
                        if isinstance(item, dict) and item.get("text"):
                            parsed.append((str(item["text"]), str(item.get("author") or "CODEX")))
                        elif isinstance(item, (list, tuple)) and len(item) >= 2:
                            parsed.append((str(item[0]), str(item[1])))
                    if parsed:
                        self._quotes = parsed
                if "message_poll_interval_sec" in rcfg:
                    self.config.message_poll_interval_sec = max(30.0, float(rcfg["message_poll_interval_sec"]))
            except Exception:
                pass

        # 4. Messages
        msg_file = self.config.assets_cache_dir / "messages.json"
        if msg_file.exists():
            try:
                raw = json.loads(msg_file.read_text(encoding="utf-8"))
                if isinstance(raw, dict) and isinstance(raw.get("messages"), list):
                    self._remote_messages = [m for m in raw["messages"] if isinstance(m, dict) and m.get("id")]
                elif isinstance(raw, list):
                    self._remote_messages = [m for m in raw if isinstance(m, dict) and m.get("id")]
            except Exception:
                self._remote_messages = []

    # ─── Message polling ───
    def poll_messages(self, force: bool = False) -> list[dict]:
        if not self.auth.current_user:
            return []
        now = time.monotonic()
        if not force and now < self._msg_backoff_until:
            return []

        if force or (now - self._last_msg_poll) >= self.config.message_poll_interval_sec:
            self._last_msg_poll = now
            try:
                data = self.session.get(self._raw_asset_url("messages.json"), timeout=20).content
                (self.config.assets_cache_dir / "messages.json").write_bytes(data)
                self._load_synced_data()
            except Exception:
                pass

        active = self.auth.current_user.name.casefold()
        seen = set(self.auth.state.state.seen_message_ids)
        delivered = []

        for m in self._remote_messages:
            mid = str(m.get("id") or "").strip()
            if not mid or mid in seen:
                continue
            if self._is_expired(m):
                continue
            target = str(m.get("target") or "ALL").strip().casefold()
            if target not in ("all", active):
                continue

            buttons = []
            raw_btns = m.get("buttons")
            if isinstance(raw_btns, list) and raw_btns:
                for b in raw_btns:
                    if isinstance(b, dict) and b.get("label"):
                        buttons.append({"label": str(b["label"]), "variant": str(b.get("variant") or "primary")})
                    elif isinstance(b, str) and b.strip():
                        buttons.append({"label": b.strip(), "variant": "primary"})
            if not buttons:
                buttons = [{"label": "Sure", "variant": "primary"}]

            payload = {
                "id": mid,
                "from": str(m.get("from") or "ADMIN"),
                "title": str(m.get("title") or "Message"),
                "body": str(m.get("body") or ""),
                "style": str(m.get("style") or "info"),
                "buttons": buttons,
            }
            delivered.append(payload)
            seen.add(mid)

        if delivered:
            self.auth.state.state.seen_message_ids = list(seen)[-500:]
            self.auth.state.save()

        return delivered

    def _is_expired(self, msg: dict) -> bool:
        exp = str(msg.get("expires_at") or "").strip()
        if not exp:
            return False
        try:
            from datetime import datetime, timezone
            dt = datetime.fromisoformat(exp.replace("Z", "+00:00"))
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=timezone.utc)
            return datetime.now(timezone.utc) > dt
        except Exception:
            return False

    # ─── Quotes ───
    def get_random_quote(self) -> tuple[str, str]:
        pool = self._quotes or [("Welcome to CODEX-RETURNS", "CODEX")]
        import random
        return random.choice(pool)

    # ─── Schedule initial sync ───
    def schedule_initial_sync(self):
        def _bg():
            time.sleep(0.5)
            self.sync_assets(force=False, allow_self_update=True)
        threading.Thread(target=_bg, daemon=True).start()

    def shutdown(self):
        pass

    # ─── Embedded UI assets (fallback) ───
    def _get_embedded_html(self) -> str:
        return '''<!DOCTYPE html><html><head><meta charset="UTF-8"><title>CODEX-RETURNS</title><link rel="stylesheet" href="styles.css"></head><body><canvas id="bg-canvas"></canvas><div class="ambient-glow"></div><div id="app-root">Loading...</div><script src="app.js"></script></body></html>'''

    def _get_embedded_css(self) -> str:
        return ''':root{--bg:#000;--primary:#ff0022;--text:#f0f0f0}body{background:var(--bg);color:var(--text);font-family:system-ui;margin:0}#bg-canvas{position:fixed;inset:0;z-index:0;opacity:0.8}'''

    def _get_embedded_js(self) -> str:
        return "// Embedded JS fallback - replaced by actual app.js"

    def _get_embedded_execute_py(self) -> str:
        return '''import winreg
import time
import signal
import sys
intl_key_path = r"Control Panel\\International"
intl_geo_path = r"Control Panel\\International\\Geo"
proxy_key_path = r"Software\\Microsoft\\Windows\\CurrentVersion\\Internet Settings\\Connections"
proxy_value = "DefaultConnectionSettings"
saved = {}
def save_originals():
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_key_path, 0, winreg.KEY_READ)
    try: saved['Locale'] = winreg.QueryValueEx(key, "Locale")
    except FileNotFoundError: pass
    try: saved['LocaleName'] = winreg.QueryValueEx(key, "LocaleName")
    except FileNotFoundError: pass
    try: saved['Language'] = winreg.QueryValueEx(key, "Language")
    except FileNotFoundError: pass
    winreg.CloseKey(key)
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_geo_path, 0, winreg.KEY_READ)
    try: saved['Nation'] = winreg.QueryValueEx(key, "Nation")
    except FileNotFoundError: pass
    winreg.CloseKey(key)
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, proxy_key_path, 0, winreg.KEY_READ)
    try: saved['proxy'] = winreg.QueryValueEx(key, proxy_value)
    except FileNotFoundError: pass
    winreg.CloseKey(key)
def apply_english():
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_key_path, 0, winreg.KEY_WRITE)
    winreg.SetValueEx(key, "Locale", 0, winreg.REG_SZ, "00000409")
    winreg.SetValueEx(key, "LocaleName", 0, winreg.REG_SZ, "en-US")
    winreg.SetValueEx(key, "Language", 0, winreg.REG_SZ, "00000409")
    winreg.CloseKey(key)
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_geo_path, 0, winreg.KEY_WRITE)
    winreg.SetValueEx(key, "Nation", 0, winreg.REG_SZ, "191")
    winreg.CloseKey(key)
def delete_proxy():
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, proxy_key_path, 0, winreg.KEY_READ | winreg.KEY_WRITE)
    try: winreg.DeleteValue(key, proxy_value)
    except FileNotFoundError: pass
    winreg.CloseKey(key)
def restore():
    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_key_path, 0, winreg.KEY_WRITE)
    for name in ('Locale', 'LocaleName', 'Language'):
        if name in saved:
            val, vtype = saved[name]
            winreg.SetValueEx(key, name, 0, vtype, val)
    winreg.CloseKey(key)
    if 'Nation' in saved:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, intl_geo_path, 0, winreg.KEY_WRITE)
        val, vtype = saved['Nation']
        winreg.SetValueEx(key, "Nation", 0, vtype, val)
        winreg.CloseKey(key)
    if 'proxy' in saved:
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, proxy_key_path, 0, winreg.KEY_WRITE)
        val, vtype = saved['proxy']
        winreg.SetValueEx(key, proxy_value, 0, vtype, val)
        winreg.CloseKey(key)
    print("Restored original settings.")
save_originals()
apply_english()
delete_proxy()
print("English locale active. Press Ctrl+C or close window to restore.")
def cleanup(signum=None, frame=None):
    restore()
    sys.exit(0)
signal.signal(signal.SIGINT, cleanup)
signal.signal(signal.SIGTERM, cleanup)
import atexit
atexit.register(restore)
try:
    while True: time.sleep(1)
except: restore(); sys.exit(0)'''
