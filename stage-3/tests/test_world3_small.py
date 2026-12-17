"""Stage 3 ledger PL1-PL4, A2-A5, T2, T3, X6 against the organisers' own world_3 simulator, small quarters.

world_3 plays a seeded quarter with four ecosystems, respelled versions, yanks and freezes,
holds every plan to rules 3 and 4 (slots counted as groups), compares the service's exposures
every day and audits records at the end.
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
        if c and (pathlib.Path(c) / "world_3.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_3
            return world_3
    pytest.skip("world_3.py not found (set EXPOSURE_WORLD_DIR)")


@pytest.mark.parametrize("profile", ["standard", "shared", "staggered"])
@pytest.mark.parametrize("seed,kw", [
    (1, dict(deployments=25, teams=4, packages=15, advisories=50, days=40)),
    (2, dict(deployments=30, teams=5, packages=18, advisories=70, days=60)),
    (3, dict(deployments=40, teams=6, packages=24, advisories=100, days=70)),
])
def test_PL1_PL2_PL4_A2_T2_small_world3_quarter(seed, kw, profile):
    w = _load()
    http = w.Http(BASE)
    try:
        world = w.World(w.make_quarter(seed, profile=profile, **kw), http, 3)
        world.play()
        w.audit(world, days="all")
        assert world.result.days == kw["days"]
        assert http.slowest < 1.0
    finally:
        http.close()
