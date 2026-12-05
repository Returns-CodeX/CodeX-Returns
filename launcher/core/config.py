"""Configuration with validation, migration, and defaults."""
from __future__ import annotations
import json
import re
from pathlib import Path
from dataclasses import dataclass, field, asdict
from typing import Any, ClassVar
from copy import deepcopy

from launcher.core.state import StateManager  # forward ref handled at runtime


@dataclass
class Config:
    # GitHub repos
    assets_repo_url: str = "https://github.com/Returns-CodeX/assets"
    assets_branch: str = "main"
    games_repo_url: str = "https://github.com/Returns-CodeX/CodeX-files"
    games_branch: str = "files"
    games_folder: str = "files"

    # Launcher behavior
    max_workers: int = 24
    show_boot_overlay: bool = True
    bg_interaction_mode: str = "repel"      # repel | attract | pulse
    bg_density: int = 115
    message_poll_interval_sec: float = 60.0
    auto_check_updates: bool = True
    minimize_to_tray: bool = True
    close_browsers_on_proxy: bool = True
    proxy_warning_acknowledged: bool = False

    # Paths (resolved at runtime)
    _base_dir: Path = field(init=False, repr=False)
    _cache_dir: Path = field(init=False, repr=False)

    # Validation rules
    _VALID_MODES: ClassVar[set[str]] = {"repel", "attract", "pulse"}
    _WORKER_RANGE: ClassVar[tuple[int, int]] = (1, 64)
    _DENSITY_RANGE: ClassVar[tuple[int, int]] = (40, 180)
    _POLL_RANGE: ClassVar[tuple[float, float]] = (15.0, 3600.0)

    def __post_init__(self):
        self._base_dir = Path(__file__).resolve().parents[3]
        self._cache_dir = self._base_dir / ".cache"
        self._validate_and_clamp()

    def _validate_and_clamp(self):
        self.max_workers = max(self._WORKER_RANGE[0], min(self._WORKER_RANGE[1], int(self.max_workers)))
        self.bg_density = max(self._DENSITY_RANGE[0], min(self._DENSITY_RANGE[1], int(self.bg_density)))
        self.message_poll_interval_sec = max(self._POLL_RANGE[0], min(self._POLL_RANGE[1], float(self.message_poll_interval_sec)))
        if self.bg_interaction_mode not in self._VALID_MODES:
            self.bg_interaction_mode = "repel"
        # Ensure URLs are clean
        for attr in ("assets_repo_url", "games_repo_url"):
            val = getattr(self, attr).strip().rstrip("/")
            if val.endswith(".git"):
                val = val[:-4]
            setattr(self, attr, val)

    @property
    def base_dir(self) -> Path:
        return self._base_dir

    @property
    def cache_dir(self) -> Path:
        return self._cache_dir

    @property
    def assets_cache_dir(self) -> Path:
        return self._cache_dir / "assets"

    @property
    def games_cache_dir(self) -> Path:
        return self._cache_dir / "games"

    @property
    def saves_cache_dir(self) -> Path:
        return self._cache_dir / "saves"

    @property
    def index_cache_path(self) -> Path:
        return self._cache_dir / "games_index.json"

    @property
    def user_state_path(self) -> Path:
        return self._cache_dir / "launcher_state.json"

    # ─── GitHub parsing ───
    @property
    def assets_owner_repo(self) -> tuple[str, str]:
        return self._parse_github_url(self.assets_repo_url)

    @property
    def games_owner_repo(self) -> tuple[str, str]:
        return self._parse_github_url(self.games_repo_url)

    @staticmethod
    def _parse_github_url(url: str) -> tuple[str, str]:
        m = re.search(r"github\.com[:/]([^/]+)/([^/]+)$", url.strip().rstrip("/").removesuffix(".git"))
        if m:
            return m.group(1), m.group(2)
        parts = [p for p in url.split("/") if p]
        if len(parts) >= 2:
            return parts[-2], parts[-1]
        raise ValueError(f"Invalid GitHub URL: {url}")

    # ─── Serialization ───
    def to_dict(self) -> dict[str, Any]:
        d = asdict(self)
        # Remove private fields
        return {k: v for k, v in d.items() if not k.startswith("_")}

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "Config":
        # Filter only known fields
        known = {f.name for f in cls.__dataclass_fields__.values() if f.init}
        filtered = {k: v for k, v in data.items() if k in known}
        return cls(**filtered)

    @classmethod
    def load(cls, path: Path | None = None) -> "Config":
        cfg = cls()
        if path is None:
            path = cfg.user_state_path
        if path.exists():
            try:
                raw = json.loads(path.read_text(encoding="utf-8"))
                if isinstance(raw.get("config"), dict):
                    cfg = cls.from_dict(raw["config"])
            except Exception:
                pass
        return cfg

    def save(self, path: Path | None = None):
        if path is None:
            path = self.user_state_path
        path.parent.mkdir(parents=True, exist_ok=True)
        # Merge with existing state
        existing = {}
        if path.exists():
            try:
                existing = json.loads(path.read_text(encoding="utf-8"))
            except Exception:
                pass
        existing["config"] = self.to_dict()
        path.write_text(json.dumps(existing, indent=2), encoding="utf-8")
