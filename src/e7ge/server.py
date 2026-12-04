"""Small local web server for the viewer. Binds to 127.0.0.1 only."""

from __future__ import annotations

import json
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from importlib import resources
from pathlib import Path

from e7ge.overview import build_overview
from e7ge.save import load_save, parse_save

_CONTENT_TYPES = {".html": "text/html; charset=utf-8", ".js": "text/javascript; charset=utf-8",
                  ".css": "text/css; charset=utf-8", ".svg": "image/svg+xml"}
_MAX_UPLOAD = 200 * 1024 * 1024


class SaveSource:
    """Keeps the current save, reloading the file when it changes on disk."""

    def __init__(self, path: Path | None):
        self._lock = threading.Lock()
        self.path = path
        self._mtime: float | None = None
        self._overview: dict | None = None
        self._uploaded = False

    def set_path(self, path: Path) -> None:
        with self._lock:
            self.path, self._mtime, self._overview, self._uploaded = path, None, None, False

    def set_uploaded(self, data: dict, name: str) -> None:
        overview = build_overview(parse_save(data))
        overview["savePath"] = f"{name} (uploaded)"
        with self._lock:
            self._overview, self._uploaded, self._mtime = overview, True, None

    def overview(self) -> dict:
        with self._lock:
            if self._uploaded and self._overview is not None:
                return self._overview
            if self.path is None:
                raise FileNotFoundError("No save file chosen yet.")
            if not self.path.is_file():
                raise FileNotFoundError(f"Save file not found: {self.path}")
            mtime = self.path.stat().st_mtime
            if self._overview is None or mtime != self._mtime:
                self._overview = build_overview(load_save(self.path))
                self._mtime = mtime
            return self._overview


def _make_handler(source: SaveSource):
    web = resources.files("e7ge") / "web"

    class Handler(BaseHTTPRequestHandler):
        server_version = "E7GearEquipper"

        def log_message(self, fmt, *args):  # keep the console quiet
            pass

        def _json(self, payload, status=HTTPStatus.OK):
            body = json.dumps(payload).encode("utf-8")
            self.send_response(status)
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def _error(self, message, status=HTTPStatus.BAD_REQUEST):
            self._json({"error": message}, status)

        def _read_body(self) -> bytes:
            length = int(self.headers.get("Content-Length") or 0)
            if length > _MAX_UPLOAD:
                raise ValueError("File too large.")
            return self.rfile.read(length)

        def _same_origin(self) -> bool:
            # Reject cross-site form posts: browsers send Origin on POST.
            origin = self.headers.get("Origin")
            host = self.headers.get("Host", "")
            return origin is None or origin in (f"http://{host}",)

        def do_GET(self):
            path = self.path.split("?", 1)[0]
            if path == "/api/overview":
                try:
                    self._json(source.overview())
                except FileNotFoundError as e:
                    self._json({"error": str(e), "needsSave": True,
                                "savePath": str(source.path) if source.path else None}, HTTPStatus.NOT_FOUND)
                except (ValueError, json.JSONDecodeError) as e:
                    self._error(f"Could not read the save file: {e}", HTTPStatus.UNPROCESSABLE_ENTITY)
                return
            name = "index.html" if path in ("/", "") else path.lstrip("/")
            if "/" in name or name.startswith("."):
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            f = web / name
            if not f.is_file():
                self.send_error(HTTPStatus.NOT_FOUND)
                return
            body = f.read_bytes()
            self.send_response(HTTPStatus.OK)
            self.send_header("Content-Type", _CONTENT_TYPES.get(Path(name).suffix, "application/octet-stream"))
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            if not self._same_origin():
                self._error("Cross-origin request refused.", HTTPStatus.FORBIDDEN)
                return
            try:
                body = self._read_body()
                if self.path == "/api/save-path":
                    path = Path(json.loads(body or b"{}").get("path", "")).expanduser()
                    source.set_path(path)
                    self._json(source.overview())
                elif self.path.startswith("/api/upload"):
                    name = self.headers.get("X-File-Name") or "save.json"
                    source.set_uploaded(json.loads(body.decode("utf-8-sig")), name)
                    self._json(source.overview())
                else:
                    self.send_error(HTTPStatus.NOT_FOUND)
            except FileNotFoundError as e:
                self._error(str(e), HTTPStatus.NOT_FOUND)
            except (ValueError, json.JSONDecodeError, UnicodeDecodeError) as e:
                self._error(f"Could not read the save file: {e}", HTTPStatus.UNPROCESSABLE_ENTITY)

    return Handler


def make_server(save_path: Path | None, host: str = "127.0.0.1", port: int = 8765) -> ThreadingHTTPServer:
    return ThreadingHTTPServer((host, port), _make_handler(SaveSource(save_path)))
