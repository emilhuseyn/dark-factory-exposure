"""State transfer (spec §13 and stage 2, "Upgrades"): the export document and its import.

An export is the journal: `{"format", "version", "records", "digest"}`, where `digest` is a
salted sha256 over the canonical records. This service writes version 4. It also imports
version 3 (the stage-3 service: no amendments, withdrawals, late flags, late scans or
acceptances; its advisory responses carry no `amended_day` or `withdrawn_day`), version 2 (the
stage-2 service: releases require nothing) and version 1 (the stage-1 service: every package
is `plain`, and the responses it completed are kept byte for byte as the stage-1 service sent
them). After importing an older version, no late scan or `known` read reaches before the
highest day the document records, and after version 1 or 2 no read of the past either.

A version-3 or version-4 record keeps a request body's sha256 (enough to recognise a retry)
and leaves out the text of a response that applying its event returns: replaying the records
makes it again, byte for byte. Versions 1 and 2 hold both texts. Sequence numbers, and so the
cut points of `known` reads, are made again by the replay: they count the accepted events.
"""
from __future__ import annotations

import hashlib
import json

from .journal import canonical

FORMAT = "exposure-journal"
VERSION = 4
SALTS = {n: b"exposure-export-v%d\n" % n for n in (1, 2, 3, 4)}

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


def _no_constant(name):
    raise NotAnExport(f"{name} is not JSON")


def parse(raw: bytes):
    """An export document as JSON. Its digest is checked next, so the stricter parsing of
    request bodies (duplicate fields) is not needed here."""
    try:
        return json.loads(raw.decode("utf-8"), parse_constant=_no_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        raise NotAnExport("not JSON") from None


def body_digest(body_text: str) -> str:
    """What a record keeps of a request body to recognise a retry: its digest (stage-3
    records), made from the canonical body text that older stages' records hold."""
    if body_text.startswith("sha256:"):
        return body_text
    return "sha256:" + hashlib.sha256(body_text.encode("utf-8")).hexdigest()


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


def _from_stage3(record: dict) -> dict:
    """A stage-3 record as this service records it: an advisory's response made again as the
    stage-3 service made it (without `amended_day` and `withdrawn_day`)."""
    event = record.get("e")
    if event is None or event.get("t") not in ("advisory", "exploited"):
        return record
    return {**record, "e": {**event, "stage": 3}}


def read(doc) -> tuple[list[dict], list[str], int]:
    """The records of an export document, checked, their canonical texts as this service
    journals them, and the version of the document; raises NotAnExport."""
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
    if doc["version"] in (1, 3):
        convert = _from_stage1 if doc["version"] == 1 else _from_stage3
        records = [convert(r) for r in records]
        texts = [canonical(r) for r in records]
    return records, texts, doc["version"]
