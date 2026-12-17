"""Stage 4 ledger M2-M5, O1-O6, LS1-LS3, K2, AC1-AC3, F1, PL7-PL8 against the organisers' world_4 simulator, small
quarters of all four profiles: amendments, withdrawals, late flags and scans, acceptances and failed upgrades.

world_4 plays a seeded quarter, holds every plan to rules 3 and 4, compares the service's exposures every day and
audits records, reads of the past on every day, and the days it kept as known.
"""
from __future__ import annotations

import os
import pathlib
import sys

import pytest

from helpers import BASE

CANDIDATES = [os.environ.get("EXPOSURE_WORLD_DIR", ""),
              "/mnt/c/df-run/starfield-buildathon-2026/challenges/exposure/test",
              "C:/df-run/starfield-buildathon-2026/challenges/exposure/test"]


def _load():
    for c in CANDIDATES:
        if c and (pathlib.Path(c) / "world_4.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_4
            return world_4
    pytest.skip("world_4.py not found (set EXPOSURE_WORLD_DIR)")


@pytest.mark.parametrize("profile", ["standard", "shared", "staggered", "interrupted"])
@pytest.mark.parametrize("seed,kw", [
    (1, dict(deployments=25, teams=4, packages=15, advisories=50, days=40)),
    (2, dict(deployments=30, teams=5, packages=18, advisories=70, days=60)),
    (3, dict(deployments=40, teams=6, packages=24, advisories=100, days=70)),
])
def test_world4_small_quarter(seed, kw, profile):
    w = _load()
    http = w.Http(BASE)
    try:
        world = w.World(w.make_quarter(seed, profile=profile, **kw), http, 4)
        world.play()
        w.audit(world, days="all")
        assert world.result.days == kw["days"]
        assert http.slowest < 1.0
    finally:
        http.close()
