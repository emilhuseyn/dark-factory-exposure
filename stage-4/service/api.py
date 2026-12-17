"""The HTTP API: routing, callers, validation, retries and the order of checks (spec §4).

`Service.handle` serves one request under one lock, so concurrent requests act in some serial
order. A request that changes state is applied and written to the journal before its response
leaves (spec §2: every response sent stays true after a restart; see journal.py). A recorded
response is kept as the exact text that was sent, so a retry gets the same bytes.
"""
from __future__ import annotations

import gc
import json
import logging
import os
import threading
import time
from urllib.parse import parse_qs, unquote

from . import dashboard, planner, rules, transfer
from . import validate as v
from .journal import Journal, canonical
from .state import State
from .versions import ECOSYSTEMS

log = logging.getLogger("exposure")

KEY_LIMIT = 200
LATE_DAYS = 14       # how far before the highest accepted day a scan may be dated (stage 4)
SLOW = 0.25          # seconds: a request slower than this is logged


def built(answer):
    """An answer as a body: some (a scan's) are made only when needed (see state.Answer)."""
    return answer.build() if hasattr(answer, "build") else answer


def settle_memory() -> None:
    """Run after a response has been sent. The state lives long and keeps growing (the past is
    kept), and a full garbage collection over it took 0.2-0.3 s at full volume, landing inside
    some request. So the young objects a request left behind are collected now, and what
    survives is frozen: later collections never walk the long-lived state again. Objects that
    are freed by reference counting (nearly all) are freed as usual."""
    gc.collect(1)
    gc.freeze()


class RawJson(str):
    """A response body that is already JSON text."""


class Html(str):
    """A response body that is an HTML page."""


class Refusal(Exception):
    def __init__(self, status: int, code: str, message: str):
        super().__init__(message)
        self.status, self.code, self.message = status, code, message

    def body(self) -> dict:
        return {"error": {"code": self.code, "message": self.message}}


def not_found(what: str) -> Refusal:
    return Refusal(404, "not_found", what)


def invalid(why: str) -> Refusal:
    return Refusal(422, "validation_failed", why)


