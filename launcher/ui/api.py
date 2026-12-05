from __future__ import annotations 
import json 
import threading 
import time 
from typing import Any 
from dataclasses import asdict 

from launcher.core.config import Config 
from launcher.core.state import StateManager 
from launcher.core.auth import AuthManager 
from launcher.core.sync import SyncEngine 
from launcher.core.games import GameManager 
from launcher.core.server import ServerManager 
from launcher.core.proxy import ProxyManager 
from launcher.core.telemetry import Telemetry 
from launcher.core.updater import SelfUpdater 
from launcher.admin.messages import MessageAdmin 
from launcher.admin.users import UserAdmin 


class LauncherAPI: 
    """Exposed to JavaScript via pywebview.js_api""" 
    
    def __init__(self, **services): 
        self.config = services["config"] 
        self.state = services["state"] 
        self.auth = services["auth"] 
        self.sync = services["sync"] 
        self.games = services["games"] 
        self.servers = services["servers"] 
        self.proxy = services["proxy"] 
        self.telemetry = services["telemetry"] 
        self.updater = services["updater"] 
        self.msg_admin = services["msg_admin"] 
        self.user_admin = services["user_admin"] 
        
        self._window = None 
        self._progress_callbacks: list[Callable] = [] 
    
    def set_window(self, window): 
        self._window = window 
    
    def _emit(self, event: str, data: Any): 
        if self._window: 
            try: 
                self._window.evaluate_js(f"window.pybridge && window.pybridge.emit('{event}', {json.dumps(data)});") 
            except Exception: 
                pass 
    
    # ─── Bootstrap ─── 
    def bootstrap_client(self) -> dict: 
        sync_res = self.sync.sync_assets(force=False, allow_self_update=True) 
        quote = self.sync.get_random_quote() 
        return { 
            "ok": True, 
            "config": self.config.to_dict(), 
            "quote": {"lines": quote[0].split("\\n"), "author": quote[1]}, 
            "announcement": self.sync._announcement, 
            "servers": self.servers.get_servers_list(), 
            "sync_message": sync_res.message, 
            "updated_self": sync_res.updated_self, 
        } 
    
    # ─── Auth ─── 
    def check_user_name(self, name: str) -> dict: 
        return self.auth.check_user_name(name) 
    
    def verify_login(self, name: str, password: str) -> dict: 
        res = self.auth.verify_login(name, password) 
        if res.get("ok"): 
            # Poll messages after login 
            messages = self.sync.poll_messages(force=True) 
            res["pending_messages"] = messages 
            res["maintenance"] = self.sync._maintenance 
        return res 
    
    def logout(self) -> dict: 
        self.auth.logout() 
        return {"ok": True} 
    
    # ─── Games ─── 
    def get_games_list(self, force_refresh: bool = False, offline_only: bool = False) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        try: 
            games = self.games.load_index(force_refresh) 
            return { 
                "ok": True, 
                "games": [self._game_to_dict(g) for g in games], 
                "servers": self.servers.get_servers_list(), 
            } 
        except Exception as e: 
            return {"ok": False, "error": str(e)} 
    
    def _game_to_dict(self, g) -> dict: 
        return { 
            "number": g.number, 
            "name": g.name, 
            "title": g.display_name, 
            "tags": g.tags, 
            "window": g.window, 
            "launch_mode": g.launch_mode, 
            "no_browser": g.no_browser, 
            "cached": g.cached, 
            "plays": g.plays, 
            "playtime_sec": g.playtime_sec, 
            "playtime_label": g.playtime_label, 
        } 
    
    def launch_game_by_number(self, game_number: int, force_redownload: bool = False, 
                               run_mode: str = "app", offline_only: bool = False) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        
        # Emit progress start 
        self._emit("launch_progress", { 
            "game_number": game_number, 
            "stage": "Preparing...", 
            "percent": 5, 
            "current_file": "", 
        }) 
        
        # Patch GameManager to emit progress 
        original_ensure = self.games.ensure_cached 
        
        def progress_ensure(game, force, offline): 
            self._emit("launch_progress", { 
                "game_number": game_number, 
                "stage": "Syncing game files...", 
                "percent": 20, 
                "current_file": "Starting download", 
            }) 
            return original_ensure(game, force, offline) 
        
        self.games.ensure_cached = progress_ensure 
        try: 
            result = self.games.launch(game_number, force_redownload, run_mode, offline_only) 
        finally: 
            self.games.ensure_cached = original_ensure 
        
        # Handle app mode window creation 
        if result.get("ok") and result.get("mode") == "app" and self._window: 
            games_list = self.games.load_index() 
            target = next((g for g in games_list if g.number == game_number), None) 
            if target: 
                self._open_game_window(result["url"], target, result["port"]) 
        
        # Emit completion 
        self._emit("launch_progress", { 
            "game_number": game_number, 
            "stage": "Running" if result.get("ok") else "Error", 
            "percent": 100 if result.get("ok") else 0, 
            "current_file": "", 
        }) 
        
        result["servers"] = self.servers.get_servers_list() 
        return result 
    
    def _open_game_window(self, url: str, game, port: int): 
        def _spawn(): 
            try: 
                import webview 
                webview.create_window( 
                    title=f"#{game.number} — {game.display_name} | CODEX-RETURNS", 
                    url=url, 
                    width=game.window.get("width", 1200), 
                    height=game.window.get("height", 800), 
                    resizable=game.window.get("resizable", True), 
                ) 
            except Exception: 
                pass 
        threading.Thread(target=_spawn, daemon=True).start() 
    
    def stop_server(self, port: int) -> dict: 
        self.servers.stop_server(port) 
        return {"ok": True, "servers": self.servers.get_servers_list()} 
    
    def stop_all_servers(self) -> dict: 
        self.servers.stop_all() 
        return {"ok": True, "servers": []} 
    
    # ─── Offline Library ─── 
    def get_library_details(self) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        items = [] 
        total = 0 
        if self.config.games_cache_dir.exists(): 
            for folder in sorted(self.config.games_cache_dir.iterdir(), key=lambda p: p.name.lower()): 
                if not folder.is_dir(): 
                    continue 
                sz = sum(f.stat().st_size for f in folder.rglob("*") if f.is_file()) 
                total += sz 
                cnt = sum(1 for f in folder.rglob("*") if f.is_file() and f.name != ".codex_manifest.json") 
                items.append({ 
                    "name": folder.name, 
                    "size_label": self._fmt_size(sz), 
                    "file_count": cnt, 
                    "can_run_offline": (folder / "index.html").exists(), 
                }) 
        return {"ok": True, "items": items, "total_size_label": self._fmt_size(total)} 
    
    def launch_cached_game_offline(self, game_name: str, run_mode: str = "app") -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        safe = Path(game_name).name 
        if not (self.config.games_cache_dir / safe / "index.html").exists(): 
            return {"ok": False, "error": f"'{safe}' not available offline."} 
        games = self.games.load_index() 
        found = next((g for g in games if g.name == safe), None) 
        num = found.number if found else (abs(hash(safe)) % 900 + 100) 
        return self.launch_game_by_number(num, False, run_mode, True) 
    
    def delete_game_cache(self, game_name: str) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        import shutil 
        safe = Path(game_name).name 
        shutil.rmtree(self.config.games_cache_dir / safe, ignore_errors=True) 
        return {"ok": True} 
    
    def clear_all_game_cache(self) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        import shutil 
        if self.config.games_cache_dir.exists(): 
            shutil.rmtree(self.config.games_cache_dir, ignore_errors=True) 
            self.config.games_cache_dir.mkdir(parents=True, exist_ok=True) 
        return {"ok": True} 
    
    # ─── Activity & Stats ─── 
    def get_activity(self) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        return {"ok": True, "items": list(reversed(self.state.state.activity))} 
    
    def get_system_telemetry(self) -> dict: 
        stats = self.telemetry.get_stats() 
        return asdict(stats) 
    
    # ─── Settings ─── 
    def save_settings(self, new_cfg: dict) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        try: 
            for k in ("assets_repo_url", "assets_branch", "games_repo_url", "games_branch", 
                      "games_folder", "bg_interaction_mode"): 
                if k in new_cfg and str(new_cfg[k]).strip(): 
                    setattr(self.config, k, str(new_cfg[k]).strip()) 
            if "max_workers" in new_cfg: 
                self.config.max_workers = max(1, min(64, int(new_cfg["max_workers"]))) 
            if "bg_density" in new_cfg: 
                self.config.bg_density = max(40, min(180, int(new_cfg["bg_density"]))) 
            if "show_boot_overlay" in new_cfg: 
                self.config.show_boot_overlay = bool(new_cfg["show_boot_overlay"]) 
            if "close_browsers_on_proxy" in new_cfg: 
                self.config.close_browsers_on_proxy = bool(new_cfg["close_browsers_on_proxy"]) 
            self.config._validate_and_clamp() 
            self.config.save() 
            # Rebuild session with new worker count 
            self.sync.session = self.sync._build_session() 
            return {"ok": True, "config": self.config.to_dict()} 
        except Exception as e: 
            return {"ok": False, "error": str(e)} 
    
    def sync_assets(self, force: bool = False) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        res = self.sync.sync_assets(force=force, allow_self_update=True) 
        return {"ok": res.ok, "synced": res.synced, "used_cache": res.used_cache, 
                "updated_self": res.updated_self, "message": res.message} 
    
    # ─── Proxy Mode ─── 
    def get_proxy_status(self) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        return self.proxy.get_status() 
    
    def toggle_proxy(self, force: bool = False) -> dict: 
        ok, err = self.auth.require_auth() 
        if not ok: 
            return err 
        return self.proxy.toggle(force=force) 
    
    # ─── Admin: Messages ─── 
    def admin_build_message(self, target: str, title: str, body: str, 
                             button_labels: list[str], style: str = "info", 
                             expires_at: str = "") -> dict: 
        return self.msg_admin.build_message(target, title, body, button_labels, style, expires_at) 
    
    def admin_append_message(self, entry: dict) -> dict: 
        return self.msg_admin.append_to_messages_json(entry) 
    
    # ─── Admin: Users ─── 
    def admin_upsert_user(self, name: str, password: str, role: str = "member", 
                           badge: str = "", disabled: bool = False) -> dict: 
        return self.user_admin.upsert_user(name, password, role, badge, disabled) 
    
    def admin_list_users(self) -> list: 
        return self.user_admin.list_users() 
    
    def admin_delete_user(self, name: str) -> dict: 
        return self.user_admin.delete_user(name) 
    
    # ─── Update Checker ─── 
    def check_updates(self, force: bool = False) -> dict: 
        info = self.updater.check_for_updates(force) 
        return { 
            "available": info.available, 
            "current": info.current_version, 
            "latest": info.latest_version, 
            "changelog": info.changelog, 
            "download_url": info.download_url, 
            "mandatory": info.mandatory, 
        } 
    
    def install_update(self, url: str) -> dict: 
        ok = self.updater.install_update(url) 
        return {"ok": ok} 
    
    # ─── Utilities ─── 
    @staticmethod 
    def _fmt_size(n: int) -> str: 
        n = max(0, int(n)) 
        if n < 1024: return f"{n} B" 
        if n < 1024**2: return f"{n/1024:.1f} KB" 
        if n < 1024**3: return f"{n/1024**2:.2f} MB" 
        return f"{n/1024**3:.2f} GB" 
