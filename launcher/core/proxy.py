"""
Proxy Mode Manager
- Embeds your execute.py logic (registry locale/proxy manipulation)
- KILLS all browser processes before enabling
- Shows mandatory warning dialog
- Restores on disable / app exit
"""
from __future__ import annotations
import sys
import os
import subprocess
import threading
import time
import signal
import atexit
import winreg
from pathlib import Path
from dataclasses import dataclass
from typing import Callable

from launcher.core.config import Config
from launcher.core.state import StateManager


# ─── Browser process names to kill ───
BROWSER_PROCESSES = {
    "chrome.exe", "msedge.exe", "brave.exe", "firefox.exe",
    "opera.exe", "vivaldi.exe", "iexplore.exe", "safari.exe",
    "chromium.exe", "chrome.canary.exe", "msedgewebview2.exe",
}


@dataclass
class ProxyState:
    enabled: bool = False
    original_settings: dict = None  # saved registry values
    browser_pids_killed: list[int] = None


class ProxyManager:
    """
    Manages the proxy/locale override mode.
    On enable: kills browsers, saves registry, applies English locale + clears proxy.
    On disable: restores registry.
    """

    def __init__(self, config: Config, state: StateManager):
        self.config = config
        self.state = state
        self._state = ProxyState()
        self._lock = threading.RLock()
        self._monitor_thread: threading.Thread | None = None
        self._stop_monitor = threading.Event()

        # Registry paths (from your execute.py)
        self._intl_key = r"Control Panel\International"
        self._geo_key = r"Control Panel\International\Geo"
        self._proxy_key = r"Software\Microsoft\Windows\CurrentVersion\Internet Settings\Connections"
        self._proxy_val = "DefaultConnectionSettings"

        # Register cleanup on exit
        atexit.register(self._cleanup_on_exit)

    # ─── Public API ───
    def is_enabled(self) -> bool:
        with self._lock:
            return self._state.enabled

    def get_status(self) -> dict:
        with self._lock:
            return {
                "enabled": self._state.enabled,
                "warning_acknowledged": self.config.proxy_warning_acknowledged,
            }

    def enable(self, force: bool = False) -> dict:
        """
        Enable proxy mode.
        If force=False and warning not acknowledged, returns error with warning text.
        """
        with self._lock:
            if self._state.enabled:
                return {"ok": True, "already": True}

            if not self.config.proxy_warning_acknowledged and not force:
                return {
                    "ok": False,
                    "requires_confirmation": True,
                    "warning": self._get_warning_text(),
                }

            return self._do_enable()

    def _do_enable(self) -> dict:
        try:
            # 1) Kill browsers
            killed = self._kill_browsers()
            self._state.browser_pids_killed = killed

            # 2) Save & apply registry
            self._save_and_apply_registry()

            self._state.enabled = True
            self.config.proxy_warning_acknowledged = True
            self.config.save()

            # 3) Start monitor thread (re-apply if user changes settings)
            self._start_monitor()

            return {"ok": True, "killed_browsers": len(killed), "pids": killed}
        except Exception as e:
            return {"ok": False, "error": str(e)}

    def disable(self) -> dict:
        with self._lock:
            if not self._state.enabled:
                return {"ok": True, "already": False}
            try:
                self._stop_monitor.clear()
                if self._monitor_thread:
                    self._monitor_thread.join(timeout=2.0)
                self._restore_registry()
                self._state.enabled = False
                self._state.original_settings = None
                self._state.browser_pids_killed = None
                return {"ok": True}
            except Exception as e:
                return {"ok": False, "error": str(e)}

    def toggle(self, force: bool = False) -> dict:
        if self._state.enabled:
            return self.disable()
        return self.enable(force=force)

    # ─── Registry operations (from your execute.py) ───
    def _save_and_apply_registry(self):
        saved = {}

        # Save & set International (Locale)
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._intl_key, 0,
                             winreg.KEY_READ | winreg.KEY_WRITE)
        for name in ("Locale", "LocaleName", "Language"):
            try:
                val, vtype = winreg.QueryValueEx(key, name)
                saved[name] = (val, vtype)
            except FileNotFoundError:
                pass
        # Apply English US
        winreg.SetValueEx(key, "Locale", 0, winreg.REG_SZ, "00000409")
        winreg.SetValueEx(key, "LocaleName", 0, winreg.REG_SZ, "en-US")
        winreg.SetValueEx(key, "Language", 0, winreg.REG_SZ, "00000409")
        winreg.CloseKey(key)

        # Save & set Geo (Nation)
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._geo_key, 0,
                             winreg.KEY_READ | winreg.KEY_WRITE)
        try:
            val, vtype = winreg.QueryValueEx(key, "Nation")
            saved["Nation"] = (val, vtype)
        except FileNotFoundError:
            pass
        winreg.SetValueEx(key, "Nation", 0, winreg.REG_SZ, "191")  # 191 = United States
        winreg.CloseKey(key)

        # Save & delete Proxy
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._proxy_key, 0,
                             winreg.KEY_READ | winreg.KEY_WRITE)
        try:
            val, vtype = winreg.QueryValueEx(key, self._proxy_val)
            saved["proxy"] = (val, vtype)
        except FileNotFoundError:
            pass
        try:
            winreg.DeleteValue(key, self._proxy_val)
        except FileNotFoundError:
            pass
        winreg.CloseKey(key)

        self._state.original_settings = saved

    def _restore_registry(self):
        if not self._state.original_settings:
            return
        saved = self._state.original_settings

        # Restore International
        key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._intl_key, 0, winreg.KEY_WRITE)
        for name in ("Locale", "LocaleName", "Language"):
            if name in saved:
                val, vtype = saved[name]
                winreg.SetValueEx(key, name, 0, vtype, val)
        winreg.CloseKey(key)

        # Restore Geo
        if "Nation" in saved:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._geo_key, 0, winreg.KEY_WRITE)
            val, vtype = saved["Nation"]
            winreg.SetValueEx(key, "Nation", 0, vtype, val)
            winreg.CloseKey(key)

        # Restore Proxy
        if "proxy" in saved:
            key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._proxy_key, 0, winreg.KEY_WRITE)
            val, vtype = saved["proxy"]
            winreg.SetValueEx(key, self._proxy_val, 0, vtype, val)
            winreg.CloseKey(key)

    # ─── Browser killing ───
    def _kill_browsers(self) -> list[int]:
        """Force-kill all known browser processes. Returns list of PIDs killed."""
        killed = []
        if sys.platform != "win32":
            return killed

        try:
            # Use tasklist to get PIDs
            result = subprocess.run(
                ["tasklist", "/FO", "CSV", "/NH"],
                capture_output=True, text=True, check=False
            )
            for line in result.stdout.strip().splitlines():
                # CSV: "Image Name","PID","Session Name","Session#","Mem Usage"
                parts = [p.strip('"') for p in line.split('","')]
                if len(parts) >= 2:
                    img_name = parts[0].lower()
                    if img_name in BROWSER_PROCESSES:
                        try:
                            pid = int(parts[1])
                            # Try graceful then force
                            subprocess.run(["taskkill", "/PID", str(pid)], capture_output=True)
                            time.sleep(0.1)
                            subprocess.run(["taskkill", "/F", "/PID", str(pid)], capture_output=True)
                            killed.append(pid)
                        except Exception:
                            pass
        except Exception:
            pass
        return killed

    # ─── Monitor thread (re-apply if registry changes) ───
    def _start_monitor(self):
        self._stop_monitor.clear()
        self._monitor_thread = threading.Thread(target=self._monitor_loop, daemon=True)
        self._monitor_thread.start()

    def _monitor_loop(self):
        while not self._stop_monitor.is_set():
            time.sleep(5.0)
            if not self._state.enabled:
                break
            # Re-apply if values drifted (optional, can be noisy)
            # For now, just ensure proxy stays deleted
            try:
                key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._proxy_key, 0, winreg.KEY_READ)
                try:
                    winreg.QueryValueEx(key, self._proxy_val)
                    # Proxy reappeared - delete again
                    winreg.CloseKey(key)
                    key = winreg.OpenKey(winreg.HKEY_CURRENT_USER, self._proxy_key, 0, winreg.KEY_WRITE)
                    winreg.DeleteValue(key, self._proxy_val)
                    winreg.CloseKey(key)
                except FileNotFoundError:
                    winreg.CloseKey(key)
            except Exception:
                pass

    # ─── Cleanup ───
    def _cleanup_on_exit(self):
        if self._state.enabled:
            self.disable()

    # ─── Warning text ───
    def _get_warning_text(self) -> str:
        return (
            "⚠️  PROXY MODE WARNING  ⚠️\n\n"
            "Enabling Proxy Mode will:\n"
            "  1. FORCE-CLOSE all browser windows (Chrome, Edge, Brave, Firefox, Opera, etc.)\n"
            "  2. Change your system locale to English (US)\n"
            "  3. Clear your system proxy settings\n\n"
            "Your browsers will NOT be able to reopen until you disable Proxy Mode.\n"
            "All unsaved work in browser tabs WILL BE LOST.\n\n"
            "This is intended for launching games that require a clean locale/proxy environment.\n\n"
            "Type 'I UNDERSTAND' in the confirmation dialog to proceed."
        )
