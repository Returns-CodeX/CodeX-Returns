"""Game catalog, smart caching, and launch logic (fixed browser mode)."""
from __future__ import annotations
import json
import shutil
import hashlib
import threading
import time
from pathlib import Path
from dataclasses import dataclass, field
from typing import Any
from concurrent.futures import ThreadPoolExecutor, as_completed

import requests

from launcher.core.config import Config
from launcher.core.state import StateManager
from launcher.core.sync import SyncEngine
from launcher.core.server import ServerManager


@dataclass
class GameFile:
    path: str
    sha: str = ""
    size: int = 0


@dataclass
class Game:
    number: int
    name: str
    title: str = ""
    files: list[GameFile] = field(default_factory=list)
    tags: list[str] = field(default_factory=list)
    window: dict = field(default_factory=dict)
    launch_mode: str = "web"          # web | minecraft_desktop | external
    no_browser: bool = False
    cached: bool = False
    plays: int = 0
    playtime_sec: float = 0.0
    playtime_label: str = "0s"

    @property
    def display_name(self) -> str:
        return self.title or self.name


class GameManager:
    MINECRAFT_NUMBER = 9999
    MINECRAFT_NAME = "Minecraft"

    def __init__(self, config: Config, state: StateManager, sync: SyncEngine):
        self.config = config
        self.state = state
        self.sync = sync
        self._index: list[Game] = []
        _lock = threading.RLock()

    # ─── Index management ───
    def load_index(self, force_refresh: bool = False) -> list[Game]:
        with self._lock:
            if self._index and not force_refresh:
                return self._enrich_cached(self._index)

            # Try local cache first
            cached = self._load_local_index()
            if cached and not force_refresh:
                self._index = cached
                return self._enrich_cached(self._index)

            # Fetch from GitHub
            try:
                grouped = self._fetch_remote_tree()
                names = sorted(grouped.keys(), key=str.lower)
                games = [
                    Game(number=idx, name=name, files=[GameFile(**f) for f in grouped[name]])
                    for idx, name in enumerate(names, start=1)
                ]
                self._save_local_index(games)
                self._index = games
                return self._enrich_cached(games)
            except Exception as e:
                if cached:
                    self._index = cached
                    return self._enrich_cached(cached)
                raise RuntimeError(f"Failed to load games: {e}") from e

    def _fetch_remote_tree(self) -> dict[str, list[dict]]:
        owner, repo = self.config.games_owner_repo
        url = (
            f"https://api.github.com/repos/{owner}/{repo}/git/trees/"
            f"{self.config.games_branch}?recursive=1"
        )
        resp = self.sync.session.get(url, timeout=30)
        resp.raise_for_status()
        data = resp.json()
        if data.get("truncated"):
            raise RuntimeError("Repository tree truncated by GitHub API")

        prefix = self.config.games_folder + "/"
        grouped: dict[str, list[dict]] = {}
        for item in data.get("tree", []):
            if item.get("type") != "blob":
                continue
            path = item.get("path", "")
            if not path.startswith(prefix):
                continue
            rel = path[len(prefix):]
            if "/" not in rel:
                continue
            game_name, sub_path = rel.split("/", 1)
            if not game_name or not sub_path:
                continue
            grouped.setdefault(game_name, []).append({
                "path": sub_path,
                "sha": item.get("sha", ""),
                "size": int(item.get("size") or 0),
            })
        for name in grouped:
            grouped[name].sort(key=lambda x: x["path"])
        return grouped

    def _load_local_index(self) -> list[Game] | None:
        path = self.config.index_cache_path
        if not path.exists():
            return None
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            games = []
            for g in raw:
                games.append(Game(
                    number=g["number"],
                    name=g["name"],
                    files=[GameFile(**f) for f in g.get("files", [])],
                ))
            return games
        except Exception:
            return None

    def _save_local_index(self, games: list[Game]):
        try:
            data = [
                {"number": g.number, "name": g.name, "files": [f.__dict__ for f in g.files]}
                for g in games
            ]
            self.config.index_cache_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        except Exception:
            pass

    def _enrich_cached(self, games: list[Game]) -> list[Game]:
        counts = self.state.state.play_counts
        times = self.state.state.playtime_sec
        meta = self.sync.games_meta  # from assets/games_meta.json

        for g in games:
            g.title = meta.get(g.name, {}).get("title") or g.name
            g.tags = meta.get(g.name, {}).get("tags") or []
            g.window = meta.get(g.name, {}).get("window") or {}
            g.cached = (self.config.games_cache_dir / g.name / "index.html").exists()
            g.plays = counts.get(str(g.number), 0)
            g.playtime_sec = times.get(str(g.number), 0.0)
            g.playtime_label = self._fmt_duration(g.playtime_sec)

        # Add Minecraft
        mc = Game(
            number=self.MINECRAFT_NUMBER,
            name=self.MINECRAFT_NAME,
            title="Minecraft",
            launch_mode="minecraft_desktop",
            no_browser=True,
            tags=["Sandbox", "portablemc", "Desktop"],
            window={"width": 1280, "height": 780, "resizable": True},
            plays=counts.get(str(self.MINECRAFT_NUMBER), 0),
            playtime_sec=times.get(str(self.MINECRAFT_NUMBER), 0.0),
        )
        mc.playtime_label = self._fmt_duration(mc.playtime_sec)
        games.append(mc)
        return games

    @staticmethod
    def _fmt_duration(sec: float) -> str:
        s = int(max(0, round(sec)))
        h, r = divmod(s, 3600)
        m, s = divmod(r, 60)
        if h: return f"{h}h {m}m {s}s"
        if m: return f"{m}m {s}s"
        return f"{s}s"

    # ─── Smart cache & launch ───
    def ensure_cached(self, game: Game, force: bool = False, offline_only: bool = False) -> tuple[Path, str]:
        """Returns (game_dir, source_string)."""
        if game.number == self.MINECRAFT_NUMBER:
            return self.config.games_cache_dir / "minecraft", "portablemc"

        dest = self.config.games_cache_dir / game.name
        manifest = dest / ".codex_manifest.json"
        index_html = dest / "index.html"

        if offline_only:
            if not index_html.exists():
                raise RuntimeError(f"'{game.name}' not cached for offline play.")
            return dest, "Offline Cache"

        # Load desired SHAs
        desired = {f.path: f.sha for f in game.files if f.path}
        cached_shas = {}
        if manifest.exists():
            try:
                cached_shas = json.loads(manifest.read_text(encoding="utf-8"))
            except Exception:
                cached_shas = {}

        if force:
            shutil.rmtree(dest, ignore_errors=True)
            cached_shas = {}

        dest.mkdir(parents=True, exist_ok=True)

        # Determine changed files
        changed = [
            f for f in game.files
            if f.path and (not (dest / f.path).exists() or cached_shas.get(f.path) != f.sha)
        ]

        # Remove orphaned files
        if desired:
            for existing in dest.rglob("*"):
                if existing.is_file() and existing.name != ".codex_manifest.json":
                    rel = existing.relative_to(dest).as_posix()
                    if rel not in desired:
                        existing.unlink(missing_ok=True)

        if not changed and index_html.exists():
            return dest, "Local Cache"

        # Download changed files
        total = len(changed)
        done = 0
        dl_bytes = 0
        start = time.monotonic()
        owner, repo = self.config.games_owner_repo

        def download_file(f: GameFile) -> tuple[str, int]:
            rel = f.path
            encoded = "/".join(requests.utils.quote(p) for p in rel.split("/"))
            url = (
                f"https://raw.githubusercontent.com/{owner}/{repo}/"
                f"{self.config.games_branch}/{self.config.games_folder}/"
                f"{game.name}/{encoded}"
            )
            content = self.sync.session.get(url, timeout=60).content

            # Handle LFS pointer
            lfs = self._parse_lfs(content)
            if lfs:
                oid, size = lfs
                lfs_url = self._resolve_lfs(owner, repo, oid, size)
                resp = self.sync.session.get(lfs_url, stream=True, timeout=180)
                resp.raise_for_status()
                content = b"".join(c for c in resp.iter_content(65536) if c)

            out = (dest / rel).resolve()
            if not str(out).startswith(str(dest.resolve())):
                raise RuntimeError(f"Unsafe path: {rel}")
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(content)
            return rel, len(content)

        with ThreadPoolExecutor(max_workers=min(self.config.max_workers, max(1, total))) as pool:
            futures = {pool.submit(download_file, f): f for f in changed}
            for fut in as_completed(futures):
                rel, nbytes = fut.result()
                done += 1
                dl_bytes += nbytes
                cached_shas[rel] = desired.get(rel, "")
                # Progress callback would go here

        manifest.write_text(json.dumps(cached_shas, indent=2), encoding="utf-8")

        if not index_html.exists():
            raise RuntimeError(f"'{game.name}' has no index.html after sync")

        # Update metrics
        self.state.state.metrics["total_downloaded_bytes"] = (
            self.state.state.metrics.get("total_downloaded_bytes", 0) + dl_bytes
        )
        self.state.save()

        return dest, "GitHub Stream"

    def launch(self, game_number: int, force_redownload: bool = False,
               run_mode: str = "app", offline_only: bool = False) -> dict:
        """Launch a game. Returns result dict for UI."""
        games = self.load_index()
        target = next((g for g in games if g.number == game_number), None)
        if not target:
            return {"ok": False, "error": f"Game #{game_number} not found"}

        # Minecraft special case
        if game_number == self.MINECRAFT_NUMBER:
            return self._launch_minecraft()

        # Ensure cached
        try:
            game_dir, source = self.ensure_cached(target, force_redownload, offline_only)
        except Exception as e:
            return {"ok": False, "error": str(e)}

        # Start local server
        port, url = self._start_server(game_number, target.name, game_dir)

        # Record activity
        self._record_launch(target, port, source, offline_only)

        # Handle run mode
        if run_mode == "browser" and not target.no_browser:
            return {
                "ok": True,
                "number": game_number,
                "name": target.display_name,
                "port": port,
                "url": url,
                "mode": "browser",
                "copied": self._copy_to_clipboard(url),
                "instructions": self._browser_instructions(url),
                "source": source,
            }
        else:
            # App mode - open in webview window
            self._open_app_window(url, target, port)
            return {
                "ok": True,
                "number": game_number,
                "name": target.display_name,
                "port": port,
                "url": url,
                "mode": "app",
                "source": source,
            }

    def _start_server(self, number: int, name: str, game_dir: Path) -> tuple[int, str]:
        # Check existing
        for port, info in ServerManager.active_servers.items():
            if info.get("number") == number:
                return port, info["url"]

        port = ServerManager.find_free_port(self.config.base_port + number)
        handler = ServerManager.make_handler(game_dir, self.config.show_boot_overlay)
        server = ServerManager.start_server(port, handler)
        url = f"http://127.0.0.1:{port}/index.html"

        ServerManager.active_servers[port] = {
            "number": number,
            "name": name,
            "url": url,
            "server": server,
            "started_at": time.monotonic(),
        }
        return port, url

    def _record_launch(self, game: Game, port: int, source: str, offline: bool):
        actor = "User"  # would come from auth
        self.state.increment_play(game.number)
        self.state.record_activity({
            "timestamp": time.strftime("%Y-%m-%d %I:%M:%S %p"),
            "user": actor,
            "number": game.number,
            "name": game.name,
            "port": port if not offline else "OFFLINE",
            "source": "Offline Cache" if offline else source,
            "duration_sec": 0.0,
            "duration_label": "0s",
        })
        self.state.save()

    def _launch_minecraft(self) -> dict:
        # Check portablemc
        try:
            import subprocess
            if shutil.which("portablemc") is None:
                subprocess.check_call([sys.executable, "-m", "pip", "install", "portablemc"])
        except Exception as e:
            return {"ok": False, "error": f"Failed to install portablemc: {e}"}

        # Check Java
        if not self._has_java():
            return {
                "ok": False,
                "error": "Java not found. Install via Windows Software Center.",
                "java_instructions": (
                    "1. Open Windows Search → 'Software Center'\n"
                    "2. Search 'Java'\n"
                    "3. Install all Java/JRE results\n"
                    "4. Restart launcher and try again"
                ),
            }

        # Launch
        proc = subprocess.Popen(["portablemc", "start"])

        def watch():
            t0 = time.monotonic()
            proc.wait()
            elapsed = time.monotonic() - t0
            self.state.add_playtime(self.MINECRAFT_NUMBER, elapsed)
            self.state.save()

        threading.Thread(target=watch, daemon=True).start()

        self._record_launch(
            Game(number=self.MINECRAFT_NUMBER, name=self.MINECRAFT_NAME),
            0, "portablemc", False
        )

        return {
            "ok": True,
            "number": self.MINECRAFT_NUMBER,
            "name": self.MINECRAFT_NAME,
            "mode": "app",
            "no_browser": True,
        }

    def _has_java(self) -> bool:
        if shutil.which("java"):
            return True
        if sys.platform == "win32":
            for env in ("JAVA_HOME", "ProgramFiles", "ProgramFiles(x86)"):
                base = os.environ.get(env)
                if base and Path(base).exists():
                    if any(Path(base).rglob("java.exe")):
                        return True
        return False

    def _open_app_window(self, url: str, game: Game, port: int):
        """Open game in a new pywebview window (non-blocking)."""
        # This is called from the main UI thread via the API bridge
        # The actual window creation happens in the UI layer
        pass  # Implemented in UI api.py

    @staticmethod
    def _copy_to_clipboard(text: str) -> bool:
        try:
            import tkinter as tk
            r = tk.Tk()
            r.withdraw()
            r.clipboard_clear()
            r.clipboard_append(text)
            r.update()
            r.destroy()
            return True
        except Exception:
            return False

    @staticmethod
    def _browser_instructions(url: str) -> str:
        return (
            f"Localhost link copied to clipboard:\n{url}\n\n"
            "1. Open your web browser\n"
            "2. Click the address/search bar\n"
            "3. Press Ctrl+V (or Cmd+V) to paste\n"
            "4. Press Enter"
        )

    @staticmethod
    def _parse_lfs(data: bytes) -> tuple[str, int] | None:
        if not data or len(data) > 2048 or b"git-lfs.github.com/spec/v1" not in data:
            return None
        text = data.decode("utf-8", errors="ignore")
        import re
        oid = re.search(r"^oid sha256:([0-9a-f]{64})\s*$", text, re.MULTILINE)
        size = re.search(r"^size (\d+)\s*$", text, re.MULTILINE)
        if oid and size:
            return oid.group(1), int(size.group(1))
        return None

    def _resolve_lfs(self, owner: str, repo: str, oid: str, size: int) -> str:
        batch = f"https://github.com/{owner}/{repo}.git/info/lfs/objects/batch"
        resp = self.sync.session.post(batch, json={
            "operation": "download", "transfers": ["basic"],
            "objects": [{"oid": oid, "size": size}]
        }, headers={"Accept": "application/vnd.git-lfs+json"}, timeout=30)
        resp.raise_for_status()
        obj = resp.json()["objects"][0]
        href = obj.get("actions", {}).get("download", {}).get("href")
        if not href:
            raise RuntimeError("Missing LFS download href")
        return href
