"""PyWebView window management with hidden console and tray support."""
from __future__ import annotations
import sys
import threading
import webview
from pathlib import Path
from typing import Any, Callable

from launcher.core.config import Config
from launcher.ui.api import LauncherAPI


class LauncherWindow:
    def __init__(self, **services):
        self.services = services
        self.config: Config = services["config"]
        self.api = LauncherAPI(**services)
        self.window: webview.Window | None = None
        self._ui_port: int | None = None
        self._server_thread: threading.Thread | None = None

    def run(self):
        # Start local UI server
        self._ui_port = self._start_ui_server()
        ui_url = f"http://127.0.0.1:{self._ui_port}/ui/index.html"

        # Create window
        self.window = webview.create_window(
            title="Ali's Productions Presents CODEX-RETURNS",
            url=ui_url,
            js_api=self.api,
            width=1360,
            height=860,
            min_size=(900, 600),
            resizable=True,
            text_select=True,
            hidden=True,  # show after setup
        )

        # Apply icon
        icon_path = self._get_icon_path()
        if icon_path:
            self.window.events.shown += lambda: self._apply_icon(icon_path)

        # Handle close
        self.window.events.closing += self._on_closing

        # Start webview (blocks)
        webview.start(debug=False, storage_path=str(self.config.cache_dir))

    def _start_ui_server(self) -> int:
        from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
        from functools import partial

        ui_dir = self.config.assets_cache_dir / "ui"
        ui_dir.mkdir(parents=True, exist_ok=True)

        # Ensure UI files exist
        index = ui_dir / "index.html"
        css = ui_dir / "styles.css"
        js = ui_dir / "app.js"
        execute_py = ui_dir / "execute.py"

        if not index.exists():
            index.write_text(self.api.sync._get_embedded_html(), encoding="utf-8")
        if not css.exists():
            css.write_text(self.api.sync._get_embedded_css(), encoding="utf-8")
        if not js.exists():
            js.write_text(self._get_embedded_js(), encoding="utf-8")
        if not execute_py.exists():
            execute_py.write_text(self._get_embedded_execute_py(), encoding="utf-8")

        handler = partial(SimpleHTTPRequestHandler, directory=str(self.config.assets_cache_dir))
        handler.log_message = lambda *args: None  # silent

        import socket
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            port = s.getsockname()[1]

        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        server.daemon_threads = True
        self._server_thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._server_thread.start()
        return port

    def _get_icon_path(self) -> Path | None:
        for candidate in (
            self.config.assets_cache_dir / "icon.ico",
            self.config.assets_cache_dir / "ui" / "icon.ico",
            Path(__file__).resolve().parents[3] / "assets" / "icon.ico",
        ):
            if candidate.exists():
                return candidate
        return None

    def _apply_icon(self, icon_path: Path):
        if sys.platform == "win32":
            try:
                import ctypes
                hwnd = ctypes.windll.user32.FindWindowW(None, "Ali's Productions Presents CODEX-RETURNS")
                if hwnd:
                    IMAGE_ICON = 1
                    LR_LOADFROMFILE = 0x0010
                    WM_SETICON = 0x0080
                    hicon = ctypes.windll.user32.LoadImageW(None, str(icon_path), IMAGE_ICON, 0, 0, LR_LOADFROMFILE)
                    if hicon:
                        ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 1, hicon)
                        ctypes.windll.user32.SendMessageW(hwnd, WM_SETICON, 0, hicon)
            except Exception:
                pass

    def _on_closing(self):
        # Cleanup
        self.services["servers"].stop_all()
        self.services["proxy"].disable()
        self.services["state"].save()
        self.services["sync"].shutdown()
        self.services["telemetry"].shutdown()

    # ─── Embedded assets ───
    def _get_embedded_js(self) -> str:
        # This would be the full app.js content - truncated here for brevity
        # In production, read from launcher/ui/assets/app.js
        return (Path(__file__).parent / "assets" / "app.js").read_text(encoding="utf-8")

    def _get_embedded_execute_py(self) -> str:
        return '''import winreg
import time
import signal
import sys

# --- Save original values on startup ---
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
except: restore(); sys.exit(0)
'''
