"""Self-update checker with GitHub releases and changelog."""
from __future__ import annotations
import json
import threading
import time
import subprocess
import sys
from pathlib import Path
from dataclasses import dataclass
from typing import Any

import requests

from launcher.core.config import Config


@dataclass
class UpdateInfo:
    available: bool
    current_version: str
    latest_version: str = ""
    changelog: str = ""
    download_url: str = ""
    mandatory: bool = False


class SelfUpdater:
    UPDATE_CHECK_INTERVAL = 3600  # 1 hour
    REPO_API_URL = "https://api.github.com/repos/Returns-CodeX/assets/releases/latest"

    def __init__(self, config: Config):
        self.config = config
        self.current_version = "2.0.0"
        self._last_check = 0.0
        self._update_info: UpdateInfo | None = None
        self._lock = threading.RLock()

    def check_for_updates(self, force: bool = False) -> UpdateInfo:
        with self._lock:
            now = time.monotonic()
            if not force and self._update_info and (now - self._last_check) < self.UPDATE_CHECK_INTERVAL:
                return self._update_info

            self._last_check = now
            try:
                resp = requests.get(self.REPO_API_URL, timeout=15, headers={
                    "Accept": "application/vnd.github+json",
                    "User-Agent": "CODEX-RETURNS-Updater/2.0",
                })
                if resp.status_code == 404:
                    return UpdateInfo(available=False, current_version=self.current_version)
                resp.raise_for_status()
                release = resp.json()

                latest_tag = release.get("tag_name", "").lstrip("v")
                body = release.get("body", "") or ""
                assets = release.get("assets", [])

                # Find Windows installer asset
                download_url = ""
                for asset in assets:
                    name = asset.get("name", "").lower()
                    if name.endswith((".exe", ".msi")) and "codex" in name:
                        download_url = asset.get("browser_download_url", "")
                        break

                available = self._version_compare(latest_tag, self.current_version) > 0
                mandatory = "mandatory" in (release.get("name", "").lower() + body.lower())

                self._update_info = UpdateInfo(
                    available=available,
                    current_version=self.current_version,
                    latest_version=latest_tag,
                    changelog=body[:2000],
                    download_url=download_url,
                    mandatory=mandatory,
                )
            except Exception as e:
                self._update_info = UpdateInfo(
                    available=False, current_version=self.current_version,
                    changelog=f"Update check failed: {e}"
                )
            return self._update_info

    def _version_compare(self, a: str, b: str) -> int:
        """Compare semantic versions. Returns 1 if a>b, -1 if a<b, 0 if equal."""
        def parse(v: str):
            parts = []
            for p in v.split("."):
                try:
                    parts.append(int(p))
                except ValueError:
                    parts.append(p)
            return parts
        pa, pb = parse(a), parse(b)
        for x, y in zip(pa, pb):
            if x != y:
                return 1 if x > y else -1
        if len(pa) != len(pb):
            return 1 if len(pa) > len(pb) else -1
        return 0

    def install_update(self, download_url: str) -> bool:
        """Download and run installer (Windows)."""
        if sys.platform != "win32":
            return False
        try:
            import tempfile
            with tempfile.NamedTemporaryFile(suffix=".exe", delete=False) as f:
                installer_path = Path(f.name)
            # Download
            resp = requests.get(download_url, stream=True, timeout=120)
            resp.raise_for_status()
            with open(installer_path, "wb") as f:
                for chunk in resp.iter_content(8192):
                    f.write(chunk)
            # Run silently
            subprocess.Popen([str(installer_path), "/SILENT", "/NORESTART"], shell=False)
            return True
        except Exception:
            return False