# (method, path shape) -> (handler name, callers allowed). "{}" marks an id in the path.
ROUTES = {
    ("POST", ("tokens",)): ("post_token", {"ops"}),
    ("POST", ("releases",)): ("post_release", {"feed"}),
    ("POST", ("yanks",)): ("post_yank", {"feed"}),
    ("POST", ("advisories",)): ("post_advisory", {"feed"}),
    ("POST", ("advisories", "{}", "exploited")): ("post_exploited", {"feed"}),
    ("POST", ("advisories", "{}", "amendments")): ("post_amendment", {"feed"}),
    ("POST", ("advisories", "{}", "withdrawal")): ("post_withdrawal", {"feed"}),
    ("GET", ("advisories", "{}")): ("get_advisory", {"ops"}),
    ("POST", ("deployments", "{}", "scans")): ("post_scan", {"scanner"}),
    ("GET", ("deployments", "{}")): ("get_deployment", {"ops", "team"}),
    ("POST", ("deployments", "{}", "changes")): ("post_change", {"ops"}),
    ("POST", ("freezes",)): ("post_freeze", {"ops", "team"}),
    ("GET", ("exposures",)): ("get_exposures", {"ops", "team"}),
    ("POST", ("plans",)): ("post_plan", {"ops"}),
    ("GET", ("summary",)): ("get_summary", {"ops"}),
    ("POST", ("acceptances",)): ("post_acceptance", {"ops", "team"}),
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


class Service:
    def __init__(self, data_dir: str, planner_mode: str = "best"):
        self.lock = threading.Lock()
        self.planner_mode = planner_mode
        self.journal = Journal(data_dir, transfer.new_digest)
        self.state = self.replay(json.loads(t) for t in self.journal.load())

    # ---- state from records ------------------------------------------------------------

    @staticmethod
    def replay(records) -> State:
        """The state a journal's records make. A record keeps what a retry needs: the request
        body's digest and the response, whose text is left out (None) when it is what applying
        the record's event returns; it is made again here. Records of older stages hold the
        body itself and the response text as that stage sent it."""
        state = State()
        for record in records:
            answer = None
            if record["e"] is not None:
                answer = state.apply(record["e"])
            if record["k"] is not None:
                caller, key, path, body, status, response = record["k"]
                if response is None:       # made into text when a retry asks for it
                    response = answer
                state.keys.setdefault(caller, {})[key] = (path, transfer.body_digest(body),
                                                          status, response)
        return state

    # ---- entry -------------------------------------------------------------------------

    def handle(self, method: str, target: str, headers, raw: bytes) -> tuple[int, object]:
        """Serve one request: (status, body: dict, RawJson, Html or None)."""
        path, _, query = target.partition("?")
        if path == "/dashboard":
            if method != "GET":
                return 405, Refusal(405, "method_not_allowed", "use GET").body()
            return 200, Html(dashboard.PAGE)
        started = time.monotonic()
        self.journal.last_write = 0.0
        try:
            with self.lock:
                waited = time.monotonic() - started
                return self._dispatch(method, path, query, headers, raw)
        except Refusal as r:
            return r.status, r.body()
        finally:
            took = time.monotonic() - started
            if took > SLOW:
                log.warning("slow %s %s: %.0f ms (lock wait %.0f ms, journal %.0f ms)",
                            method, path, took * 1000, waited * 1000,
                            self.journal.last_write * 1000)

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
            raise invalid(str(e)) from None
        return body, key

    def change(self, caller, path, raw, headers, check, decide, late: bool = False):
        """Body → repeated key → stale_time → state → apply, journal, answer.

        `decide(body)` checks the state the request needs (raising `Refusal`) and returns the
        event to apply. A `late` request (a scan) may be dated up to `LATE_DAYS` before the
        highest accepted day, but not before an import's floor."""
        body, key = self.body(raw, headers, check)
        digest = transfer.body_digest(canonical(body))
        recorded = self.state.keys.get(caller, {}).get(key)
        if recorded is not None:
            if recorded[0] == path and recorded[1] == digest:
                text = recorded[3]
                if not isinstance(text, str):          # replayed: rendered on first use
                    text = transfer.response_text(built(text))
                    self.state.keys[caller][key] = (*recorded[:3], text)
                return recorded[2], RawJson(text)
            raise Refusal(409, "idempotency_key_reuse",
                          "this key was used for a different request")
        try:
            lowest = max(self.state.day - LATE_DAYS, self.state.settled) if late \
                else self.state.day
            if body["day"] < lowest:
                raise Refusal(409, "stale_time", f"day {body['day']} is before day {lowest}")
            event = decide(body)
        except Refusal as r:
            status, response, event = r.status, r.body(), None
        else:
            status = event.pop("_status", 200)
            response = built(self.state.apply(event))
        text = transfer.response_text(response)
        kept = None if event is not None else text    # an accepted event's answer is remade
        try:
            self.journal.append({"e": event, "k": [caller, key, path, digest, status, kept]})
        except BaseException:  # the state in memory is ahead of the disk: start again from disk
            log.exception("journal write failed")
            os._exit(70)
        self.state.keys.setdefault(caller, {})[key] = (path, digest, status, text)
        return status, RawJson(text)

    # ---- test endpoints -------------------------------------------------------------------

    def _test(self, method, path, raw):
        if path == "/_test/reset" and method == "POST":
            try:
                body = v.reset_body(v.parse_json(raw))
            except v.Invalid as e:
                raise invalid(str(e)) from None
            record = {"e": {"t": "reset", "body": body}, "k": None}
            state = self.replay([record])
            self.journal.replace([canonical(record)])
            self.state = state
            return 204, None
        if path == "/_test/export" and method == "GET":
            return 200, RawJson(transfer.export_text(self.journal.lines,
                                                    self.journal.digest.hexdigest()))
        if path == "/_test/import" and method == "POST":
            try:
                records, texts, version = transfer.read(transfer.parse(raw))
                state = self.replay(records)
                # After an older stage's document: a stage-1 or stage-2 one keeps no past, so
                # the past before it cannot be read (stage 3, "Upgrades"); and no document
                # older than this stage's tells what was known when, nor may a late scan
                # reach back before it (stage 4, "Upgrades").
                marker = "floor" if version < 3 else "settled" if version < transfer.VERSION \
                    else None
                if marker:
                    floor = {"e": {"t": marker, "day": state.day}, "k": None}
                    state.apply(floor["e"])
                    texts = [*texts, canonical(floor)]
            except (v.Invalid, transfer.NotAnExport) as e:
                raise invalid(f"not an export of this service: {e}") from None
            except Exception:  # pylint: disable=broad-exception-caught
                raise invalid("not an export of this service: the records do not replay") \
                    from None
            self.journal.replace(texts)
            self.state = state
            return 204, None
        if path in ("/_test/reset", "/_test/export", "/_test/import"):
            raise Refusal(405, "method_not_allowed", f"{method} is not allowed here")
        raise not_found("no such route")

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

    @staticmethod
    def check_yank(body):
        """A yank: {ecosystem?, package, version, day}."""
        v.obj(body, "the body", ("package", "version", "day"), ("ecosystem",))
        v.version(v.ecosystem(body), body["version"])
        v.package(body["package"])
        v.day(body)

    def post_release(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("package", "version", "day"), ("ecosystem", "requires"))
            ecosystem = v.ecosystem(body)
            v.version(ecosystem, body["version"])
            v.package(body["package"])
            v.day(body)
            if "requires" in body:
                v.requires(body["requires"], ecosystem, body["package"])

        def decide(body):
            ecosystem = v.ecosystem(body)
            package = (ecosystem, body["package"])
            if self.state.released(package, v.version(ecosystem, body["version"])) is not None:
                raise Refusal(409, "already_released", "this version is already released")
            requires = [{"package": r["package"], "range": {"introduced": r["range"]["introduced"],
                                                            "fixed": r["range"]["fixed"]}}
                        for r in body.get("requires", [])]
            return {"t": "release", "ecosystem": ecosystem, "package": body["package"],
                    "version": body["version"], "day": body["day"], "requires": requires,
                    "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def post_yank(self, caller, path, raw, headers, **_):
        def decide(body):
            ecosystem = v.ecosystem(body)
            package = (ecosystem, body["package"])
            version_key = v.version(ecosystem, body["version"])
            text = self.state.released(package, version_key)
            if text is None:
                raise Refusal(409, "unknown_release", "this version has not been released")
            if version_key in self.state.yanked.get(package, ()):
                raise Refusal(409, "already_yanked", "this release is already yanked")
            return {"t": "yank", "ecosystem": ecosystem, "package": body["package"],
                    "version": text, "day": body["day"]}
        return self.change(caller, path, raw, headers, self.check_yank, decide)

    def post_advisory(self, caller, path, raw, headers, **_):
        fields = ("advisory_id", "package", "ranges", "severity", "likelihood", "day")

        def check(body):
            v.obj(body, "the body", fields, ("ecosystem",))
            v.identifier(body["advisory_id"], "advisory_id")
            v.package(body["package"])
            v.ranges(body["ranges"], v.ecosystem(body))
            v.integer(body["severity"], "severity", 0, 100)
            v.integer(body["likelihood"], "likelihood", 0, 1000)
            v.day(body)

        def decide(body):
            if body["advisory_id"] in self.state.advisories:
                raise Refusal(409, "already_exists", "this advisory is already published")
            return {"t": "advisory", "ecosystem": v.ecosystem(body),
                    **{f: body[f] for f in fields}, "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def advisory(self, advisory_id):
        """The advisory a path names (404 before the body is read)."""
        adv = self.state.advisories.get(advisory_id)
        if adv is None:
            raise not_found(f"no advisory {advisory_id}")
        return adv

    @staticmethod
    def not_withdrawn(adv) -> None:
        if adv.withdrawn_day is not None:
            raise Refusal(409, "withdrawn", "this advisory is withdrawn")

    def post_exploited(self, caller, ids, path, raw, headers, **_):
        adv = self.advisory(ids[0])

        def check(body):
            v.obj(body, "the body", ("day",), ("since",))
            day = v.day(body)
            if "since" in body:
                v.integer(body["since"], "since", 0, day)

        def decide(body):
            self.not_withdrawn(adv)
            if adv.exploited_day is not None:
                raise Refusal(409, "already_exploited", "this advisory is already flagged")
            if body.get("since", adv.published_day) < adv.published_day:
                raise Refusal(409, "before_publication",
                              f"since is before the advisory's publication on day "
                              f"{adv.published_day}")
            return {"t": "exploited", "advisory_id": adv.advisory_id,
                    **{k: body[k] for k in ("day", "since") if k in body}}
        return self.change(caller, path, raw, headers, check, decide)

    def post_amendment(self, caller, ids, path, raw, headers, **_):
        adv = self.advisory(ids[0])

        def check(body):
            v.obj(body, "the body", ("day",), ("ranges", "severity"))
            v.day(body)
            if "ranges" not in body and "severity" not in body:
                raise v.Invalid("an amendment needs ranges or severity")
            if "ranges" in body:
                v.ranges(body["ranges"], adv.package[0])
            if "severity" in body:
                v.integer(body["severity"], "severity", 0, 100)

        def decide(body):
            self.not_withdrawn(adv)
            event = {"t": "amend", "advisory_id": adv.advisory_id, "day": body["day"]}
            if "ranges" in body:
                event["ranges"] = [{"introduced": r["introduced"], "fixed": r["fixed"]}
                                   for r in body["ranges"]]
            if "severity" in body:
                event["severity"] = body["severity"]
            return event
        return self.change(caller, path, raw, headers, check, decide)

    def post_withdrawal(self, caller, ids, path, raw, headers, **_):
        adv = self.advisory(ids[0])

        def check(body):
            v.obj(body, "the body", ("day",))
            v.day(body)

        def decide(body):
            self.not_withdrawn(adv)
            return {"t": "withdraw", "advisory_id": adv.advisory_id, "day": body["day"]}
        return self.change(caller, path, raw, headers, check, decide)

    def post_acceptance(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("deployment_id", "advisory_id", "until", "day"))
            v.identifier(body["deployment_id"], "deployment_id")
            v.identifier(body["advisory_id"], "advisory_id")
            day = v.day(body)
            v.integer(body["until"], "until", day)

        def decide(body):
            dep = self.deployment(caller, body["deployment_id"])
            if body["advisory_id"] not in dep.open:
                raise Refusal(409, "not_exposed",
                              f"{dep.deployment_id} has no open exposure to "
                              f"{body['advisory_id']}")
            return {"t": "accept", "deployment_id": dep.deployment_id,
                    "advisory_id": body["advisory_id"], "until": body["until"],
                    "day": body["day"], "_status": 201}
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
                v.obj(row, f"packages[{i}]", ("package", "version"), ("ecosystem",))
                ecosystem = v.ecosystem(row)
                v.package(row["package"])
                v.version(ecosystem, row["version"])
                if (ecosystem, row["package"]) in seen:
                    raise v.Invalid(f"{ecosystem} {row['package']} is listed twice")
                seen.add((ecosystem, row["package"]))

        def decide(body):
            running = {}
            for row in body["packages"]:
                ecosystem = v.ecosystem(row)
                package = (ecosystem, row["package"])
                if self.state.released(package, v.version(ecosystem, row["version"])) is None:
                    raise Refusal(409, "unknown_release",
                                  f"{ecosystem} {row['package']} {row['version']} "
                                  "is not released")
                running[package] = row["version"]
            # The event keeps what changed since the deployment's scan accepted before it
            # (most scans change one package): the journal and the export stay small.
            before = self.state.deployments[deployment_id].told
            return {"t": "scan", "deployment_id": deployment_id, "day": body["day"],
                    "drop": [list(p) for p in before if p not in running],
                    "set": [[*p, text] for p, text in running.items() if before.get(p) != text]}
        return self.change(caller, path, raw, headers, check, decide, late=True)

    def get_deployment(self, caller, ids, query, **_):
        dep = self.deployment(caller, ids[0])
        day = self.as_of(parse_qs(query, keep_blank_values=True))
        return 200, {"deployment": dep.record() if day is None else dep.record_at(day)}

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

    def post_freeze(self, caller, path, raw, headers, **_):
        def check(body):
            v.obj(body, "the body", ("deployment_id", "from", "until", "day"))
            v.identifier(body["deployment_id"], "deployment_id")
            day = v.day(body)
            start = v.integer(body["from"], "from", day)
            v.integer(body["until"], "until", start)

        def decide(body):
            self.deployment(caller, body["deployment_id"])
            return {"t": "freeze", "deployment_id": body["deployment_id"], "from": body["from"],
                    "until": body["until"], "day": body["day"], "_status": 201}
        return self.change(caller, path, raw, headers, check, decide)

    def as_of(self, params: dict) -> int | None:
        """The `as_of` query parameter (stage 3): a day from the oldest the service can read
        to the highest accepted day, or None when absent or the highest day itself."""
        values = params.get("as_of")
        if not values:
            return None
        day = self.day_param(values[0], "as_of", self.state.as_of_floor)
        return None if day == self.state.day else day

    def day_param(self, text: str, name: str, lowest: int) -> int:
        if not (text.isascii() and text.isdigit()):
            raise invalid(f"{name} must be a day")
        day = int(text)
        if not lowest <= day <= self.state.day:
            raise invalid(f"{name} must be a day from {lowest} to {self.state.day}")
        return day

    def past(self, params: dict) -> tuple[int | None, int | None]:
        """(`as_of`, cut) for a read of the past (stage 4, "Reading what was known"): the day
        read (None: now) and, with `known`, the sequence number before which the requests
        known at the end of day `known` were accepted (None: everything known now)."""
        day = self.as_of(params)
        values = params.get("known")
        if values is None:
            return day, None
        if not params.get("as_of"):
            raise invalid("known needs as_of")
        as_of = self.state.day if day is None else day
        known = self.day_param(values[0], "known", max(as_of, self.state.settled))
        return day, self.state.cut(known)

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
        ecosystem, limit_text, after_text = one("ecosystem"), one("limit"), one("after")
        if ecosystem is not None and ecosystem not in ECOSYSTEMS:
            raise invalid("ecosystem must be one of " + ", ".join(ECOSYSTEMS))
        limit = 100
        if limit_text is not None:
            if not (limit_text.isascii() and limit_text.isdigit()) or not (
                    1 <= int(limit_text) <= 500):
                raise invalid("limit must be 1 to 500")
            limit = int(limit_text)
        after = None
        if after_text is not None:
            parts = after_text.split("/")
            if len(parts) != 2 or not all(rules.is_id(p) for p in parts):
                raise invalid("after must be <deployment_id>/<advisory_id>")
            after = tuple(parts)
        day, cut = self.past(params)
        rows, more = [], False
        for deployment_id in deps:
            if after is not None and deployment_id < after[0]:
                continue
            dep = state.deployments[deployment_id]
            if day is None:
                if ecosystem is not None and not dep.open_ecosystems.get(ecosystem):
                    continue
                exposures = dep.open
            else:
                exposures = dep.open_then(day, cut)
            for advisory_id in sorted(exposures):
                e = exposures[advisory_id]
                if (after is not None and (deployment_id, advisory_id) <= after) or (
                        ecosystem is not None and e.package[0] != ecosystem):
                    continue
                if len(rows) == limit:
                    more = True
                    break
                rows.append(state.row(dep, e, day, cut))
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

    def get_summary(self, query, **_):
        return 200, self.state.summary(*self.past(parse_qs(query, keep_blank_values=True)))
