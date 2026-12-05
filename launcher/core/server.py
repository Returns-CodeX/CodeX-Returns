"""Local HTTP servers for game hosting (with boot overlay injection)."""
from __future__ import annotations
import threading
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from functools import partial
from pathlib import Path
from typing import Callable
import re


class GameBootHandler(SimpleHTTPRequestHandler):
    """Serves game files, injects boot overlay into HTML."""
    boot_enabled = True
    _boot_snippet = ""

    def __init__(self, *args, directory: str = None, **kwargs):
        if directory is None:
            directory = str(Path.cwd())
        self.directory = Path(directory).resolve()
        super().__init__(*args, **kwargs)

    def log_message(self, format, *args):
        pass  # Silent

    def end_headers(self):
        self.send_header("Cache-Control", "no-store, must-revalidate")
        super().end_headers()

    def do_GET(self):
        from urllib.parse import urlparse
        parsed = urlparse(self.path)
        clean = "/index.html" if parsed.path in ("", "/") else parsed.path
        fs_path = (self.directory / clean.lstrip("/")).resolve()

        # Security: prevent directory traversal
        if not str(fs_path).startswith(str(self.directory)):
            self.send_error(403)
            return

        # Inject boot overlay into HTML files
        if fs_path.is_file() and fs_path.suffix.lower() in (".html", ".htm"):
            try:
                raw = fs_path.read_text(encoding="utf-8", errors="replace")
                snippet = self._get_boot_snippet()
                if snippet and "codex-browser-boot" not in raw:
                    if "<body" in raw.lower():
                        raw = re.sub(r"(<body[^>]*>)", r"\1" + snippet, raw, count=1, flags=re.IGNORECASE)
                    else:
                        raw = snippet + raw
                encoded = raw.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                self.wfile.write(encoded)
                return
            except Exception:
                pass

        # Fallback to default file serving
        super().do_GET()

    @classmethod
    def set_boot_enabled(cls, enabled: bool):
        cls.boot_enabled = enabled

    @classmethod
    def _get_boot_snippet(cls) -> str:
        if not cls.boot_enabled:
            return ""
        if not cls._boot_snippet:
            cls._boot_snippet = """
<!-- CODEX-RETURNS GAME BOOT OVERLAY -->
<style id="codex-boot-style">
#codex-browser-boot {
    position: fixed; inset: 0; z-index: 2147483647;
    background: radial-gradient(circle at center, #1c0206 0%, #000000 78%);
    color: #f5f5f5; font-family: system-ui, -apple-system, sans-serif;
    display: flex; flex-direction: column; align-items: center; justify-content: center; gap: 12px;
    transition: opacity 0.45s ease;
}
#codex-browser-boot.fade-out { opacity: 0; pointer-events: none; }
.cx-sub { font-size: 12px; letter-spacing: 3px; text-transform: uppercase; color: #ff3355; }
.cx-logo { font-size: clamp(28px, 6vw, 56px); font-weight: 900; letter-spacing: 3px; color: #ff0022; }
</style>
<div id="codex-browser-boot">
    <div class="cx-sub">Ali's Productions Presents</div>
    <div class="cx-logo">CODEX-RETURNS</div>
</div>
<script id="codex-boot-script">
(function() {
    function done() {
        const el = document.getElementById("codex-browser-boot");
        const st = document.getElementById("codex-boot-style");
        const sc = document.getElementById("codex-boot-script");
        if (!el) return;
        el.classList.add("fade-out");
        setTimeout(() => { el.remove(); st && st.remove(); sc && sc.remove(); }, 480);
    }
    if (document.readyState === "complete") setTimeout(done, 700);
    else window.addEventListener("load", () => setTimeout(done, 700), { once: true });
})();
</script>
"""
        return cls._boot_snippet


class ServerManager:
    """Manages all running game servers."""
    active_servers: dict[int, dict] = {}
    _lock = threading.RLock()

    @classmethod
    def find_free_port(cls, preferred: int | None = None) -> int:
        import socket
        if preferred:
            with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
                s.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
                try:
                    s.bind(("127.0.0.1", preferred))
                    return preferred
                except OSError:
                    pass
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
            s.bind(("127.0.0.1", 0))
            return s.getsockname()[1]

    @classmethod
    def make_handler(cls, game_dir: Path, boot_enabled: bool) -> Callable:
        GameBootHandler.set_boot_enabled(boot_enabled)
        return partial(GameBootHandler, directory=str(game_dir))

    @classmethod
    def start_server(cls, port: int, handler: Callable) -> ThreadingHTTPServer:
        server = ThreadingHTTPServer(("127.0.0.1", port), handler)
        server.daemon_threads = True
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        return server

    @classmethod
    def stop_server(cls, port: int):
        with cls._lock:
            info = cls.active_servers.pop(port, None)
        if not info:
            return
        try:
            info["server"].shutdown()
            info["server"].server_close()
        except Exception:
            pass

    @classmethod
    def stop_all(cls):
        with cls._lock:
            ports = list(cls.active_servers.keys())
        for p in ports:
            cls.stop_server(p)

    @classmethod
    def get_servers_list(cls) -> list[dict]:
        with cls._lock:
            import time
            now = time.monotonic()
            return [
                {
                    "port": port,
                    "number": info["number"],
                    "name": info["name"],
                    "url": info["url"],
                    "elapsed": cls._fmt_duration(now - info["started_at"]),
                }
                for port, info in sorted(cls.active_servers.items())
            ]

    @staticmethod
    def _fmt_duration(sec: float) -> str:
        s = int(max(0, round(sec)))
        h, r = divmod(s, 3600)
        m, s = divmod(r, 60)
        if h: return f"{h}h {m}m {s}s"
        if m: return f"{m}m {s}s"
        return f"{s}s"
