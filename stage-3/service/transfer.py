"""State transfer (spec §13 and stage 2, "Upgrades"): the export document and its import.

An export is the journal: `{"format", "version", "records", "digest"}`, where `digest` is a
salted sha256 over the canonical records. This service writes version 3. It also imports
version 2 (the stage-2 service: releases require nothing) and version 1 (the stage-1 service:
every package is `plain`, and the responses it completed are kept byte for byte as the
stage-1 service sent them). After importing an older version, reads of the past start at the
highest day the document records.
"""
from __future__ import annotations

import hashlib
import json

from .journal import canonical

FORMAT = "exposure-journal"
VERSION = 3
SALTS = {1: b"exposure-export-v1\n", 2: b"exposure-export-v2\n", 3: b"exposure-export-v3\n"}

# Stage-1 responses were sent with keys in the order its code built them. A stage-1 export
# stores them with sorted keys; this order restores the bytes it sent. It mirrors the response
# builders of the stage-1 service at revision 8ab80f9 (stage-1/service/state.py `record()`s
# and `_token`/`_release`/`_plan`, api.py `Refusal.body`): every key any stage-1 response
# carries, ranked so that each object's keys come out in the order that code wrote them.
# Keys not listed would sort last, alphabetically; stage-1 sends none.
STAGE1_KEY_ORDER = {name: rank for rank, name in enumerate((
    "error", "code", "message", "release", "advisory", "deployment", "token", "plan",
    "advisory_id", "deployment_id", "team_id", "role", "criticality", "windows", "package",
    "version", "ranges", "introduced", "fixed", "severity", "likelihood", "published_day",
    "exploited_day", "packages", "last_scan_day", "day", "slots", "upgrades"))}


class NotAnExport(Exception):
    """The document is not one this service (or the stage-1 service) produced."""


def digest(version: int, texts: list[str]) -> str:
    h = hashlib.sha256(SALTS[version])
    for t in texts:
        h.update(t.encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


def new_digest():
    """The digest of this service's export, fed one canonical record at a time."""
    return hashlib.sha256(SALTS[VERSION])


def export_text(texts: list[str], digest_hex: str) -> str:
    """The export document of a journal whose canonical records are `texts` and whose
    `new_digest` hash is `digest_hex`."""
    return '{"format":"%s","version":%d,"records":[%s],"digest":"%s"}' % (
        FORMAT, VERSION, ",".join(texts), digest_hex)


def response_text(response) -> str | None:
    """How a response body is sent and recorded."""
    return None if response is None else json.dumps(response, separators=(",", ":"))


def _stage1_order(value):
    if isinstance(value, dict):
        return {k: _stage1_order(value[k])
                for k in sorted(value, key=lambda k: (
                    STAGE1_KEY_ORDER.get(k, len(STAGE1_KEY_ORDER)), k))}
    if isinstance(value, list):
        return [_stage1_order(v) for v in value]
    return value


def _from_stage1(record: dict) -> dict:
    """A stage-1 record as this service records it: its response kept as the stage-1 text."""
    if record.get("k") is None:
        return record
    caller, key, path, body, status, response = record["k"]
    return {"e": record["e"],
            "k": [caller, key, path, body, status, response_text(_stage1_order(response))]}


def read(doc) -> tuple[list[dict], bool]:
    """The records of an export document, checked, and whether it comes from an older stage's
    service; raises NotAnExport."""
    if not isinstance(doc, dict) or set(doc) != {"format", "version", "records", "digest"} \
            or doc["format"] != FORMAT or type(doc["version"]) is not int \
            or doc["version"] not in SALTS or not isinstance(doc["records"], list) \
            or not isinstance(doc["digest"], str):
        raise NotAnExport("unknown format")
    try:
        texts = [canonical(r) for r in doc["records"]]
    except (TypeError, ValueError):
        raise NotAnExport("unreadable records") from None
    if digest(doc["version"], texts) != doc["digest"]:
        raise NotAnExport("the digest does not match")
    records = doc["records"]
    if records and not (isinstance(records[0], dict) and isinstance(records[0].get("e"), dict)
                        and records[0]["e"].get("t") == "reset"):
        raise NotAnExport("the records do not start with a reset")
    if doc["version"] == 1:
        records = [_from_stage1(r) for r in records]
    return records, doc["version"] < VERSION
