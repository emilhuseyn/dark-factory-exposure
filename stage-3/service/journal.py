"""The durable journal: one checksummed line per accepted request, written before the reply.

A record is `{"e": <event or null>, "k": <recorded response or null>}` (see `api.py`). The
journal starts with the reset (or import) that began the current state, so replaying it from
the top rebuilds the state exactly. A torn last line (the process died while writing it) fails
its checksum and is dropped: its response was never sent.

Durability: `append` hands each record to the kernel with one `write` before the response is
sent. A record the kernel has accepted survives the process being killed and the container
being restarted (spec §2), so the reply never waits for the disk. A background thread fsyncs
the journal within `SYNC_DELAY` seconds of a write, so even a machine crash loses at most that
much; an fsync on this path measured stalls of 0.3-0.9 s under Docker, longer than a request
may take. A reset or an import replaces the journal and is fsynced before it answers.
"""
from __future__ import annotations

import json
import logging
import os
import threading
import time
import zlib

SYNC_DELAY = 0.02           # seconds between a write and its fsync, at most (plus the fsync)

log = logging.getLogger("exposure")


def canonical(record) -> str:
    """The one spelling of a record, used both on disk and for export digests."""
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _encode(text: str) -> bytes:
    body = text.encode("ascii")
    return b"%08x " % zlib.crc32(body) + body + b"\n"


class Journal:
    def __init__(self, folder: str, new_digest=None):
        """`new_digest()` starts a hash the records are fed into as they are written, so an
        export does not have to hash the whole journal again."""
        self.folder = folder
        self.new_digest = new_digest
        self.digest = new_digest() if new_digest else None
        self.path = os.path.join(folder, "journal.log")
        os.makedirs(folder, exist_ok=True)
        self.lines: list[str] = []          # canonical records of the current journal
        self.fd: int | None = None
        self.last_write = 0.0               # seconds the last append took (for slow-request logs)
        self._io = threading.Lock()         # the fd is not swapped while it is being synced
        self._dirty = threading.Event()
        threading.Thread(target=self._sync_forever, name="journal-sync", daemon=True).start()

    def load(self) -> list[str]:
        """Read the journal; returns its canonical records and drops a torn tail."""
        self._restart([])
        good = 0
        if os.path.exists(self.path):
            with open(self.path, "rb") as f:
                data = f.read()
            pos = 0
            while pos < len(data):
                end = data.find(b"\n", pos)
                if end < 0:
                    break
                line = data[pos:end]
                if len(line) < 10 or line[8:9] != b" ":
                    break
                body = line[9:]
                try:
                    if int(line[:8], 16) != zlib.crc32(body):
                        break
                    text = body.decode("ascii")
                except ValueError:
                    break
                self._remember(text)
                pos = end + 1
                good = pos
            if good < len(data):
                with open(self.path, "r+b") as f:
                    f.truncate(good)
                    f.flush()
                    os.fsync(f.fileno())
        self._open()
        return list(self.lines)

    def _open(self) -> None:
        self.fd = os.open(self.path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)

    def append(self, record) -> None:
        """Hand one record to the kernel; returns once it survives the process dying."""
        text = canonical(record)
        data = _encode(text)
        started = time.monotonic()
        written = 0
        while written < len(data):
            written += os.write(self.fd, data[written:])
        self.last_write = time.monotonic() - started
        self._remember(text)
        self._dirty.set()

    def replace(self, texts: list[str]) -> None:
        """Atomically make `texts` (canonical records) the whole journal, on disk."""
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"".join(_encode(t) for t in texts))
            f.flush()
            os.fsync(f.fileno())
        with self._io:
            if self.fd is not None:
                os.close(self.fd)
            os.replace(tmp, self.path)
            try:
                fd = os.open(self.folder, os.O_RDONLY)
                try:
                    os.fsync(fd)
                finally:
                    os.close(fd)
            except OSError:
                pass
            self._open()
        self._restart(texts)

    def _restart(self, texts: list[str]) -> None:
        self.lines = []
        self.digest = self.new_digest() if self.new_digest else None
        for text in texts:
            self._remember(text)

    def _remember(self, text: str) -> None:
        self.lines.append(text)
        if self.digest is not None:
            self.digest.update(text.encode("ascii") + b"\n")

    def _sync_forever(self) -> None:
        while True:
            self._dirty.wait()
            time.sleep(SYNC_DELAY)
            self._dirty.clear()
            try:
                with self._io:
                    if self.fd is not None:
                        os.fsync(self.fd)
            except OSError:
                log.exception("journal fsync failed")
