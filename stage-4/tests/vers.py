"""My own account of the four ecosystems' versions, written from the stage-2 spec text only.

key(ecosystem, text) -> comparable key, or ValueError for text that is not a version.
Two versions are "the same version" when their keys are equal.
"""
from __future__ import annotations

import re

N = r"(?:0|[1-9][0-9]{0,8})"
ECOSYSTEMS = ("plain", "wren", "heron", "crane")
LONGEST = 64

_PLAIN = re.compile(rf"({N})\.({N})\.({N})")
_WREN = re.compile(rf"({N})\.({N})\.({N})(?:-([0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*))?"
                   r"(?:\+[0-9A-Za-z-]+(?:\.[0-9A-Za-z-]+)*)?")
_HERON = re.compile(rf"(?:({N})!)?({N}(?:\.{N}){{0,4}})(?:(a|b|rc)({N})|\.(post|dev)({N}))?")
_CRANE = re.compile(rf"(?:({N}):)?([0-9][0-9A-Za-z.+~]*)(?:-([0-9A-Za-z.+~]+))?")
_RANK = {"dev": 0, "a": 1, "b": 2, "rc": 3, None: 4, "post": 5}


def _plain(text):
    m = _PLAIN.fullmatch(text)
    if not m:
        raise ValueError(text)
    return tuple(int(x) for x in m.groups())


def _wren(text):
    m = _WREN.fullmatch(text)
    if not m:
        raise ValueError(text)
    core = tuple(int(x) for x in m.groups()[:3])
    if m[4] is None:
        return core, (1,)                       # a release is newer than any pre-release
    ids = []
    for ident in m[4].split("."):
        if re.fullmatch(r"[0-9]+", ident):
            if not re.fullmatch(N, ident):
                raise ValueError(text)
            ids.append((1, int(ident), ""))     # numeric is newer than alphanumeric
        else:
            ids.append((0, 0, ident))
    return core, (0, tuple(ids))


def _heron(text):
    m = _HERON.fullmatch(text)
    if not m:
        raise ValueError(text)
    epoch, release, pre, pre_n, other, other_n = m.groups()
    nums = [int(x) for x in release.split(".")]
    while nums and nums[-1] == 0:
        nums.pop()
    kind, n = (pre, pre_n) if pre else (other, other_n)
    return int(epoch or 0), tuple(nums), _RANK[kind], int(n or 0)


def _w(ch):
    if ch == "~":
        return -1
    if ch == ".":
        return 1000
    if ch == "+":
        return 1001
    return ord(ch)                              # letters, in string order


def _part(text):
    runs = []
    for letters, digits in re.findall(r"([^0-9]*)([0-9]*)", text):
        if letters or digits:
            runs.append((tuple(_w(c) for c in letters) + (0,), int(digits or 0)))
    return tuple(runs) + (((0,), 0),)           # the end of a part: older than any letter


def _crane(text):
    m = _CRANE.fullmatch(text)
    if not m or re.search(r"[0-9]{10}", text):
        raise ValueError(text)
    epoch, upstream, revision = m.groups()
    return int(epoch or 0), _part(upstream), _part(revision or "0")


_PARSE = {"plain": _plain, "wren": _wren, "heron": _heron, "crane": _crane}


def key(ecosystem: str, text: str):
    if not isinstance(text, str) or not text.isascii() or len(text) > LONGEST or not text:
        raise ValueError(text)
    return _PARSE[ecosystem](text)


def valid(ecosystem: str, text) -> bool:
    try:
        key(ecosystem, text)
        return True
    except (ValueError, TypeError):
        return False


def same(ecosystem, a, b) -> bool:
    return key(ecosystem, a) == key(ecosystem, b)


def older(ecosystem, a, b) -> bool:
    return key(ecosystem, a) < key(ecosystem, b)


def inside(ecosystem, v, ranges) -> bool:
    at = key(ecosystem, v)
    return any((r["introduced"] is None or at >= key(ecosystem, r["introduced"]))
               and (r["fixed"] is None or at < key(ecosystem, r["fixed"])) for r in ranges)


# --- tables: strictly ascending chains, groups of the same version, valid and invalid text ------

CHAINS = {
    "plain": ["0.0.0", "0.0.1", "0.1.0", "1.0.0", "1.9.0", "1.10.0", "2.0.0", "10.0.0",
              "999999999.0.0"],
    "wren": ["0.9.9", "1.0.0-Z", "1.0.0-a", "1.0.0-a-b", "1.0.0-alpha", "1.0.0-alpha.beta",
             "1.0.0-alpha.1", "1.0.0-beta", "1.0.0-beta.2", "1.0.0-beta.11", "1.0.0-rc.1",
             "1.0.0-rc.1.0", "1.0.0-rc.2", "1.0.0-0", "1.0.0-1", "1.0.0-2", "1.0.0-10", "1.0.0-10.0",
             "1.0.0", "1.0.1-alpha", "1.0.1", "1.1.0", "2.0.0", "10.0.0"],
    "heron": ["0.9", "1.0.dev0", "1.0.dev1", "1.0a0", "1.0a1", "1.0b0", "1.0rc0", "1.0rc1", "1.0",
              "1.0.post0", "1.0.post1", "1.0.0.0.1", "1.0.1.dev0", "1.0.1", "1.1", "1.10", "2.0",
              "1!0.1", "1!0.2", "2!0.0"],
    "crane": ["0.9", "1.0~~", "1.0~", "1.0~rc1", "1.0~rc2", "1.0", "1.0-1", "1.0-2", "1.0-10",
              "1.0A", "1.0a", "1.0b", "1.0.0", "1.0.1", "1.0+dfsg1", "1.1", "1.10", "1:0.1", "2:0.0"],
}

