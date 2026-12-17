"""Daily patch plans (spec §10, rules 3 and 4 of §1, stage 2 "Plans").

Slots: the upgrades of one `wren`, `heron` or `crane` package to the same version share one
slot, on any number of deployments; each `plain` upgrade takes a slot of its own. A plan may
upgrade only deployments in their windows and not frozen that day, only to released versions
that are not yanked and newer than the running one, one upgrade per deployment and package.

Two policies:

* `start` — the starting policy of stage 2 (spec §14 with slots counted as above).
* `best` — the default. Each (deployment, package, target) is valued by the weight it removes
  over the coming `HORIZON` days, across every advisory of the package (minus what the target
  would open), scaled up for deployments whose next window is far away. Plans are built
  greedily by marginal gain: a slot goes to the plain upgrade or the (package, version) group
  that removes the most weight, a group taking every deployment it improves. Once the slots
  are spent, deployments still join chosen groups for free. Rule 4 holds because the plan
  only stops short of `slots` once no upgrade that closes an open exposure is left out.
"""
from __future__ import annotations

import bisect
import heapq

from . import rules
from .versions import key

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
    return Planner(state, day, slots).plan()


def eligible(state, day: int):
    """The deployments a plan for `day` may upgrade, in id order."""
    for deployment_id in sorted(state.deployments):
        dep = state.deployments[deployment_id]
        if rules.in_windows(day, dep.windows) and not dep.frozen(day):
            yield dep


def shares(package: tuple) -> bool:
    """Whether upgrades of `package` to one version share a slot."""
    return package[0] != "plain"


def upgrade(state, deployment_id: str, package: tuple, target) -> dict:
    return {"deployment_id": deployment_id, "ecosystem": package[0], "package": package[1],
            "version": state.released(package, target)}


def newer(state, package: tuple, running_key) -> list:
    """Released, not yanked versions of `package` newer than `running_key`, oldest first."""
    return [t for t in state.targets(package) if t > running_key]


# ---- the starting policy ----------------------------------------------------------------

def plan_start(state, day: int, slots: int) -> list[dict]:
    items = []
    for dep in eligible(state, day):
        for advisory_id, e in dep.open.items():
            adv = state.advisories[advisory_id]
            closers = [t for t in newer(state, e.package, key(e.package[0], e.version))
                       if not rules.inside(t, adv.ranges)]
            if closers:
                w = rules.weight(dep.criticality, adv.severity, adv.exploited_day, day, e.fix_by)
                items.append((-w, dep.deployment_id, advisory_id, e.package, closers))
    items.sort(key=lambda item: item[:3])
    chosen, done, groups, used = [], set(), set(), 0
    for _, deployment_id, _, package, closers in items:
        if (deployment_id, package) in done:
            continue
        for target in closers:                      # the oldest that fits in the slots
            cost = 0 if shares(package) and (package, target) in groups else 1
            if used + cost <= slots:
                used += cost
                if shares(package):
                    groups.add((package, target))
                done.add((deployment_id, package))
                chosen.append(upgrade(state, deployment_id, package, target))
                break
    return chosen


# ---- the default planner ----------------------------------------------------------------

def next_window(day: int, windows) -> int:
    """Days from `day` to the deployment's next window after it (1 to 7)."""
    for gap in range(1, 8):
        if (day + gap) % 7 in windows:
            return gap
    return 7


def exposure_cost(criticality: int, adv, day: int, due: int | None) -> int:
    """The weight an exposure carries over `HORIZON` days from `day` on; `due` None for an
    exposure that would open on `day` (its fix-by day would be set then)."""
    if due is None:
        due = rules.fix_by(day, adv.severity)
    return sum(rules.weight(criticality, adv.severity, adv.exploited_day, t, due)
               for t in range(day, day + HORIZON))


class Pair:
    """One (deployment, package) a plan may upgrade."""
    __slots__ = ("deployment_id", "package", "values", "closing", "target", "value")

    def __init__(self, deployment_id, package, values, closing):
        self.deployment_id, self.package = deployment_id, package
        self.values = values            # target key -> value of upgrading to it
        self.closing = closing          # target keys that close an open exposure
        self.target, self.value = None, 0       # the plan's upgrade so far, and its value


