"""The HTTP API: routing, callers, validation, retries and the order of checks (spec §4).

`Service.handle` serves one request under one lock, so concurrent requests act in some serial
order. A request that changes state is applied, written to the journal and fsynced before its
response leaves (spec §2: every response sent stays true after a restart).
"""
from __future__ import annotations

import bisect
import hashlib
import json
import logging
import os
import threading
from urllib.parse import parse_qs, unquote

from . import planner, rules
from . import validate as v
from .journal import Journal, canonical
from .state import State, exposure_record

log = logging.getLogger("exposure")

EXPORT_FORMAT = "exposure-journal"
EXPORT_VERSION = 1
EXPORT_SALT = b"exposure-export-v1\n"
KEY_LIMIT = 200


class Refusal(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def body(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


def not_found(what: str) -> Refusal:
    return Refusal(404, "not_found", what)


# (method, path shape) -> (handler name, callers allowed). "{}" marks an id in the path.
ROUTES = {
    ("POST", ("tokens",)): ("post_token", {"ops"}),
    ("POST", ("releases",)): ("post_release", {"feed"}),
    ("POST", ("advisories",)): ("post_advisory", {"feed"}),
    ("POST", ("advisories", "{}", "exploited")): ("post_exploited", {"feed"}),
    ("GET", ("advisories", "{}")): ("get_advisory", {"ops"}),
    ("POST", ("deployments", "{}", "scans")): ("post_scan", {"scanner"}),
    ("GET", ("deployments", "{}")): ("get_deployment", {"ops", "team"}),
    ("POST", ("deployments", "{}", "changes")): ("post_change", {"ops"}),
    ("GET", ("exposures",)): ("get_exposures", {"ops", "team"}),
    ("POST", ("plans",)): ("post_plan", {"ops"}),
    ("GET", ("summary",)): ("get_summary", {"ops"}),
}


def match(segments: list[str]):
    """(shape, ids) of the route `segments` names, or None."""
    for _, shape in ROUTES:
        if len(shape) == len(segments) and all(
                s == "{}" or s == seg for s, seg in zip(shape, segments)):
            return shape, [seg for s, seg in zip(shape, segments) if s == "{}"]
    return None


def role_of(caller: str) -> str:
    return "team" if caller.startswith("team:") else caller


def export_digest(texts: list[str]) -> str:
    h = hashlib.sha256(EXPORT_SALT)
    for t in texts:
        h.update(t.encode("ascii"))
        h.update(b"\n")
    return h.hexdigest()


class Service:
    def __init__(self, data_dir: str, planner_mode: str = "best"):
        self.lock = threading.Lock()
        self.planner_mode = planner_mode
        self.journal = Journal(data_dir)
        self.state = self.replay(self.journal.load())

    # ---- state from records ------------------------------------------------------------

    @staticmethod
    def replay(texts: list[str]) -> State:
        state = State()
        for t in texts:
            record = json.loads(t)
            Service.apply_record(state, record)
        return state

    @staticmethod
    def apply_record(state: State, record: dict) -> None:
        if record["e"] is not None:
            state.apply(record["e"])
        if record["k"] is not None:
            caller, key, path, body, status, response = record["k"]
            state.keys.setdefault(caller, {})[key] = (path, body, status, response)

    # ---- entry -------------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, raw: bytes) -> tuple[int, object]:
        """Serve one request: (status, JSON body or None)."""
        path, _, query = target.partition("?")
        try:
            with self.lock:
                return self._dispatch(method, path, query, headers, raw)
        except Refusal as r:
            return r.status, r.body()

    def _dispatch(self, method, path, query, headers, raw):
        if path == "/health":
            if method != "GET":
                raise Refusal(405, "method_not_allowed", "use GET")
            return 200, {"status": "ok"}
        if path.startswith("/_test/"):
            return self._test(method, path, raw)
        segments = [unquote(s) for s in path.strip("/").split("/")] if path.strip("/") else []
        if path != "/" + "/".join(path.strip("/").split("/")):
            raise not_found("no such route")
        found = match(segments)
        if found is None:
            raise not_found("no such route")
        shape, ids = found
        if (method, shape) not in ROUTES:
            raise Refusal(405, "method_not_allowed", f"{method} is not allowed here")
        name, allowed = ROUTES[(method, shape)]
        caller = self.caller(headers)
        if role_of(caller) not in allowed:
            raise Refusal(403, "forbidden", "this caller may not make this call")
        return getattr(self, name)(caller=caller, ids=ids, path=path, query=query,
                                   headers=headers, raw=raw)

    def caller(self, headers) -> str:
        auth = headers.get("Authorization")
        if not auth:
            raise Refusal(401, "unauthenticated", "missing bearer token")
        scheme, _, token = auth.partition(" ")
        if scheme.lower() != "bearer" or not token:
            raise Refusal(401, "unauthenticated", "missing bearer token")
        caller = self.state.callers.get(token)
        if caller is None:
            raise Refusal(401, "unauthenticated", "unknown token")
        return caller

    # ---- the steps every state change takes ------------------------------------------------

    def body(self, raw: bytes, headers, check) -> tuple[dict, str]:
        """The validated body and the Idempotency-Key (spec §4 step 'the body')."""
        try:
            body = v.parse_json(raw)
            check(body)
            key = headers.get("Idempotency-Key")
            if key is None or not 1 <= len(key) <= KEY_LIMIT:
                raise v.Invalid("Idempotency-Key must be 1 to 200 characters")
        except v.Invalid as e:
            raise Refusal(422, "validation_failed", str(e)) from None
        return body, key

    def change(self, caller, path, raw, headers, check, decide):
        """Body → repeated key → stale_time → state → apply, journal, answer.

        `decide(body)` checks the state the request needs (raising `Refusal`) and returns the
        event to apply."""
        body, key = self.body(raw, headers, check)
        body_text = canonical(body)
        recorded = self.state.keys.get(caller, {}).get(key)
        if recorded is not None:
            if recorded[0] == path and recorded[1] == body_text:
                return recorded[2], recorded[3]
            raise Refusal(409, "idempotency_key_reuse",
                          "this key was used for a different request")
        try:
            if body["day"] < self.state.day:
                raise Refusal(409, "stale_time",
                              f"day {body['day']} is before day {self.state.day}")
            event = decide(body)
        except Refusal as r:
            status, response, event = r.status, r.body(), None
        else:
            status, response = None, None
        if event is not None:
            status = event.pop("_status", 200)
            response = self.state.apply(event)
        record = {"e": event, "k": [caller, key, path, body_text, status, response]}
        try:
            self.journal.append(record)
        except BaseException:  # the state in memory is ahead of the disk: start again from disk
            log.exception("journal write failed")
            os._exit(70)
        self.state.keys.setdefault(caller, {})[key] = (path, body_text, status, response)
        return status, response

    # ---- test endpoints -------------------------------------------------------------------

    def _test(self, method, path, raw):
        if path == "/_test/reset" and method == "POST":
            try:
                body = v.reset_body(v.parse_json(raw))
            except v.Invalid as e:
                raise Refusal(422, "validation_failed", str(e)) from None
            record = {"e": {"t": "reset", "body": body}, "k": None}
            state = State()
            state.apply(record["e"])
            self.journal.replace([canonical(record)])
            self.state = state
            return 204, None
        if path == "/_test/export" and method == "GET":
            texts = self.journal.lines
            raw_doc = ('{"format":"%s","version":%d,"records":[%s],"digest":"%s"}' % (
                EXPORT_FORMAT, EXPORT_VERSION, ",".join(texts), export_digest(texts)))
            return 200, RawJson(raw_doc)
        if path == "/_test/import" and method == "POST":
            state, texts = self.read_export(raw)
            self.journal.replace(texts)
            self.state = state
            return 204, None
        if path in ("/_test/reset", "/_test/export", "/_test/import"):
            raise Refusal(405, "method_not_allowed", f"{method} is not allowed here")
        raise not_found("no such route")

    def read_export(self, raw: bytes):
        def bad(why):
            return Refusal(422, "validation_failed", f"not an export of this service: {why}")
        try:
            doc = v.parse_json(raw)
        except v.Invalid as e:
            raise bad(str(e)) from None
        if not isinstance(doc, dict) or set(doc) != {"format", "version", "records", "digest"} \
                or doc["format"] != EXPORT_FORMAT or doc["version"] != EXPORT_VERSION \
                or not isinstance(doc["records"], list) or not isinstance(doc["digest"], str):
            raise bad("unknown format")
        try:
            texts = [canonical(r) for r in doc["records"]]
        except (TypeError, ValueError):
            raise bad("unreadable records") from None
        if export_digest(texts) != doc["digest"]:
            raise bad("the digest does not match")
        try:
            state = State()
            for record in doc["records"]:
                self.apply_record(state, record)
        except Exception:  # pylint: disable=broad-exception-caught
            raise bad("the records do not replay") from None
        return state, texts

    # ---- callers' requests ---------------------------------------------------------------

    def deployment(self, caller, deployment_id):
        dep = self.state.deployments.get(deployment_id)
        if dep is None or (caller.startswith("team:") and dep.team_id != caller[5:]):
            raise not_found(f"no deployment {deployment_id}")
        return dep

    def post_token(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("token", "day"), ("role", "team_id"))
            v.text(body["token"], "token")
            v.day(body)
            if ("role" in body) == ("team_id" in body):
                raise v.Invalid("name exactly one of role and team_id")
            if "role" in body and body["role"] not in ("feed", "scanner"):
                raise v.Invalid("role must be feed or scanner")
            if "team_id" in body:
                v.identifier(body["team_id"], "team_id")

        def decide(body):
            if "team_id" in body and body["team_id"] not in self.state.teams:
                raise not_found(f"no team {body['team_id']}")
            if body["token"] in self.state.held:
                raise Refusal(409, "token_taken", "this token is or was in use")
            who = body["role"] if "role" in body else "team:" + body["team_id"]
            return {"t": "token", "caller": who, "token": body["token"], "day": body["day"]}
        return self.change(caller, path, raw, headers, check, decide)

    def post_release(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("package", "version", "day"))
            v.package(body["package"])
            v.version(body["version"])
            v.day(body)

        def decide(body):
            if (body["package"], body["version"]) in self.state.released:
                raise Refusal(409, "already_released", "this version is already released")
            return {"t": "release", "package": body["package"], "version": body["version"],
                    "day": body["day"], "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def post_advisory(self, caller, path, raw, headers, **_):
        fields = ("advisory_id", "package", "ranges", "severity", "likelihood", "day")

        def check(body):
            v.obj(body, "the body", fields)
            v.identifier(body["advisory_id"], "advisory_id")
            v.package(body["package"])
            v.ranges(body["ranges"])
            v.integer(body["severity"], "severity", 0, 100)
            v.integer(body["likelihood"], "likelihood", 0, 1000)
            v.day(body)

        def decide(body):
            if body["advisory_id"] in self.state.advisories:
                raise Refusal(409, "already_exists", "this advisory is already published")
            return {"t": "advisory", **{f: body[f] for f in fields}, "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def post_exploited(self, caller, ids, path, raw, headers, **_):
        advisory_id = ids[0]
        if advisory_id not in self.state.advisories:
            raise not_found(f"no advisory {advisory_id}")

        def check(body):
            v.obj(body, "the body", ("day",))
            v.day(body)

        def decide(body):
            if self.state.advisories[advisory_id].exploited_day is not None:
                raise Refusal(409, "already_exploited", "this advisory is already flagged")
            return {"t": "exploited", "advisory_id": advisory_id, "day": body["day"]}
        return self.change(caller, path, raw, headers, check, decide)

    def get_advisory(self, ids, **_):
        adv = self.state.advisories.get(ids[0])
        if adv is None:
            raise not_found(f"no advisory {ids[0]}")
        return 200, {"advisory": adv.record()}

    def post_scan(self, caller, ids, path, raw, headers, **_):
        deployment_id = ids[0]
        self.deployment(caller, deployment_id)

        def check(body):
            v.obj(body, "the body", ("day", "packages"))
            v.day(body)
            if not isinstance(body["packages"], list):
                raise v.Invalid("packages must be a list")
            seen = set()
            for i, row in enumerate(body["packages"]):
                v.obj(row, f"packages[{i}]", ("package", "version"))
                v.package(row["package"])
                v.version(row["version"])
                if row["package"] in seen:
                    raise v.Invalid(f"package {row['package']} is listed twice")
                seen.add(row["package"])

        def decide(body):
            for row in body["packages"]:
                if (row["package"], row["version"]) not in self.state.released:
                    raise Refusal(409, "unknown_release",
                                  f"{row['package']} {row['version']} is not released")
            return {"t": "scan", "deployment_id": deployment_id, "day": body["day"],
                    "packages": [{"package": r["package"], "version": r["version"]}
                                 for r in body["packages"]]}
        return self.change(caller, path, raw, headers, check, decide)

    def get_deployment(self, caller, ids, **_):
        return 200, {"deployment": self.deployment(caller, ids[0]).record()}

    def post_change(self, caller, ids, path, raw, headers, **_):
        deployment_id = ids[0]
        self.deployment(caller, deployment_id)

        def check(body):
            v.obj(body, "the body", ("day",), ("criticality", "windows"))
            v.day(body)
            if "criticality" not in body and "windows" not in body:
                raise v.Invalid("a change needs criticality or windows")
            if "criticality" in body:
                v.criticality(body["criticality"])
            if "windows" in body:
                v.windows(body["windows"])

        def decide(body):
            return {"t": "change", "deployment_id": deployment_id,
                    **{k: body[k] for k in ("day", "criticality", "windows") if k in body}}
        return self.change(caller, path, raw, headers, check, decide)

    def get_exposures(self, caller, query, **_):
        params = parse_qs(query, keep_blank_values=True)

        def one(name):
            values = params.get(name)
            return None if not values else values[0]

        state = self.state
        deployment_id = one("deployment_id")
        if deployment_id is not None:
            deps = [self.deployment(caller, deployment_id).deployment_id]
        elif caller.startswith("team:"):
            deps = sorted(d.deployment_id for d in state.deployments.values()
                          if d.team_id == caller[5:])
        else:
            deps = sorted(state.deployments)
        limit_text, after_text = one("limit"), one("after")
        limit = 100
        if limit_text is not None:
            if not (limit_text.isascii() and limit_text.isdigit()) or \
                    not 1 <= int(limit_text) <= 500:
                raise Refusal(422, "validation_failed", "limit must be 1 to 500")
            limit = int(limit_text)
        after = None
        if after_text is not None:
            parts = after_text.split("/")
            if len(parts) != 2 or not all(rules.is_id(p) for p in parts):
                raise Refusal(422, "validation_failed", "after must be <deployment_id>/<advisory_id>")
            after = tuple(parts)
        rows, more = [], False
        start = 0 if after is None else bisect.bisect_left(deps, after[0])
        for deployment_id in deps[start:]:
            dep = state.deployments[deployment_id]
            for advisory_id in sorted(dep.open):
                if after is not None and (deployment_id, advisory_id) <= after:
                    continue
                if len(rows) == limit:
                    more = True
                    break
                rows.append(exposure_record(dep, dep.open[advisory_id],
                                            state.advisories[advisory_id], state.day))
            if more:
                break
        return 200, {"exposures": rows, "has_more": more}

    def post_plan(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("day", "slots"))
            v.day(body)
            v.integer(body["slots"], "slots", 0, 1000)

        def decide(body):
            if body["day"] in self.state.plans:
                raise Refusal(409, "already_planned", f"day {body['day']} already has a plan")
            upgrades = planner.plan(self.state, body["day"], body["slots"], self.planner_mode)
            return {"t": "plan", "day": body["day"], "slots": body["slots"],
                    "upgrades": upgrades, "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def get_summary(self, **_):
        return 200, self.state.summary()


class RawJson(str):
    """A response body that is already JSON text."""
