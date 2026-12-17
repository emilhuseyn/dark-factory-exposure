"""The spec's grammar and arithmetic: versions, ranges, names, fix-by days and weights."""
from __future__ import annotations

import re

VERSION_RE = re.compile(r"(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})\.(0|[1-9][0-9]{0,8})")
PACKAGE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

EXPLOITED_FACTOR = 10
OVERDUE_FACTOR = 5
# (lowest severity of the band, days to fix), highest band first (spec §9)
FIX_BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def parse_version(text) -> tuple[int, int, int] | None:
    """A version as a comparable tuple, or None when `text` is not a version (spec §3)."""
    if not isinstance(text, str) or not text.isascii():
        return None
    found = VERSION_RE.fullmatch(text)
    if not found:
        return None
    return int(found.group(1)), int(found.group(2)), int(found.group(3))


def version_text(v: tuple[int, int, int]) -> str:
    """The canonical text of a parsed version (the grammar allows exactly one spelling)."""
    return f"{v[0]}.{v[1]}.{v[2]}"


def is_package(text) -> bool:
    return isinstance(text, str) and text.isascii() and PACKAGE_RE.fullmatch(text) is not None


def is_id(text) -> bool:
    return isinstance(text, str) and text.isascii() and ID_RE.fullmatch(text) is not None


def inside(v: tuple, ranges) -> bool:
    """Whether parsed version `v` lies inside any of the parsed `ranges` [(introduced, fixed)]."""
    for introduced, fixed in ranges:
        if (introduced is None or v >= introduced) and (fixed is None or v < fixed):
            return True
    return False


def fix_by(opened_day: int, severity: int) -> int:
    for floor, days in FIX_BANDS:
        if severity >= floor:
            return opened_day + days
    raise ValueError(severity)


def weight(criticality: int, severity: int, exploited_day, day: int, due: int) -> int:
    """An open exposure's weight on `day` (spec §11)."""
    w = criticality * severity
    if exploited_day is not None and exploited_day <= day:
        w *= EXPLOITED_FACTOR
    if day > due:
        w *= OVERDUE_FACTOR
    return w


def in_windows(day: int, windows) -> bool:
    return day % 7 in windows
