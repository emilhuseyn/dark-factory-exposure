"""Start the Exposure service (stage 2): `python -m service` (PORT, DATA_DIR, PLANNER from the environment)."""
from __future__ import annotations

import gc
import json
import logging
import os
import sys
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from .api import Html, RawJson, Service, settle_memory

MAX_BODY = 512 * 1024 * 1024


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    service: Service = None  # set in main()

    def log_message(self, *args):  # quiet: one line per request is too much at volume
        pass

    def _read_body(self) -> bytes | None:
        if "chunked" in (self.headers.get("Transfer-Encoding") or "").lower():
            parts = []
            while True:
                size = int(self.rfile.readline().split(b";")[0].strip() or b"0", 16)
                if size == 0:
                    while self.rfile.readline() not in (b"\r\n", b"\n", b""):
                        pass
                    return b"".join(parts)
                parts.append(self.rfile.read(size))
                self.rfile.readline()
        length = self.headers.get("Content-Length")
        if length is None:
            return b""
        try:
            n = int(length)
        except ValueError:
            return None
        if n < 0 or n > MAX_BODY:
            return None
        return self.rfile.read(n)

    def _serve(self):
        try:
            raw = self._read_body()
        except (ValueError, OSError):
            raw = None
        if raw is None:
            self.close_connection = True
            self._send(422, {"error": {"code": "validation_failed",
                                       "message": "unreadable request body"}})
            return
        try:
            status, body = self.service.handle(self.command, self.path, self.headers, raw)
        except Exception:  # pylint: disable=broad-exception-caught
            logging.exception("request failed")
            status, body = 500, {"error": {"code": "internal", "message": "internal error"}}
        self._send(status, body)
        settle_memory()

    def _send(self, status, body):
        kind = "application/json"
        if body is None:
            data = b""
        elif isinstance(body, Html):
            data, kind = body.encode("utf-8"), "text/html; charset=utf-8"
        elif isinstance(body, RawJson):
            data = body.encode("utf-8")
        else:
            data = json.dumps(body, separators=(",", ":")).encode("utf-8")
        self.send_response(status)
        if data:
            self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        if data:
            self.wfile.write(data)

    do_GET = do_POST = do_PUT = do_PATCH = do_DELETE = do_OPTIONS = _serve


class Server(ThreadingHTTPServer):
    daemon_threads = True
    request_queue_size = 256


def watch_collections() -> None:
    """Log full garbage collections long enough to slow a request."""
    started = [0.0]

    def callback(phase, info):
        if info.get("generation") != 2:
            return
        if phase == "start":
            started[0] = time.monotonic()
        elif time.monotonic() - started[0] > 0.1:
            logging.warning("full garbage collection took %.0f ms",
                            (time.monotonic() - started[0]) * 1000)
    gc.callbacks.append(callback)


def main() -> None:
    logging.basicConfig(level=logging.INFO, stream=sys.stderr,
                        format="%(asctime)s %(levelname)s %(message)s")
    port = int(os.environ.get("PORT", "8080"))
    data_dir = os.environ.get("DATA_DIR", "/data")
    mode = os.environ.get("PLANNER", "best").strip().lower()
    if mode not in ("best", "start"):
        sys.exit(f"PLANNER must be 'best' or 'start', not {mode!r}")
    watch_collections()
    Handler.service = Service(data_dir, mode)
    settle_memory()                     # the replayed journal is long-lived
    logging.info("exposure service on port %d, data in %s, planner %s", port, data_dir, mode)
    Server(("0.0.0.0", port), Handler).serve_forever()


if __name__ == "__main__":
    main()
