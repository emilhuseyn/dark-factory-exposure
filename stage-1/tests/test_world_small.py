"""Ledger 2, 3, 4, 5, 33, 39, 40, 31, 29 against the organisers' own simulator, small quarters.

world_1 plays a seeded quarter (feed, scanner, ops, teams carrying out plans), holds every plan
to rules 3 and 4, compares the service's exposures every day and audits records at the end.
EXPOSURE_WORLD_DIR points at challenges/exposure/test of the kickoff checkout.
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
        if c and (pathlib.Path(c) / "world_1.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_1
            return world_1
    pytest.skip("world_1.py not found (set EXPOSURE_WORLD_DIR)")


@pytest.mark.parametrize("seed,kw", [
    (1, dict(deployments=12, teams=3, packages=8, advisories=30, days=21)),
    (2, dict(deployments=25, teams=5, packages=15, advisories=60, days=40)),
    (3, dict(deployments=40, teams=6, packages=20, advisories=100, days=60)),
    (11, dict(deployments=8, teams=2, packages=5, advisories=40, days=30)),
])
def test_L2_L3_L4_L5_L33_L40_small_quarter_obeys_the_world(seed, kw):
    """The simulator plays a whole quarter: no rule broken, exposures equal to what the service
    was told every day, records/summary/advisories audited."""
    w = _load()
    http = w.Http(BASE)
    try:
        world = w.World(w.make_quarter(seed, **kw), http, 1)
        world.play()
        w.audit(world)
        assert world.result.days == kw["days"]
        assert http.slowest < 1.0
    finally:
        http.close()
