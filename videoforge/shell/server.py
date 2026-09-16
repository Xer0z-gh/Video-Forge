"""HTTP adapter over KernelService — stdlib only, no framework dependency.

Routes:
  GET  /                     the timeline UI
  GET  /api/state            full editor state
  POST /api/undo             undo one changeset
  POST /api/redo             redo
  POST /api/dispatch         {op: {kind, payload}}  raw op (escape hatch)
  POST /api/edit/<name>      {params...}  named edit builder

Named edits are the ergonomic API; raw dispatch is the escape hatch.
Both route through the session, both journaled, both undoable.
"""

from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from .service import KernelService, ServiceError

STATIC = Path(__file__).parent / "static"
_CONTENT_TYPES = {".html": "text/html; charset=utf-8",
                  ".js": "text/javascript; charset=utf-8",
                  ".css": "text/css; charset=utf-8"}
_MEDIA_TYPES = {".mp4": "video/mp4", ".m4v": "video/mp4", ".mov": "video/mp4",
                ".webm": "video/webm", ".mkv": "video/x-matroska",
                ".m4a": "audio/mp4", ".mp3": "audio/mpeg", ".wav": "audio/wav"}


def parse_range(header: str | None, size: int) -> tuple[int, int] | None:
    """RFC 7233 single byte-range -> (start, end_inclusive), or None to
    serve the full file (also the fallback for malformed/unsatisfiable)."""
    if not header or not header.startswith("bytes=") or size <= 0:
        return None
    spec = header[6:].split(",")[0].strip()
    start_s, sep, end_s = spec.partition("-")
    if not sep:
        return None
    try:
        if start_s == "":            # suffix form: bytes=-N (last N bytes)
            n = int(end_s)
            if n <= 0:
                return None
            return max(size - n, 0), size - 1
        start = int(start_s)
        end = int(end_s) if end_s else size - 1
    except ValueError:
        return None
    if start > end or start >= size:
        return None
    return start, min(end, size - 1)


