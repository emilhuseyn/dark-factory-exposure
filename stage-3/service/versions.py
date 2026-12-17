"""Versions of the four ecosystems (stage 2, "Versions"): grammar and order.

`key(ecosystem, text)` parses a version once into a tuple that Python compares in the
ecosystem's order; two texts are the same version exactly when their keys are equal. Records
keep the text a request wrote; every comparison uses keys.
"""
from __future__ import annotations

import functools
import re

ECOSYSTEMS = ("plain", "wren", "heron", "crane")
LONGEST = 64

_N = r"(?:0|[1-9][0-9]{0,8})"                       # a number: no leading zero, at most 9 digits
_PLAIN = re.compile(rf"({_N})\.({_N})\.({_N})")
_IDENT = r"[0-9A-Za-z-]+"
_WREN = re.compile(rf"({_N})\.({_N})\.({_N})(?:-({_IDENT}(?:\.{_IDENT})*))?"
                   rf"(?:\+{_IDENT}(?:\.{_IDENT})*)?")
_HERON = re.compile(rf"(?:({_N})!)?({_N}(?:\.{_N}){{0,4}})(?:(a|b|rc)({_N})|\.(post|dev)({_N}))?")
_CRANE = re.compile(rf"(?:({_N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_NUMBER = re.compile(_N)
_DIGITS = re.compile(r"[0-9]+")
_RUNS = re.compile(r"([^0-9]*)([0-9]*)")

# heron suffixes, oldest first: .dev < a < b < rc < none < .post
_HERON_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}


def _plain(text):
    found = _PLAIN.fullmatch(text)
    return None if found is None else tuple(int(n) for n in found.groups())


def _wren(text):
    found = _WREN.fullmatch(text)
    if found is None:
        return None
    core = tuple(int(n) for n in found.groups()[:3])
    if found[4] is None:
        return core, 1, ()                    # a release is newer than any of its pre-releases
    identifiers = []
    for identifier in found[4].split("."):
        if identifier.isdigit():
            if not _NUMBER.fullmatch(identifier):
                return None                   # a numeric identifier must be a number
            identifiers.append((1, int(identifier)))     # numeric: newer than alphanumeric
        else:
            identifiers.append((0, identifier))
    return core, 0, tuple(identifiers)        # a shorter equal prefix is older (tuple order)


def _heron(text):
    found = _HERON.fullmatch(text)
    if found is None:
        return None
    epoch, release, pre, pre_n, other, other_n = found.groups()
    numbers = [int(n) for n in release.split(".")]
    while numbers and numbers[-1] == 0:       # the shorter release is taken as followed by zeros
        numbers.pop()
    kind, n = (pre, pre_n) if pre else (other, other_n)
    return int(epoch or 0), tuple(numbers), _HERON_RANK[kind], int(n or 0)


def _char(c: str) -> int:
    """crane: `~` < end of a run (0) < letters < `.` < `+`."""
    if c == "~":
        return -1
    if c == ".":
        return 1000
    if c == "+":
        return 1001
    return ord(c)                             # letters, as strings


_EMPTY = ((0,), 0)                            # an empty non-digit run and an empty digit run
_RUN_PAIRS = LONGEST + 1                      # more (non-digit, digit) pairs than any part has


def _crane_part(text: str) -> tuple:
    """A part as its (non-digit run, digit run) pairs, padded with empty pairs to one length,
    so that a part that runs out compares as empty runs (the end of a run, and 0)."""
    runs = [(tuple(map(_char, letters)) + (0,), int(digits or 0))
            for letters, digits in _RUNS.findall(text) if letters or digits]
    return (*runs, *[_EMPTY] * (_RUN_PAIRS - len(runs)))


def _crane(text):
    found = _CRANE.fullmatch(text)
    if found is None or any(len(run) > 9 for run in _DIGITS.findall(text)):
        return None
    epoch, upstream, revision = found.groups()
    return int(epoch or 0), _crane_part(upstream), _crane_part(revision or "0")


_PARSERS = {"plain": _plain, "wren": _wren, "heron": _heron, "crane": _crane}


def key(ecosystem: str, text) -> tuple | None:
    """The comparable key of `text` in `ecosystem`, or None when it is not a version there
    (including anything that is not a string: a list or an object from a request body)."""
    if not isinstance(text, str) or not text.isascii() or len(text) > LONGEST:
        return None
    return _parsed(ecosystem, text)


@functools.lru_cache(maxsize=65536)
def _parsed(ecosystem: str, text: str) -> tuple | None:
    return _PARSERS[ecosystem](text)
