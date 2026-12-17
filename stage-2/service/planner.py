"""Daily patch plans (spec §10, rules 3 and 4 of §1).

Two policies:

* `start` — the starting policy of spec §14, exactly.
* `best` — the default. It plans per (deployment, package) rather than per exposure: each
  candidate upgrade is valued by the weight it removes over the days the deployment would
  otherwise wait for its next window, across every advisory of the package (an upgrade can
  close several exposures, and can open new ones when the target lies in another advisory's
  ranges). Slots go to the most valuable upgrades first. Rule 4 holds because every
  (deployment, package) that has an upgrade closing an open exposure is a candidate, so the
  plan only stops short of `slots` once every candidate is in it. Slots still free after that
  move deployments off old versions that no advisory names yet, newest safe version first.
"""
from __future__ import annotations

import bisect

from . import rules

# How far ahead the default planner weighs an exposure, in days. Plans are usually short of
# slots, so an exposure left today mostly waits longer than one window: a week of its weight
# (including a fix-by day passing in that week) ranks better than today's weight alone or the
# wait until the deployment's next window (measured on sample quarters).
HORIZON = 7
# A deployment that is rarely in its windows waits longer when it is passed over: its value
# is scaled by (days to its next window) ** 0.25, in thousandths, for 1 to 7 days.
WAIT_FACTOR = (1000, 1189, 1316, 1414, 1495, 1565, 1627)


def plan(state, day: int, slots: int, mode: str) -> list[dict]:
    if mode == "start":
        return plan_start(state, day, slots)
    return plan_best(state, day, slots)


def windowed(state, day: int):
    for deployment_id in sorted(state.deployments):
        dep = state.deployments[deployment_id]
        if rules.in_windows(day, dep.windows):
            yield dep


def upgrade(deployment_id: str, package: str, target: tuple) -> dict:
    return {"deployment_id": deployment_id, "package": package,
            "version": rules.version_text(target)}


# ---- spec §14 ---------------------------------------------------------------------------

def plan_start(state, day: int, slots: int) -> list[dict]:
    items = []
    for dep in windowed(state, day):
        for advisory_id, e in dep.open.items():
            adv = state.advisories[advisory_id]
            released = state.releases.get(e.package, [])
            running = rules.parse_version(e.version)
            closer = next((t for t in released[bisect.bisect_right(released, running):]
                           if not rules.inside(t, adv.ranges)), None)
            if closer is not None:
                w = rules.weight(dep.criticality, adv.severity, adv.exploited_day, day, e.fix_by)
                items.append((-w, dep.deployment_id, advisory_id, e.package, closer))
    items.sort(key=lambda item: item[:3])
    chosen, done = [], set()
    for _, deployment_id, _, package, closer in items:
        if len(chosen) >= slots:
            break
        if (deployment_id, package) not in done:
            done.add((deployment_id, package))
            chosen.append(upgrade(deployment_id, package, closer))
    return chosen


# ---- the default planner ----------------------------------------------------------------

def next_window(day: int, windows) -> int:
    """Days from `day` to the deployment's next window after it (1 to 7)."""
    for gap in range(1, 8):
        if (day + gap) % 7 in windows:
            return gap
    return 7


def exposure_cost(dep, adv, day: int, due: int | None) -> int:
    """The weight an exposure carries over `HORIZON` days from `day` on; `due` None for an
    exposure that would open on `day` (its fix-by day would be set then)."""
    if due is None:
        due = rules.fix_by(day, adv.severity)
    return sum(rules.weight(dep.criticality, adv.severity, adv.exploited_day, t, due)
               for t in range(day, day + HORIZON))


def targets(state, package: str, running: tuple, cache: dict):
    """For a deployment running `running` of `package`: [(target, closed, opened)] for every
    released newer version, where `closed` are the advisory ids whose open exposure the target
    ends and `opened` those it would start. Versions with the same effect are kept once (the
    newest)."""
    key = (package, running)
    found = cache.get(key)
    if found is not None:
        return found
    released = state.releases.get(package, [])
    advisories = [state.advisories[a] for a in state.by_package.get(package, ())]
    holding = [a for a in advisories if rules.inside(running, a.ranges)]
    others = [a for a in advisories if not rules.inside(running, a.ranges)]
    by_effect = {}
    for target in released[bisect.bisect_right(released, running):]:
        closed = tuple(a.advisory_id for a in holding if not rules.inside(target, a.ranges))
        opened = tuple(a.advisory_id for a in others if rules.inside(target, a.ranges))
        by_effect[(closed, opened)] = target            # ascending: the newest one stays
    found = [(t, c, o) for (c, o), t in by_effect.items()]
    cache[key] = found
    return found


def plan_best(state, day: int, slots: int) -> list[dict]:
    cache: dict = {}
    candidates = []         # (value, deployment_id, package, target)
    proactive = []          # (deployment, package, running, options) with nothing to close
    for dep in windowed(state, day):
        wait = WAIT_FACTOR[next_window(day, dep.windows) - 1]
        open_by_package: dict[str, list] = {}
        for e in dep.open.values():
            open_by_package.setdefault(e.package, []).append(e)
        for package, text in dep.packages.items():
            running = rules.parse_version(text)
            options = targets(state, package, running, cache)
            if not options:
                continue
            exposures = open_by_package.get(package)
            if not exposures:
                proactive.append((dep, package, running, options))
                continue
            cost = {e.advisory_id: exposure_cost(dep, state.advisories[e.advisory_id], day,
                                                 e.fix_by) for e in exposures}
            best = None
            for target, closed, opened in options:
                if not closed:
                    continue
                value = sum(cost[a] for a in closed) - sum(
                    exposure_cost(dep, state.advisories[a], day, None) for a in opened)
                if best is None or (value, target) > best:
                    best = (value, target)
            if best is not None:
                candidates.append((best[0] * wait, dep.deployment_id, package, best[1]))
    candidates.sort(key=lambda c: (-c[0], c[1], c[2]))
    chosen = [upgrade(d, p, t) for _, d, p, t in candidates[:slots]]
    if len(chosen) < slots and proactive:
        chosen += fill(state, proactive, slots - len(chosen))
    return chosen


def fill(state, proactive, free: int) -> list[dict]:
    """Upgrades for slots no exposure needs: move deployments that run an old version of a
    package with a history of advisories to the newest version that opens nothing."""
    ranked = []
    for dep, package, running, options in proactive:
        safe = [t for t, closed, opened in options if not opened]
        if not safe:
            continue
        released = state.releases[package]
        behind = len(released) - bisect.bisect_right(released, running)
        score = dep.criticality * len(state.by_package.get(package, ())) * behind
        if score > 0:
            ranked.append((-score, dep.deployment_id, package, max(safe)))
    ranked.sort(key=lambda r: r[:3])
    return [upgrade(d, p, t) for _, d, p, t in ranked[:free]]
