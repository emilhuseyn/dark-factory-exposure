"""The spec's rules: names, ranges, fix-by days, weights and windows (versions: versions.py)."""
from __future__ import annotations

import re

PACKAGE_RE = re.compile(r"[a-z0-9][a-z0-9-]{0,63}")
ID_RE = re.compile(r"[A-Za-z0-9_.:-]{1,64}")

EXPLOITED_FACTOR = 10
OVERDUE_FACTOR = 5
# (lowest severity of the band, days to fix), highest band first (spec §9)
FIX_BANDS = ((90, 7), (70, 30), (40, 90), (0, 180))


def is_package(text) -> bool:
    return isinstance(text, str) and text.isascii() and PACKAGE_RE.fullmatch(text) is not None


def is_id(text) -> bool:
    return isinstance(text, str) and text.isascii() and ID_RE.fullmatch(text) is not None


def inside(v: tuple, ranges) -> bool:
    """Whether version key `v` lies inside any of `ranges`, [(introduced key, fixed key)]."""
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