class Planner:  # pylint: disable=too-many-instance-attributes
    def __init__(self, state, day: int, slots: int):
        self.state, self.day, self.slots = state, day, slots
        self.pairs: list[Pair] = []
        self.groups: dict[tuple, list[Pair]] = {}       # (package, target) -> pairs it may take
        self.members: dict[tuple, int] = {}             # chosen group -> pairs it holds
        self.rank: dict[tuple, int] = {}                # group -> its version's place, oldest first
        self.plain_used = 0
        self._effects: dict = {}
        self._new_cost: dict = {}
        for dep in eligible(state, day):
            self._add_deployment(dep)

    # ---- candidates ----

    def _effects_of(self, package: tuple, running) -> list:
        """[(target, closed advisory ids, opened advisory ids)] for every target."""
        found = self._effects.get((package, running))
        if found is None:
            advisories = [self.state.advisories[a] for a in self.state.by_package.get(package, ())]
            holding = [a for a in advisories if rules.inside(running, a.ranges)]
            others = [a for a in advisories if not rules.inside(running, a.ranges)]
            found = [(t, [a.advisory_id for a in holding if not rules.inside(t, a.ranges)],
                      [a.advisory_id for a in others if rules.inside(t, a.ranges)])
                     for t in newer(self.state, package, running)]
            self._effects[(package, running)] = found
        return found

    def _opened_cost(self, criticality: int, advisory_id: str) -> int:
        found = self._new_cost.get((criticality, advisory_id))
        if found is None:
            found = exposure_cost(criticality, self.state.advisories[advisory_id], self.day, None)
            self._new_cost[(criticality, advisory_id)] = found
        return found

    def _add_deployment(self, dep) -> None:
        state = self.state
        wait = WAIT_FACTOR[next_window(self.day, dep.windows) - 1]
        cost = {a: exposure_cost(dep.criticality, self.state.advisories[a], self.day, e.fix_by)
                for a, e in dep.open.items()}
        for package, text in dep.packages.items():
            effects = self._effects_of(package, key(package[0], text))
            if not effects:
                continue
            values, closing = {}, set()
            for target, closed, opened in effects:
                values[target] = wait * (sum(cost[a] for a in closed) - sum(
                    self._opened_cost(dep.criticality, a) for a in opened))
                if closed:
                    closing.add(target)
            pair = Pair(dep.deployment_id, package, values, closing)
            self.pairs.append(pair)
            if shares(package):
                for target in values:
                    group = (package, target)
                    if group not in self.groups:
                        self.groups[group] = []
                        self.rank[group] = bisect.bisect_left(state.targets(package), target)
                    self.groups[group].append(pair)

    # ---- slots ----

    @property
    def used(self) -> int:
        return self.plain_used + len(self.members)

    def gain(self, group: tuple) -> int:
        target = group[1]
        return sum(max(0, p.values[target] - p.value) for p in self.groups[group])

    def assign(self, pair: Pair, target) -> None:
        """Make `pair`'s upgrade go to `target`, keeping the slot count right."""
        if shares(pair.package):
            if pair.target is not None:
                old = (pair.package, pair.target)
                self.members[old] -= 1
                if not self.members[old]:
                    del self.members[old]
            group = (pair.package, target)
            self.members[group] = self.members.get(group, 0) + 1
        elif pair.target is None:
            self.plain_used += 1
        pair.target, pair.value = target, pair.values[target]

    def take(self, group: tuple) -> None:
        """Choose a group: every pair it improves joins it."""
        for pair in self.groups[group]:
            if pair.values[group[1]] > pair.value:
                self.assign(pair, group[1])

    def _entry(self, gain: int, group: tuple) -> tuple:
        """A heap entry for a group: the largest gain first, then the newest version."""
        return (-gain, 1, group[0], -self.rank[group], group)

    def greedy(self) -> None:
        """Spend free slots on the largest marginal gains."""
        heap = []
        for group in self.groups:
            if group not in self.members:
                gain = self.gain(group)
                if gain > 0:
                    heap.append(self._entry(gain, group))
        for i, pair in enumerate(self.pairs):
            if not shares(pair.package) and pair.target is None:
                target = max(pair.values, key=lambda t: (pair.values[t], t))
                if pair.values[target] > 0:
                    heap.append((-pair.values[target], 0, pair.deployment_id, i, target))
        heapq.heapify(heap)
        while heap and self.used < self.slots:
            item = heapq.heappop(heap)
            if item[1] == 0:                        # a plain upgrade
                pair = self.pairs[item[3]]
                if pair.target is None:
                    self.assign(pair, item[4])
                continue
            group = item[4]
            if group in self.members:
                continue
            gain = self.gain(group)
            if gain != -item[0]:                    # stale: gains only fall
                if gain > 0:
                    heapq.heappush(heap, self._entry(gain, group))
                continue
            self.take(group)

    def ride(self, switch: bool) -> bool:
        """Let pairs join chosen groups for free when that removes more weight. With `switch`,
        pairs already upgraded may move to a better chosen group. Returns whether any did."""
        moved = False
        for pair in self.pairs:
            if not shares(pair.package) or (pair.target is not None and not switch):
                continue
            best = max(((pair.values[t], t) for t in pair.values
                        if (pair.package, t) in self.members), default=None)
            if best is not None and best[0] > pair.value and best[0] > 0:
                self.assign(pair, best[1])
                moved = True
        return moved

    def join(self, group: tuple) -> None:
        """Every pair still without an upgrade that `group`'s version closes joins it."""
        for pair in self.groups.get(group, ()):
            if pair.target is None and group[1] in pair.closing:
                self.assign(pair, group[1])

    def fill(self) -> None:
        """Rule 4: while slots are free, no upgrade that closes an exposure is left out.
        Pairs that can join a chosen group (no slot) come first, then the rest by value."""
        if self.used >= self.slots:
            return
        for group in list(self.members):
            self.join(group)
        waiting = [(max((p.values[t], t) for t in p.closing), p)
                   for p in self.pairs if p.target is None and p.closing]
        waiting.sort(key=lambda w: (-w[0][0], w[1].deployment_id, w[1].package))
        for (_, target), pair in waiting:
            if self.used >= self.slots:
                return
            if pair.target is None:
                self.assign(pair, target)
                if shares(pair.package):
                    self.join((pair.package, target))

    def plan(self) -> list[dict]:
        for _ in range(5):
            self.greedy()
            if not self.ride(switch=True):
                break
        self.fill()
        self.ride(switch=False)
        chosen = [upgrade(self.state, p.deployment_id, p.package, p.target)
                  for p in self.pairs if p.target is not None]
        chosen.sort(key=lambda u: (u["deployment_id"], u["ecosystem"], u["package"]))
        return chosen
