"""My own account of stage 3 rules 3 and 4, written from the spec text (brute force, small worlds).

World description (all plain Python, no HTTP):
  releases: {(eco, pkg): [(version_text, [(required_pkg, {"introduced":..,"fixed":..}), ...]), ...]}
  deployments: {dep: {"windows": [...], "running": {(eco, pkg): version_text}}}
  advisories: [(advisory_id, eco, pkg, ranges)]
  yanked: {(eco, pkg, key)}   frozen: {dep: [(from, until)]}
"""
from __future__ import annotations

import itertools

import vers


def requirements(releases, eco, pkg, version):
    """What the release of `pkg` that `version` is the same version as requires."""
    for text, requires in releases.get((eco, pkg), ()):
        if vers.same(eco, text, version):
            return requires
    return []


def holds(eco, running, name, rng_):
    v = running.get((eco, name))
    return v is not None and vers.inside(eco, v, [rng_])


def broken(releases, running_after, moved):
    """First requirement on or of a moved package that does not hold, or None."""
    for (eco, pkg), v in running_after.items():
        for name, rng_ in requirements(releases, eco, pkg, v):
            if ((eco, pkg) in moved or (eco, name) in moved) and not holds(eco, running_after, name, rng_):
                return (eco, pkg), v, name, rng_
    return None


def targets(releases, dep_running, key, yanked):
    """Released, not yanked versions newer than the one running (as released text)."""
    eco, pkg = key
    out = []
    for text, _ in releases.get(key, ()):
        if vers.older(eco, dep_running[key], text) and (eco, pkg, vers.key(eco, text)) not in yanked:
            out.append(text)
    return out


def cost(upgrades):
    """upgrades: [(dep, eco, pkg, version)] -> slots used."""
    plain = sum(1 for _, eco, _, _ in upgrades if eco == "plain")
    groups = {(eco, pkg, vers.key(eco, v)) for _, eco, pkg, v in upgrades if eco != "plain"}
    return plain + len(groups)


def open_exposures(deployments, advisories):
    out = []
    for dep, d in deployments.items():
        for (eco, pkg), v in d["running"].items():
            for aid, aeco, apkg, ranges in advisories:
                if (aeco, apkg) == (eco, pkg) and vers.inside(eco, v, ranges):
                    out.append((dep, aid, (eco, pkg), ranges))
    return out


def frozen_on(frozen, dep, day):
    return any(a <= day <= b for a, b in (frozen or {}).get(dep, ()))


def check_plan3(plan, day, slots, releases, deployments, advisories, yanked=frozenset(), frozen=None):
    """Raise AssertionError when the plan breaks rule 3 (with requirements) or rule 4 (by sets)."""
    assert plan["day"] == day and plan["slots"] == slots
    ups = [(u["deployment_id"], u["ecosystem"], u["package"], u["version"]) for u in plan["upgrades"]]
    by_dep: dict = {}
    for dep, eco, pkg, v in ups:
        d = deployments[dep]
        assert day % 7 in d["windows"], f"{dep} outside its windows on day {day}"
        assert not frozen_on(frozen, dep, day), f"{dep} is frozen on day {day}"
        key = (eco, pkg)
        assert key in d["running"], f"{dep} does not run {eco} {pkg}"
        assert any(vers.same(eco, v, t) for t, _ in releases.get(key, ())), f"{eco} {pkg} {v} is not released"
        assert (eco, pkg, vers.key(eco, v)) not in yanked, f"{eco} {pkg} {v} is yanked"
        assert vers.older(eco, d["running"][key], v), f"{eco} {pkg} {v} is not newer than {d['running'][key]}"
        assert key not in by_dep.setdefault(dep, {}), f"{dep} {eco} {pkg} twice"
        by_dep[dep][key] = v
    for dep, assign in by_dep.items():
        after = {**deployments[dep]["running"], **assign}
        problem = broken(releases, after, set(assign))
        assert problem is None, f"{dep}: requirement broken after the upgrades: {problem}"
    used = cost(ups)
    assert used <= slots, f"{used} slots used of {slots}"
    if used < slots:
        for dep, aid, key, ranges in open_exposures(deployments, advisories):
            d = deployments[dep]
            if day % 7 not in d["windows"] or frozen_on(frozen, dep, day) or key in by_dep.get(dep, {}):
                continue
            found = closing_set(releases, deployments, dep, key, ranges, by_dep, ups, slots, yanked)
            assert found is None, (f"{used} < {slots} slots used yet {dep} could close {aid} ({key}) with "
                                   f"{found}")
    return used


def closing_set(releases, deployments, dep, key, ranges, by_dep, ups, slots, yanked):
    """A set S of further upgrades of `dep` that closes the exposure of `key`, such that the whole set of
    the deployment's upgrades keeps rule 3 and the plan stays within `slots` slots; or None."""
    running = deployments[dep]["running"]
    plan_dep = by_dep.get(dep, {})
    eco, pkg = key
    free = [k for k in running if k not in plan_dep]
    options = []
    for k in free:
        opts = [None]
        for t in targets(releases, running, k, yanked):
            if k == key and vers.inside(eco, t, ranges):
                continue                              # the exposure must be closed: outside the ranges
            opts.append(t)
        if k == key:
            opts = [o for o in opts if o is not None]
        options.append(opts)
    for choice in itertools.product(*options):
        extra = {k: v for k, v in zip(free, choice) if v is not None}
        if key not in extra:
            continue
        assign = {**plan_dep, **extra}
        after = {**running, **assign}
        if broken(releases, after, set(assign)) is not None:
            continue
        more = [(dep, e, p, v) for (e, p), v in extra.items()]
        if cost(ups + more) <= slots:
            return extra
    return None
