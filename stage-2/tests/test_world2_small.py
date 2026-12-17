"""Stage 2 ledger P1-P3, Y2, F2, V9, V12 against the organisers' own world_2 simulator, small quarters.

world_2 plays a seeded quarter with four ecosystems, respelled versions, yanks and freezes,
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
        if c and (pathlib.Path(c) / "world_2.py").is_file():
            if c not in sys.path:
                sys.path.insert(0, c)
            import world_2
            return world_2
    pytest.skip("world_2.py not found (set EXPOSURE_WORLD_DIR)")


@pytest.mark.parametrize("seed,kw", [
    (1, dict(deployments=12, teams=3, packages=9, advisories=30, days=21)),
    (2, dict(deployments=25, teams=5, packages=15, advisories=60, days=40)),
    (3, dict(deployments=40, teams=6, packages=21, advisories=100, days=60)),
    (11, dict(deployments=8, teams=2, packages=6, advisories=40, days=30)),
])
def test_P1_P2_P3_Y2_F2_V9_V12_small_world2_quarter(seed, kw):
    w = _load()
    http = w.Http(BASE)
    try:
        world = w.World(w.make_quarter(seed, **kw), http, 2)
        world.play()
        w.audit(world)
        assert world.result.days == kw["days"]
        assert http.slowest < 1.0
    finally:
        http.close()
