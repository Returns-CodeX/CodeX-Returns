#!/usr/bin/env python3
"""
CODEX-RETURNS Launcher — Entry Point
Runs completely hidden (no console window) on Windows.
"""
import sys
import os
import signal
import atexit
from pathlib import Path

# ─── Ensure single instance (Windows) ───
if sys.platform == "win32":
    import ctypes
    mutex = ctypes.windll.kernel32.CreateMutexW(None, False, "Global\\CODEX_RETURNS_SINGLE_INSTANCE")
    if ctypes.windll.kernel32.GetLastError() == 183:  # ERROR_ALREADY_EXISTS
        # Bring existing window to front
        import win32gui
        import win32con
        hwnd = win32gui.FindWindowW(None, "Ali's Productions Presents CODEX-RETURNS")
        if hwnd:
            win32gui.ShowWindow(hwnd, win32con.SW_RESTORE)
            win32gui.SetForegroundWindow(hwnd)
        sys.exit(0)

# ─── Hide console immediately (before any imports) ───
if sys.platform == "win32":
    try:
        ctypes.windll.user32.ShowWindow(ctypes.windll.kernel32.GetConsoleWindow(), 0)
    except Exception:
        pass
    # Also detach from parent console if launched from cmd
    ctypes.windll.kernel32.FreeConsole()

# ─── Now safe to import heavy modules ───
from launcher.ui.webview import LauncherWindow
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

def main():
    # Initialize core services
    config = Config.load()
    state = StateManager(config)
    auth = AuthManager(config, state)
    sync = SyncEngine(config, auth)
    games = GameManager(config, state, sync)
    servers = ServerManager(config)
    proxy = ProxyManager(config, state)
    telemetry = Telemetry(config, state, games, servers)
    updater = SelfUpdater(config)
    msg_admin = MessageAdmin(config, sync, auth)
    user_admin = UserAdmin(config, sync, auth)

    # Initial sync (non-blocking)
    sync.schedule_initial_sync()

    # Create and run window (this blocks until close)
    window = LauncherWindow(
        config=config,
        state=state,
        auth=auth,
        sync=sync,
        games=games,
        servers=servers,
        proxy=proxy,
        telemetry=telemetry,
        updater=updater,
        msg_admin=msg_admin,
        user_admin=user_admin,
    )

    # Graceful shutdown handlers
    def shutdown():
        servers.stop_all()
        proxy.disable()
        state.save()
        sync.shutdown()

    atexit.register(shutdown)
    signal.signal(signal.SIGINT, lambda *_: sys.exit(0))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))

    window.run()

if __name__ == "__main__":
    main()
