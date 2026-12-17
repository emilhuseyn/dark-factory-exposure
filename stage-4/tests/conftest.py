"""pytest setup for the black-box stage-1 checks.

Run (from this folder, against a running service):
    EXPOSURE_URL=http://127.0.0.1:8080 python -m pytest -x -q
    bash C:/df-run/tools/linux.sh python -m pytest C:/df-run/result/stage-1/tests -q
The docker checks (test_docker.py) build and start their own containers.
Each check is named test_L<ledger line>_..., and the summary lists pass/fail per ledger line.
"""
from __future__ import annotations

import collections
import pathlib
import re
import sys

import pytest

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parent))

from helpers import Svc  # noqa: E402
import helpers4  # noqa: E402,F401  (adds the stage-4 methods to Svc)


@pytest.fixture
def svc():
    s = Svc()
    yield s
    s.close()


@pytest.fixture
def fresh(svc):
    """A service reset to the default fleet."""
    svc.reset().expect(204)
    return svc


@pytest.fixture
def seeded(fresh):
    """libz 1.0.0/1.1.0/1.2.0 released, advisory A1 on libz [1.0.0,1.2.0) severity 75."""
    for v in ("1.0.0", "1.1.0", "1.2.0"):
        fresh.release("libz", v, 0).expect(201)
    fresh.advisory("A1", "libz", [{"introduced": "1.0.0", "fixed": "1.2.0"}], 75, 120, 0).expect(201)
    return fresh


def _lines(name: str) -> list[int]:
    out = []
    for part in re.sub(r"\[.*", "", name).split("::")[-1].split("_")[1:]:
        if re.fullmatch(r"L\d+", part):
            out.append(int(part[1:]))
        else:
            break
    return out


def pytest_terminal_summary(terminalreporter):
    table = collections.defaultdict(lambda: [0, 0, 0])
    for outcome, idx in (("passed", 0), ("failed", 1), ("error", 1), ("skipped", 2)):
        for rep in terminalreporter.stats.get(outcome, []):
            if getattr(rep, "when", "call") != "call" and outcome != "error" \
                    and not (outcome == "skipped"):
                continue
            for line in _lines(rep.nodeid):
                table[line][idx] += 1
    if not table:
        return
    terminalreporter.write_sep("=", "per ledger line (pass / fail / skip)")
    for line in sorted(table):
        p, f, s = table[line]
        terminalreporter.write_line(f"L{line:<3} pass {p:<3} fail {f:<3} skip {s:<3}"
                                    f"{'  <-- FAIL' if f else ''}")
