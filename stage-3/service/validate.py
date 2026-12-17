"""Strict request parsing: any failure here is `422 validation_failed` (spec §4)."""
from __future__ import annotations

import json

from . import rules, versions


class Invalid(Exception):
    """The request body (or query) is not what the spec allows."""


def _no_duplicates(pairs):
    obj = {}
    for name, value in pairs:
        if name in obj:
            raise Invalid(f"field {name!r} appears twice")
        obj[name] = value
    return obj


def _no_constants(name):
    raise Invalid(f"{name} is not JSON")


def parse_json(raw: bytes):
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        raise Invalid("the body is not UTF-8") from None
    try:
        return json.loads(text, object_pairs_hook=_no_duplicates, parse_constant=_no_constants)
    except Invalid:
        raise
    except (ValueError, RecursionError):
        raise Invalid("the body is not JSON") from None


def obj(value, where: str, required=(), optional=()) -> dict:
    """`value` as an object with exactly the `required` fields and any of `optional`."""
    if not isinstance(value, dict):
        raise Invalid(f"{where} must be an object")
    for name in required:
        if name not in value:
            raise Invalid(f"{where} is missing {name!r}")
    allowed = set(required) | set(optional)
    for name in value:
        if name not in allowed:
            raise Invalid(f"{where} has an unknown field {name!r}")
    return value


def integer(value, where: str, low: int | None = None, high: int | None = None) -> int:
    if type(value) is not int:  # pylint: disable=unidiomatic-typecheck  (bool is not an integer)
        raise Invalid(f"{where} must be an integer")
    if (low is not None and value < low) or (high is not None and value > high):
        raise Invalid(f"{where} is out of range")
    return value


def day(body) -> int:
    return integer(body["day"], "day", 0)


def text(value, where: str) -> str:
    if not isinstance(value, str) or not value:
        raise Invalid(f"{where} must be a non-empty string")
    return value


def identifier(value, where: str) -> str:
    if not rules.is_id(value):
        raise Invalid(f"{where} is not a valid id")
    return value


def package(value, where: str = "package") -> str:
    if not rules.is_package(value):
        raise Invalid(f"{where} is not a valid package name")
    return value


def ecosystem(body: dict) -> str:
    """The optional `ecosystem` of a release, an advisory or a scan entry (absent: plain)."""
    if "ecosystem" not in body:
        return "plain"
    value = body["ecosystem"]
    if not isinstance(value, str) or value not in versions.ECOSYSTEMS:
        raise Invalid("ecosystem must be one of " + ", ".join(versions.ECOSYSTEMS))
    return value


def version(ecosystem_name: str, value, where: str = "version") -> tuple:
    parsed = versions.key(ecosystem_name, value)
    if parsed is None:
        raise Invalid(f"{where} is not a valid {ecosystem_name} version")
    return parsed


def criticality(value) -> int:
    return integer(value, "criticality", 1, 5)


def windows(value) -> list:
    if not isinstance(value, list) or not value:
        raise Invalid("windows must be a non-empty list")
    for w in value:
        integer(w, "a window", 0, 6)
    if len(set(value)) != len(value):
        raise Invalid("windows must be distinct")
    return value


def one_range(r, ecosystem_name: str, where: str) -> dict:
    """A range (spec §3) with bounds in `ecosystem_name`'s order."""
    obj(r, where, ("introduced", "fixed"))
    bounds = {}
    for name in ("introduced", "fixed"):
        if r[name] is not None:
            bounds[name] = version(ecosystem_name, r[name], name)
    if len(bounds) == 2 and not bounds["introduced"] < bounds["fixed"]:
        raise Invalid("introduced must be older than fixed")
    return r


def ranges(value, ecosystem_name: str) -> list:
    if not isinstance(value, list) or not 1 <= len(value) <= 10:
        raise Invalid("ranges must hold 1 to 10 ranges")
    for i, r in enumerate(value):
        one_range(r, ecosystem_name, f"ranges[{i}]")
    return value


def requires(value, ecosystem_name: str, own_package: str) -> list:
    """A release's `requires` (stage 3): up to 10 {package, range}, each naming another package
    of the release's ecosystem at most once."""
    if not isinstance(value, list) or len(value) > 10:
        raise Invalid("requires must be a list of at most 10 requirements")
    named = set()
    for i, entry in enumerate(value):
        obj(entry, f"requires[{i}]", ("package", "range"))
        package(entry["package"], f"requires[{i}].package")
        if entry["package"] == own_package:
            raise Invalid("a release cannot require its own package")
        if entry["package"] in named:
            raise Invalid(f"requires names {entry['package']} twice")
        named.add(entry["package"])
        one_range(entry["range"], ecosystem_name, f"requires[{i}].range")
    return value


def reset_body(body) -> dict:
    obj(body, "the body", ("teams", "deployments", "feed_token", "scanner_token", "ops_token"))
    if not isinstance(body["teams"], list):
        raise Invalid("teams must be a list")
    if not isinstance(body["deployments"], list):
        raise Invalid("deployments must be a list")
    tokens, team_ids, deployment_ids = [], set(), set()
    for i, team in enumerate(body["teams"]):
        obj(team, f"teams[{i}]", ("team_id", "token"))
        identifier(team["team_id"], "team_id")
        if team["team_id"] in team_ids:
            raise Invalid(f"team {team['team_id']} is listed twice")
        team_ids.add(team["team_id"])
        tokens.append(text(team["token"], "token"))
    for role in ("feed", "scanner", "ops"):
        tokens.append(text(body[role + "_token"], role + "_token"))
    if len(set(tokens)) != len(tokens):
        raise Invalid("tokens must be unique")
    for i, row in enumerate(body["deployments"]):
        obj(row, f"deployments[{i}]", ("deployment_id", "team_id", "criticality", "windows"))
        identifier(row["deployment_id"], "deployment_id")
        if row["deployment_id"] in deployment_ids:
            raise Invalid(f"deployment {row['deployment_id']} is listed twice")
        deployment_ids.add(row["deployment_id"])
        identifier(row["team_id"], "team_id")
        if row["team_id"] not in team_ids:
            raise Invalid(f"deployment {row['deployment_id']} names an unlisted team")
        criticality(row["criticality"])
        windows(row["windows"])
    return body
