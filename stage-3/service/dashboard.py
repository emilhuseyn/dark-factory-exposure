"""The operations dashboard (stage 2): one self-contained page, `static/dashboard.html`.

It loads nothing from any other host; its script reads `GET /summary` and `GET /exposures`
with the token typed into it.
"""
from __future__ import annotations

import pathlib

PAGE = (pathlib.Path(__file__).parent / "static" / "dashboard.html").read_text(encoding="utf-8")