class _Handler(BaseHTTPRequestHandler):
    # bound per-server by make_server() on a dedicated subclass
    service: KernelService
    lock: threading.Lock  # EditSession/KernelService are not thread-safe;
                          # ThreadingHTTPServer handles requests concurrently,
                          # so every service call is serialized through this

    def log_message(self, *args):  # keep the console clean; build.log is elsewhere
        pass

    # -- helpers --------------------------------------------------------
    def _trusted_request(self) -> bool:
        port = self.server.server_port
        authorities = {f"localhost:{port}", f"127.0.0.1:{port}"}
        if port == 80:
            authorities.update({"localhost", "127.0.0.1"})
        hosts = self.headers.get_all("Host", [])
        origins = self.headers.get_all("Origin", [])
        if (len(hosts) != 1 or hosts[0].lower() not in authorities
                or len(origins) > 1
                or (origins and origins[0] != f"http://{hosts[0]}")
                or self.headers.get("Sec-Fetch-Site") == "cross-site"):
            self._send_json({"error": "Local same-origin requests only"}, status=403)
            return False
        return True

    def _send_json(self, obj, status=200):
        body = json.dumps(obj).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _read_json(self) -> dict:
        length = int(self.headers.get("Content-Length", 0))
        if not length:
            return {}
        raw = self.rfile.read(length)
        try:
            return json.loads(raw) if raw else {}
        except json.JSONDecodeError:
            raise ServiceError("request body is not valid JSON")

    def _serve_static(self, path: str):
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (STATIC / rel).resolve()
        if not target.is_relative_to(STATIC.resolve()) or not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type",
                         _CONTENT_TYPES.get(target.suffix, "application/octet-stream"))
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    # -- routes ---------------------------------------------------------
    def do_GET(self):
        if not self._trusted_request():
            return
        if self.path == "/api/state":
            with self.lock:
                state = self.service.state()
            self._send_json(state)
        elif self.path == "/api/jobs":
            self._send_json(self.service.jobs())  # queue has its own lock
        elif self.path.startswith("/api/peaks/"):
            self._serve_peaks(self.path[len("/api/peaks/"):])
        elif self.path.startswith("/thumb/"):
            self._serve_thumb(self.path[len("/thumb/"):])
        elif self.path.startswith("/media/"):
            self._serve_media(self.path[len("/media/"):].split("?")[0])
        elif self.path.startswith("/api/"):
            self.send_error(404)
        else:
            self._serve_static(self.path.split("?")[0])

    def _serve_media(self, asset_id: str):
        """Range-capable media serving for the program monitor. The path is
        resolved under the lock; the (long) byte stream runs OUTSIDE it so
        playback never blocks editing."""
        if not asset_id.isalnum():
            self.send_error(404)
            return
        from ..export import _resolve_media
        with self.lock:
            asset = self.service.doc.assets.get(asset_id)
            pdir = self.service.project_dir
            target = (_resolve_media(asset.path, pdir)
                      if asset is not None and asset.path and pdir else None)
        if target is None or not target.is_file():
            self.send_error(404)
            return
        size = target.stat().st_size
        rng = parse_range(self.headers.get("Range"), size)
        start, end = rng if rng else (0, size - 1)
        length = end - start + 1
        try:
            self.send_response(206 if rng else 200)
            self.send_header("Content-Type",
                             _MEDIA_TYPES.get(target.suffix.lower(),
                                              "application/octet-stream"))
            self.send_header("Accept-Ranges", "bytes")
            self.send_header("Content-Length", str(length))
            if rng:
                self.send_header("Content-Range", f"bytes {start}-{end}/{size}")
            self.end_headers()
            with open(target, "rb") as f:
                f.seek(start)
                remaining = length
                while remaining > 0:
                    chunk = f.read(min(65536, remaining))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    remaining -= len(chunk)
        except (ConnectionError, BrokenPipeError, OSError):
            pass  # media elements abort connections on every seek — routine

    def _previews_dir(self) -> Path | None:
        pdir = self.service.project_dir
        return (pdir / "kernel" / "previews") if pdir else None

    def _serve_peaks(self, asset_id: str):
        pdir = self._previews_dir()
        target = (pdir / asset_id / "peaks.json") if pdir else None
        if (not asset_id.isalnum() or target is None or not target.is_file()):
            self.send_error(404)
            return
        meta = self.service.previews.get(asset_id, {})
        body = (b'{"per_second": ' + str(meta.get("peaks_per_second", 25)).encode()
                + b', "peaks": ' + target.read_bytes() + b"}")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def _serve_thumb(self, rest: str):
        pdir = self._previews_dir()
        parts = rest.split("/")
        if pdir is None or len(parts) != 2 or not parts[0].isalnum():
            self.send_error(404)
            return
        try:
            n = int(parts[1])
        except ValueError:
            self.send_error(404)
            return
        target = pdir / parts[0] / f"t{n:04d}.jpg"
        if not target.is_file():
            self.send_error(404)
            return
        body = target.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", "image/jpeg")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "max-age=3600")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if not self._trusted_request():
            return
        try:
            with self.lock:
                self._route_post()
        except ServiceError as e:
            self._send_json({"error": str(e)}, status=400)
        except Exception as e:  # never leak a stack trace to the client
            self._send_json({"error": f"internal error: {e}"}, status=500)

    def _route_post(self):
        if self.path == "/api/undo":
            self._send_json(self.service.undo())
        elif self.path == "/api/redo":
            self._send_json(self.service.redo())
        elif self.path == "/api/dispatch":
            body = self._read_json()
            self._send_json(self.service.dispatch_raw(body.get("op", {})))
        elif self.path.startswith("/api/edit/"):
            name = self.path[len("/api/edit/"):]
            self._send_json(self.service.run_edit(name, self._read_json()))
        elif self.path == "/api/suggest":
            self._send_json(self.service.suggest())
        elif self.path == "/api/intent":
            self._send_json(self.service.compile_intent(
                self._read_json().get("request", "")))
        elif self.path == "/api/intent_direct":
            body = self._read_json()
            self._send_json(self.service.named_intent(
                body.get("name", ""), body.get("params", {})))
        elif self.path == "/api/changeset/apply":
            self._send_json(self.service.apply_changeset(
                self._read_json().get("id", "")))
        elif self.path == "/api/changeset/reject":
            self._send_json(self.service.reject_changeset(
                self._read_json().get("id", "")))
        elif self.path == "/api/render":
            self._send_json(self.service.start_render(self._read_json()))
        elif self.path == "/api/clips/analyze":
            self._send_json(self.service.analyze_clips(self._read_json()))
        elif self.path == "/api/clips/export":
            self._send_json(self.service.export_clip(self._read_json()))
        else:
            self.send_error(404)


def make_server(service: KernelService, host: str = "127.0.0.1",
                port: int = 8760) -> ThreadingHTTPServer:
    if host not in {"127.0.0.1", "localhost"}:
        raise ValueError("The unauthenticated editor must bind to loopback")
    # a dedicated subclass per server: two servers in one process must not
    # share service state through _Handler class attributes
    bound = type("BoundHandler", (_Handler,),
                 {"service": service, "lock": threading.Lock()})
    return ThreadingHTTPServer((host, port), bound)


def serve(service: KernelService, host: str = "127.0.0.1", port: int = 8760,
          log=print) -> None:
    server = make_server(service, host, port)
    log(f"VideoForge shell on http://{host}:{port}  (Ctrl+C to stop)")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        log("\nshell stopped")
    finally:
        server.server_close()
