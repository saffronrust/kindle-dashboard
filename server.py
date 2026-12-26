"""Lightweight HTTP server that serves the Kindle Voyage E-Ink dashboard."""

from __future__ import annotations

import argparse
import json
import os
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

from collectors import collect_all, compute_state_version, get_local_ip
from renderer import render_png_bytes

PREVIEW_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Kindle Voyage Dashboard Preview</title>
  <style>
    body {
      margin: 0;
      min-height: 100vh;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      background: #18181b;
      color: #e4e4e7;
      font-family: system-ui, -apple-system, sans-serif;
      gap: 14px;
      padding: 20px;
      box-sizing: border-box;
    }
    .bezel {
      background: #0f0f11;
      padding: 26px 46px 26px 28px;
      border-radius: 26px;
      box-shadow: 0 24px 60px rgba(0,0,0,0.6), inset 0 0 0 2px #27272a;
    }
    img {
      display: block;
      width: min(86vw, 1000px);
      max-height: 80vh;
      height: auto;
      border-radius: 4px;
      background: #fff;
    }
    .meta {
      font-size: 13px;
      color: #a1a1aa;
    }
    a { color: #d4d4d8; }
  </style>
</head>
<body>
  <div class="bezel">
    <img id="dash" src="/dashboard.png" alt="Kindle Dashboard" />
  </div>
  <div class="meta">
    Kindle Voyage Landscape (1448×1072) · Auto-refreshes every __REFRESH__s ·
    <a href="/dashboard.png" target="_blank">Raw PNG</a> ·
    <a href="/kindle">Kindle Browser Mode</a>
  </div>
  <script>
    setInterval(() => {
      document.getElementById('dash').src = '/dashboard.png?t=' + Date.now();
    }, __REFRESH__ * 1000);
  </script>
</body>
</html>
"""

KINDLE_BROWSER_HTML = """<!doctype html>
<html>
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1, maximum-scale=1, user-scalable=no" />
  <title>Dashboard</title>
  <style>
    html, body {
      margin: 0;
      padding: 0;
      width: 100%;
      height: 100%;
      background: #fff;
      overflow: hidden;
    }
    .wrap {
      width: 100%;
      height: 100%;
      display: -webkit-flex;
      display: flex;
      -webkit-align-items: center;
      align-items: center;
      -webkit-justify-content: center;
      justify-content: center;
    }
    img {
      display: block;
      max-width: 100%;
      max-height: 100%;
      width: auto;
      height: auto;
    }
  </style>
</head>
<body>
  <div class="wrap">
    <img id="dash" src="/dashboard.png?rotate=__ROTATE__&t=__TS__" alt="Dashboard" />
  </div>
  <script>
    (function() {
      var refreshMs = __REFRESH__ * 1000;
      var baseUrl = "/dashboard.png?rotate=__ROTATE__&t=";
      var imgEl = document.getElementById("dash");

      function updateDashboard() {
        var loader = new Image();
        loader.onload = function() {
          imgEl.src = loader.src;
        };
        loader.src = baseUrl + (new Date().getTime());
      }

      setInterval(updateDashboard, refreshMs);
    })();
  </script>
</body>
</html>
"""


class DashboardCache:
    """Caches the rendered PNG for a short TTL so rapid requests stay instant."""

    def __init__(self, ttl_sec: float, use_12h: bool, port: int, default_dark: bool = False) -> None:
        self.ttl_sec = ttl_sec
        self.use_12h = use_12h
        self.port = port
        self.default_dark = default_dark
        self._lock = threading.Lock()
        self._state = None
        self._png: bytes = b""
        self._state_dict: dict = {}
        self._updated_at: float = 0.0
        self._kindle_bat: int | None = None
        self._kindle_chg: bool = False
        self._version: str = ""

    def get_version(self, kindle_bat: int | None = None, kindle_chg: bool | None = None) -> tuple[str, bool]:
        """Lightweight 20-byte version check for instant Kindle change detection."""
        with self._lock:
            bat_changed = False
            if kindle_bat is not None and kindle_bat != self._kindle_bat:
                self._kindle_bat = kindle_bat
                bat_changed = True
            if kindle_chg is not None and kindle_chg != self._kindle_chg:
                self._kindle_chg = kindle_chg
                bat_changed = True

            now = time.monotonic()
            if self._state is None or bat_changed or (now - self._updated_at) >= self.ttl_sec:
                state = collect_all()
                self._state = state
                self._version = f"{compute_state_version(state)}-{self._kindle_bat}-{int(self._kindle_chg)}"
                self._png = b""  # invalidate PNG cache so next /dashboard.png renders fresh
                self._state_dict = self._build_state_dict(state)
                self._updated_at = now
            return self._version, bool(self._state.pc_locked)

    def _build_state_dict(self, state) -> dict:
        return {
            "timestamp": state.now.isoformat(),
            "hostname": state.pc.hostname,
            "pc_locked": state.pc_locked,
            "kindle_battery_pct": self._kindle_bat,
            "kindle_charging": self._kindle_chg,
            "cpu_name": state.pc.cpu_name,
            "cpu_pct": round(state.pc.cpu_pct, 1),
            "cpu_temp_c": round(state.pc.cpu_temp_c, 1) if state.pc.cpu_temp_c is not None else None,
            "cpu_watts": round(state.pc.cpu_watts, 1) if state.pc.cpu_watts is not None else None,
            "gpu_pct": round(state.pc.gpu.util_pct, 1) if state.pc.gpu.available else None,
            "gpu_temp_c": round(state.pc.gpu.temp_c, 1) if state.pc.gpu.available else None,
            "gpu_watts": round(state.pc.gpu.power_w, 1) if state.pc.gpu.power_w is not None else None,
            "ram_pct": round(state.pc.ram_pct, 1),
            "net_down_mbps": round(state.pc.net_down_mbps, 2),
            "net_up_mbps": round(state.pc.net_up_mbps, 2),
            "gaming": {
                "active": state.gaming.active,
                "cpu_max_temp_c": state.gaming.cpu_max_temp_c,
                "gpu_max_temp_c": state.gaming.gpu_max_temp_c,
            },
            "audio": {
                "vol_muted": state.audio.vol_muted,
                "mic_muted": state.audio.mic_muted,
                "vol_pct": state.audio.vol_pct,
            },
            "weather": {
                "available": state.weather.available,
                "city": state.weather.city,
                "temp_c": state.weather.temp_c,
                "condition": state.weather.condition,
                "humidity_pct": state.weather.humidity_pct,
            },
            "media": {
                "active": state.media.active,
                "status": state.media.status,
                "source": state.media.source_name,
                "title": state.media.title,
                "artist": state.media.artist,
                "album": state.media.album,
            },
            "gmail": {
                "configured": state.gmail.configured,
                "unread_count": state.gmail.unread_count,
            },
        }

    def get(
        self,
        force: bool = False,
        rotate: int = 0,
        dark: bool | None = None,
        kindle_bat: int | None = None,
        kindle_chg: bool | None = None,
    ) -> tuple[bytes, dict]:
        use_dark = self.default_dark if dark is None else dark
        with self._lock:
            bat_changed = False
            if kindle_bat is not None and kindle_bat != self._kindle_bat:
                self._kindle_bat = kindle_bat
                bat_changed = True
            if kindle_chg is not None and kindle_chg != self._kindle_chg:
                self._kindle_chg = kindle_chg
                bat_changed = True

            now = time.monotonic()
            if force or bat_changed or self._state is None or (now - self._updated_at) >= self.ttl_sec:
                state = collect_all()
                self._state = state
                self._version = f"{compute_state_version(state)}-{self._kindle_bat}-{int(self._kindle_chg)}"
                self._state_dict = self._build_state_dict(state)
                self._png = b""
                self._updated_at = now

            if rotate in (90, 180, 270) or use_dark != self.default_dark:
                return (
                    render_png_bytes(
                        self._state,
                        use_12h=self.use_12h,
                        port=self.port,
                        rotate=rotate,
                        dark=use_dark,
                        kindle_bat=self._kindle_bat,
                        kindle_charging=self._kindle_chg,
                    ),
                    self._state_dict,
                )

            if not self._png:
                self._png = render_png_bytes(
                    self._state,
                    use_12h=self.use_12h,
                    port=self.port,
                    rotate=0,
                    dark=self.default_dark,
                    kindle_bat=self._kindle_bat,
                    kindle_charging=self._kindle_chg,
                )
            return self._png, self._state_dict


def make_handler(cache: DashboardCache, refresh_sec: int):
    class Handler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            path = parsed.path
            qs = parse_qs(parsed.query)
            if path == "/dashboard.png":
                try:
                    rotate = int(qs.get("rotate", ["0"])[0])
                except ValueError:
                    rotate = 0
                theme_param = qs.get("theme", [""])[0].lower()
                dark = True if theme_param == "dark" else (False if theme_param == "light" else None)
                kindle_bat = None
                if "bat" in qs:
                    try:
                        kindle_bat = max(0, min(100, int(qs["bat"][0])))
                    except ValueError:
                        kindle_bat = None
                kindle_chg = None
                if "chg" in qs:
                    kindle_chg = qs["chg"][0] in ("1", "true", "yes")
                png, data = cache.get(rotate=rotate, dark=dark, kindle_bat=kindle_bat, kindle_chg=kindle_chg)
                self.send_response(200)
                self.send_header("Content-Type", "image/png")
                self.send_header("Content-Length", str(len(png)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Kindle-Sleep", "1" if data.get("pc_locked") else "0")
                self.end_headers()
                self.wfile.write(png)
            elif path == "/api/version":
                kindle_bat = None
                if "bat" in qs:
                    try:
                        kindle_bat = max(0, min(100, int(qs["bat"][0])))
                    except ValueError:
                        kindle_bat = None
                kindle_chg = None
                if "chg" in qs:
                    kindle_chg = qs["chg"][0] in ("1", "true", "yes")
                ver, locked = cache.get_version(kindle_bat=kindle_bat, kindle_chg=kindle_chg)
                body = ver.encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.send_header("Cache-Control", "no-store")
                self.send_header("X-Kindle-Sleep", "1" if locked else "0")
                self.end_headers()
                self.wfile.write(body)
            elif path == "/api/state":
                _, data = cache.get()
                body = json.dumps(data, indent=2).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            elif path == "/kindle":
                try:
                    rotate = int(qs.get("rotate", ["270"])[0])
                except ValueError:
                    rotate = 270
                html = (
                    KINDLE_BROWSER_HTML.replace("__REFRESH__", str(refresh_sec))
                    .replace("__ROTATE__", str(rotate))
                    .replace("__TS__", str(int(time.time())))
                    .encode("utf-8")
                )
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            elif path in ("/", "/preview"):
                html = PREVIEW_HTML.replace("__REFRESH__", str(refresh_sec)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Content-Length", str(len(html)))
                self.end_headers()
                self.wfile.write(html)
            else:
                self.send_error(404)

        def log_message(self, fmt: str, *args) -> None:
            ts = time.strftime("%H:%M:%S")
            print(f"[{ts}] {self.address_string()} - {fmt % args}")

    return Handler


def main() -> None:
    parser = argparse.ArgumentParser(description="Kindle Voyage Desk Dashboard Server")
    parser.add_argument("--host", default="0.0.0.0", help="Bind address (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=8080, help="HTTP port (default: 8080)")
    parser.add_argument("--refresh", type=int, default=15, help="Preview/browser refresh seconds (default: 15)")
    parser.add_argument("--24h", dest="use_24h", action="store_true", help="Use 24-hour clock format (default: 12-hour)")
    parser.add_argument("--dark", action="store_true", help="Use dark / inverted E-Ink theme by default")
    parser.add_argument("--render-once", type=str, default="", help="Render once to a PNG path and exit")
    args = parser.parse_args()
    use_12h = not args.use_24h

    if args.render_once:
        state = collect_all()
        png = render_png_bytes(state, use_12h=use_12h, port=args.port, dark=args.dark)
        out_path = Path(args.render_once)
        out_path.write_bytes(png)
        print(f"Rendered {out_path.resolve()} ({len(png):,} bytes)")
        return

    cache = DashboardCache(ttl_sec=2.0, use_12h=use_12h, port=args.port, default_dark=args.dark)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(cache, args.refresh))
    ip = get_local_ip()
    print("=" * 60)
    print("  Kindle Voyage Desk Dashboard Server")
    print(f"  PC Preview:     http://localhost:{args.port}/")
    print(f"  Kindle PNG URL: http://{ip}:{args.port}/dashboard.png")
    print(f"  Kindle Browser: http://{ip}:{args.port}/kindle")
    print("  Press Ctrl+C to stop.")
    print("=" * 60)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nStopping server...")
        server.server_close()


if __name__ == "__main__":
    main()
