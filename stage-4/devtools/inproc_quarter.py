"""Measure the planner without Docker or HTTP: play world_4 quarters against the service
in-process, once with the starting policy (PLANNER=start) and once with the default planner.

    python devtools/inproc_quarter.py --sim <kickoff>/challenges/exposure/test --seeds 1 2 3
    python devtools/inproc_quarter.py --sim ... --largest --seeds 7

Prints per seed: start_loss, loss, quarter score (held.quarter_score) and the slowest call.
"""
from __future__ import annotations

import argparse
import json
import pathlib
import sys
import tempfile
import time

sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[1]))

from service.api import RawJson, Service, settle_memory  # noqa: E402


class Local:
    """world_4.Http's interface over an in-process Service."""

    def __init__(self, mode: str, folder: str, error):
        self.service = Service(folder, mode)
        self.error = error
        self.calls, self.slowest = 0, 0.0

    def _call(self, method, path, token=None, body=None, key=None, params=None):
        headers = {}
        if token:
            headers["Authorization"] = f"Bearer {token}"
        if key:
            headers["Idempotency-Key"] = key
        if params:
            path += "?" + "&".join(f"{k}={v}" for k, v in params.items())
        raw = b"" if body is None else json.dumps(body).encode()
        started = time.monotonic()
        status, answer = self.service.handle(method, path, headers, raw)
        self.calls += 1
        took = time.monotonic() - started
        if took > self.slowest:
            self.slowest, self.slowest_call = took, f"{method} {path.split('?')[0]}"
        settle_memory()                 # as the server does after sending a response
        if isinstance(answer, RawJson):
            answer = json.loads(answer)
        return status, json.loads(json.dumps(answer))

    def reset(self, body):
        status, answer = self._call("POST", "/_test/reset", body=body)
        if status != 204:
            raise self.error(f"reset {status} {answer}")

    def get(self, path, token, **params):
        status, answer = self._call("GET", path, token, params=params)
        if status != 200:
            raise self.error(f"GET {path} {status} {answer}")
        return answer

    def post(self, path, token, body, key):
        return self._call("POST", path, token, body, key)

    def close(self):
        pass


def play(sim, quarter, mode):
    with tempfile.TemporaryDirectory() as folder:
        service = Local(mode, folder, sim.WorldError)
        world = sim.World(quarter, service, 4)
        world.play()
        sim.audit(world)
        print(mode, "slowest", round(service.slowest * 1000), "ms", service.slowest_call, flush=True)
        return world.result.loss, service.slowest


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--sim", required=True, help="folder holding world_4.py and held.py")
    parser.add_argument("--seeds", type=int, nargs="+", default=[1, 2, 3])
    parser.add_argument("--largest", action="store_true")
    parser.add_argument("--start-cache", help="JSON file remembering start_loss per quarter")
    parser.add_argument("--profile", default="standard", help="world_4 profile")
    args = parser.parse_args()
    sys.path.insert(0, args.sim)
    import held  # pylint: disable=import-outside-toplevel
    import world_4 as sim  # pylint: disable=import-outside-toplevel
    sizes = sim.largest(args.profile) if args.largest else {}
    scores = []
    for seed in args.seeds:
        quarter = sim.make_quarter(seed, profile=args.profile, **sizes)
        name = f"{args.profile}-{seed}{'L' if args.largest else ''}"
        cache = {}
        if args.start_cache and pathlib.Path(args.start_cache).exists():
            cache = json.loads(pathlib.Path(args.start_cache).read_text())
        if name in cache:
            start, slow_a = cache[name], 0.0
        else:
            start, slow_a = play(sim, json.loads(json.dumps(quarter)), "start")
            if args.start_cache:
                cache[name] = start
                pathlib.Path(args.start_cache).write_text(json.dumps(cache))
        loss, slow_b = play(sim, json.loads(json.dumps(quarter)), "best")
        score = held.quarter_score(loss, start)
        scores.append(score)
        print(f"seed {seed}: start_loss {start} loss {loss} score {score} "
              f"slowest {max(slow_a, slow_b) * 1000:.0f} ms", flush=True)
    print(f"mean score {sum(scores) / len(scores):.1f}")


if __name__ == "__main__":
    main()