SAME = {
    "plain": [],
    "wren": [("1.0.0", "1.0.0+b1"), ("1.0.0", "1.0.0+001"), ("1.0.0+1", "1.0.0+2"),
             ("1.0.0-rc.1", "1.0.0-rc.1+x.y"), ("1.0.0-alpha+a", "1.0.0-alpha+b")],
    "heron": [("1.0", "1.0.0"), ("1.0", "1.0.0.0.0"), ("1.0", "0!1.0"), ("1.0rc1", "1.0.0rc1"),
              ("1.0.post1", "1.0.0.post1"), ("1!1.0", "1!1.0.0.0.0"), ("1.0.dev0", "0!1.0.0.dev0"),
              ("2.0", "2.0.0")],
    "crane": [("1.2", "1.2-0"), ("1.2", "0:1.2"), ("1.2", "1.02"), ("1.2-0", "1.2-00"),
              ("1:1.2", "1:1.2-0"), ("1.0", "1.0-000"), ("1.2", "0:01.002-0"), ("1.0~rc1", "1.0~rc01"),
              ("1.0-1", "1.0-01")],
}

VALID = {
    "plain": ["0.0.0", "1.2.3", "123456789.123456789.123456789"],
    "wren": ["1.0.0", "1.4.0-rc.2", "1.4.0+exp.7", "1.4.0-rc.2+exp.7", "1.0.0-0", "1.0.0+001",
             "1.0.0-a.0-0", "1.0.0-00a", "1.0.0--", "1.0.0-a+b.c-d", "1.0.0-123456789",
             "1.0.0+" + "a" * 58, "1.0.0-A.b.9", "0.0.0-0.0.0"],
    "heron": ["2.0", "1.4.2", "1!0.3", "2.0rc1", "2.0.post3", "3.1.dev0", "1.0.0.0.0", "0!1.0",
              "1", "0", "1a0", "123456789!1.0", "1.0b123456789", "1.2.3.4.5a1", "1.0.post0"],
    "crane": ["1.2", "1.2-3", "2:0.9~rc1-1", "1.10+dfsg.1", "001.0", "1.0-001", "1.0", "1~", "1+",
              "1..0", "1.", "0:1.0", "123456789:1.0", "1a-.", "1.0-~", "1.0-+", "1.0-a", "1" + "a" * 63,
              "999999999.999999999-999999999"],
}

INVALID = {
    "plain": ["", "1.2", "1.2.3.4", "01.2.3", "1.2.03", "1.2.3-rc1", "1.2.3+b", "v1.2.3", " 1.2.3",
              "1.2.3 ", "1.2.3\n", "1234567890.0.0", "1.2.", ".1.2", "1.0.0rc1", "1!1.0.0", "1:1.0.0"],
    "wren": ["", "1.0", "1.0.0.0", "01.0.0", "1.0.0-", "1.0.0+", "1.0.0-a..b", "1.0.0-01",
             "1.0.0-a.01", "1.0.0-0.01", "1.0.0-a_b", "1.0.0-é", "1.0.0-rc.1+", "1.0.0+a..b",
             "1.0.0+a b", "1.0.0-a+", "1.0.0-1234567890", "1.0.0\n", "v1.0.0", "1.0.0-.a", "1.0.0-a.",
             "1.0.0+.a", "1.0.0 ", "1.0.0-+b", "1.0.0+" + "a" * 59, "1.0.0-a-+b+c"],
    "heron": ["", "1.", ".1", "1..0", "1.0.0.0.0.0", "1.0c1", "1.0a", "1.0.post", "1.0.dev",
              "1.0.rc1", "1.0post1", "1.0.a1", "1.0.b1", "1.0a1.post1", "1.0rc1.dev0", "1.0.post1.dev1",
              "1.0-1", "v1.0", "1!", "!1.0", "1!!0", "01.0", "1.00", "1.0a01", "1.0.post01", "a1",
              "1.0A1", "1.0RC1", "1.0 ", "1_0", "1.0+local", "00!1.0", "1234567890.0", "1.0.0.0.0a1x",
              "1.0.1.2.3.4a1", "1.0\n", "1.0.POST1", "1.0.dev-1"],
    "crane": ["", "a1", "-1", "1.0-", ":1.0", "1:", "1:a", "01:1.0", "1.0_1", "1.0 ", "1.0é",
              "1.0:1", "1:2:3", "1234567890", "1.0-1234567890", "1.0-a1234567890", "1234567890:1.0",
              "1.0-1-2", "~1.0", ".1", "+1", "1.0\n", "1:~", "1 0", "1.0,1", "1.0/1", "1" + "a" * 64],
}
