"""Stage-4 additions to the black-box helpers (imported by conftest so Svc has these methods)."""
from __future__ import annotations

from helpers import AUTO, FEED, OPS, R, Svc


def _amend(self, advisory_id, day, token=FEED, key=AUTO, **fields) -> R:
    return self.call("POST", f"/advisories/{advisory_id}/amendments", token, {"day": day, **fields}, key=key)


def _withdraw(self, advisory_id, day, token=FEED, key=AUTO, **extra) -> R:
    return self.call("POST", f"/advisories/{advisory_id}/withdrawal", token, {"day": day, **extra}, key=key)


def _accept(self, deployment_id, advisory_id, until, day, token=OPS, key=AUTO, **extra) -> R:
    return self.call("POST", "/acceptances", token, {"deployment_id": deployment_id, "advisory_id": advisory_id,
                                                      "until": until, "day": day, **extra}, key=key)


def _summary_at(self, as_of, known=None, token=OPS) -> R:
    params = {"as_of": as_of}
    if known is not None:
        params["known"] = known
    return self.call("GET", "/summary", token, params=params)


def _exposures_at(self, as_of, known=None, token=OPS, **params) -> list:
    q = {"as_of": as_of, **params}
    if known is not None:
        q["known"] = known
    return self.all_exposures(token, **q)


Svc.amend = _amend
Svc.withdraw = _withdraw
Svc.accept = _accept
Svc.summary_at = _summary_at
Svc.exposures_at = _exposures_at
