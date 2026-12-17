"""The durable journal: one checksummed line per accepted request, fsynced before the reply.

A record is `{"e": <event or null>, "k": <recorded response or null>}` (see `api.py`). The
journal starts with the reset (or import) that began the current state, so replaying it from
the top rebuilds the state exactly. A torn last line (the process died while writing it) fails
its checksum and is dropped: its response was never sent.
"""
from __future__ import annotations

import json
import os
import zlib


def canonical(record) -> str:
    """The one spelling of a record, used both on disk and for export digests."""
    return json.dumps(record, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


class Journal:
    def __init__(self, folder: str):
        self.folder = folder
        self.path = os.path.join(folder, "journal.log")
        os.makedirs(folder, exist_ok=True)
        self.lines: list[str] = []          # canonical records of the current journal
        self.handle = None

    def load(self) -> list[str]:
        """Read the journal; returns its canonical records and drops a torn tail."""
        self.lines = []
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
                self.lines.append(text)
                pos = end + 1
                good = pos
            if good < len(data):
                with open(self.path, "r+b") as f:
                    f.truncate(good)
                    f.flush()
                    os.fsync(f.fileno())
        self.handle = open(self.path, "ab")
        return list(self.lines)

    @staticmethod
    def _encode(text: str) -> bytes:
        body = text.encode("ascii")
        return b"%08x " % zlib.crc32(body) + body + b"\n"

    def append(self, record) -> None:
        """Write one record durably; returns only once it is on disk."""
        text = canonical(record)
        self.handle.write(self._encode(text))
        self.handle.flush()
        os.fsync(self.handle.fileno())
        self.lines.append(text)

    def replace(self, texts: list[str]) -> None:
        """Atomically make `texts` (canonical records) the whole journal."""
        tmp = self.path + ".tmp"
        with open(tmp, "wb") as f:
            f.write(b"".join(self._encode(t) for t in texts))
            f.flush()
            os.fsync(f.fileno())
        if self.handle is not None:
            self.handle.close()
        os.replace(tmp, self.path)
        try:
            fd = os.open(self.folder, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            pass
        self.handle = open(self.path, "ab")
        self.lines = list(texts)
