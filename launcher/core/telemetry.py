"""System telemetry, playtime tracking, and Discord Rich Presence."""
from __future__ import annotations
import time
import threading
import platform
import shutil
from pathlib import Path
from dataclasses import dataclass
from typing import Any

try:
    import psutil
    PSUTIL_AVAILABLE = True
except ImportError:
    PSUTIL_AVAILABLE = False

try:
    from pypresence import Presence
    RPC_AVAILABLE = True
except ImportError:
    RPC_AVAILABLE = False

from launcher.core.config import Config
from launcher.core.state import StateManager
from launcher.core.games import GameManager
from launcher.core.server import ServerManager


@dataclass
class SystemStats:
    time: str
    date: str
    battery: dict
    os: str
    arch: str
    python: str
    cpu_percent: float | None
    cpu_cores: int
    ram_percent: float | None
    ram_used: str
    ram_total: str
    cache_size: str
    cached_games: int
    active_servers: int
    proc_mem: str
    proc_threads: int
    pid: int
    uptime: str
    total_playtime: str
    total_launches: int


class Telemetry:
    DISCORD_CLIENT_ID = "123456789012345678"  # Replace with your Discord app ID

    def __init__(self, config: Config, state: StateManager, games: GameManager, servers: ServerManager):
        self.config = config
        self.state = state
        self.games = games
        self.servers = servers
        self._started = time.monotonic()
        self._rpc: Any = None
        self._rpc_thread: threading.Thread | None = None
        self._stop_rpc = threading.Event()
        self._init_discord_rpc()

    def _init_discord_rpc(self):
        if not RPC_AVAILABLE:
            return
        try:
            self._rpc = Presence(self.DISCORD_CLIENT_ID)
            self._rpc.connect()
            self._stop_rpc.clear()
            self._rpc_thread = threading.Thread(target=self._rpc_loop, daemon=True)
            self._rpc_thread.start()
        except Exception:
            self._rpc = None

    def _rpc_loop(self):
        while not self._stop_rpc.is_set():
            try:
                if self.state.state.play_counts:
                    # Show most played game
                    top_game = max(self.state.state.play_counts.items(), key=lambda x: x[1])
                    game_num = int(top_game[0])
                    games_list = self.games.load_index()
                    game = next((g for g in games_list if g.number == game_num), None)
                    if game:
                        self._rpc.update(
                            state=f"Playing {game.display_name}",
                            details=f"Total launches: {self.state.state.metrics.get('total_launches', 0)}",
                            large_image="codex_logo",
                            large_text="CODEX-RETURNS",
                            start=int(self._started),
                        )
            except Exception:
                pass
            time.sleep(15)

    def shutdown(self):
        self._stop_rpc.set()
        if self._rpc:
            try:
                self._rpc.close()
            except Exception:
                pass

    def get_stats(self) -> SystemStats:
        now = time.localtime()
        bat = self._get_battery()
        cpu_p = cpu_c = ram_p = None
        ram_used = ram_total = "N/A"
        proc_mem = "N/A"
        proc_threads = threading.active_count()

        if PSUTIL_AVAILABLE:
            try:
                cpu_p = round(psutil.cpu_percent(interval=0.05), 1)
                cpu_c = psutil.cpu_count(logical=True) or 1
                vm = psutil.virtual_memory()
                ram_p = round(vm.percent, 1)
                ram_used = self._fmt_size(vm.used)
                ram_total = self._fmt_size(vm.total)
                proc = psutil.Process()
                proc_mem = self._fmt_size(proc.memory_info().rss)
                proc_threads = proc.num_threads()
            except Exception:
                pass

        cache_size = self._get_dir_size(self.config.cache_dir)
        cached_games = 0
        if self.config.games_cache_dir.exists():
            cached_games = sum(1 for p in self.config.games_cache_dir.iterdir()
                              if p.is_dir() and (p / "index.html").exists())

        active_servers = len(ServerManager.active_servers)
        total_pt = self.state.state.metrics.get("total_playtime_sec", 0.0)
        total_launches = self.state.state.metrics.get("total_launches", 0)

        return SystemStats(
            time=time.strftime("%I:%M:%S %p", now),
            date=time.strftime("%a, %b %d, %Y", now),
            battery=bat,
            os=f"{platform.system()} {platform.release()}",
            arch=platform.machine() or "Unknown",
            python=platform.python_version(),
            cpu_percent=cpu_p,
            cpu_cores=cpu_c,
            ram_percent=ram_p,
            ram_used=ram_used,
            ram_total=ram_total,
            cache_size=self._fmt_size(cache_size),
            cached_games=cached_games,
            active_servers=active_servers,
            proc_mem=proc_mem,
            proc_threads=proc_threads,
            pid=__import__("os").getpid(),
            uptime=self._fmt_duration(time.monotonic() - self._started),
            total_playtime=self._fmt_duration(total_pt),
            total_launches=total_launches,
        )

    def _get_battery(self) -> dict:
        if PSUTIL_AVAILABLE:
            try:
                bat = psutil.sensors_battery()
                if bat:
                    pct = max(0, min(100, int(round(bat.percent))))
                    return {"percent": pct, "charging": bat.power_plugged,
                            "label": f"{pct}% {'(AC)' if bat.power_plugged else ''}".strip()}
            except Exception:
                pass
        return {"percent": None, "charging": False, "label": "AC / Desktop"}

    def _get_dir_size(self, path: Path) -> int:
        total = 0
        try:
            for p in path.rglob("*"):
                if p.is_file():
                    total += p.stat().st_size
        except Exception:
            pass
        return total

    @staticmethod
    def _fmt_size(n: int) -> str:
        n = max(0, int(n))
        if n < 1024: return f"{n} B"
        if n < 1024**2: return f"{n/1024:.1f} KB"
        if n < 1024**3: return f"{n/1024**2:.2f} MB"
        return f"{n/1024**3:.2f} GB"

    @staticmethod
    def _fmt_duration(sec: float) -> str:
        s = int(max(0, round(sec)))
        h, r = divmod(s, 3600)
        m, s = divmod(r, 60)
        if h: return f"{h}h {m}m {s}s"
        if m: return f"{m}m {s}s"
        return f"{s}s"
