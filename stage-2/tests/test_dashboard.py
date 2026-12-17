"""Stage 2 ledger D1-D10: the operations dashboard, driven in a real browser (playwright, chromium).

Every data-testid of the spec, the states the spec names, narrow (375 px) and wide (1280 px)
viewports. Screenshots go to EXPOSURE_SHOTS (default: <tests>/shots) for a visual review.
"""
from __future__ import annotations

import os
import pathlib
import re
from urllib.parse import urlparse

import httpx
import pytest

from helpers import BASE, FEED, OPS, SCAN, T1, T2, Svc, fleet, rng

playwright = pytest.importorskip("playwright.sync_api")
sync_playwright = playwright.sync_playwright

SHOTS = pathlib.Path(os.environ.get("EXPOSURE_SHOTS", pathlib.Path(__file__).resolve().parent / "shots"))
ECOS = ["plain", "wren", "heron", "crane"]


@pytest.fixture(scope="module")
def fleet_state():
    """Exposures in three ecosystems: >50 in heron, exploited / overdue / open rows, crane empty."""
    s = Svc(BASE, timeout=30)
    s.reset().expect(204)
    for eco, v1, v2 in (("heron", "1.0", "2.0"), ("wren", "1.0.0", "2.0.0"), ("plain", "1.0.0", "2.0.0"),
                        ("crane", "1.0", "2.0")):
        pkg = {"heron": "bulk", "wren": "wlib", "plain": "plib", "crane": "clib"}[eco]
        s.rel(eco, pkg, v1).expect(201)
        s.rel(eco, pkg, v2).expect(201)
    for i in range(60):
        s.adv(f"B{i:03}", "heron", "bulk", [rng("1.0", "2.0")], 50).expect(201)
    s.adv("P1", "plain", "plib", [rng(None, "2.0.0")], 95).expect(201)       # fix_by 7
    s.adv("P2", "plain", "plib", [rng(None, "2.0.0")], 30).expect(201)       # fix_by 180
    s.adv("P3", "plain", "plib", [rng(None, "2.0.0")], 95).expect(201)       # fix_by 7
    s.adv("W1", "wren", "wlib", [rng(None, "2.0.0")], 80).expect(201)        # fix_by 30
    s.scan_items("d1", [("heron", "bulk", "1.0"), ("plain", "plib", "1.0.0"), ("wren", "wlib", "1.0.0")], 0).expect(200)
    s.scan_items("d2", [("plain", "plib", "1.0.0")], 0).expect(200)
    s.exploit("P1", 1).expect(200)       # overdue and exploited: state "exploited"
    s.exploit("P2", 1).expect(200)       # exploited, not overdue
    s.release("tick", "1.0.0", 10).expect(201)    # highest day 10: P1, P3 (fix_by 7) are overdue
    s.close()
    return True


@pytest.fixture(scope="module")
def browser():
    with sync_playwright() as p:
        b = p.chromium.launch()
        yield b
        b.close()


@pytest.fixture
def page(browser, fleet_state):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    pg = ctx.new_page()
    pg.errors = []
    pg.requests = []
    pg.on("pageerror", lambda e: pg.errors.append(str(e)))
    pg.on("console", lambda m: pg.errors.append(m.text) if m.type == "error" else None)
    pg.on("request", lambda r: pg.requests.append(r.url))
    yield pg
    ctx.close()


def tid(name):
    return f'[data-testid="{name}"]'


def visible(page, name) -> bool:
    loc = page.locator(tid(name))
    return loc.count() > 0 and loc.first.is_visible()


def fleet_elements_visible(page) -> list:
    """Visible elements named summary-* or exposure-* (the spec: none before a successful open)."""
    out = []
    for loc in page.locator('[data-testid^="summary-"], [data-testid^="exposure-"]').all():
        if loc.is_visible():
            out.append(loc.get_attribute("data-testid"))
    return out


def open_dashboard(page, token, wait=True):
    page.goto(BASE + "/dashboard")
    page.fill(tid("dashboard-token"), token)
    page.click(tid("dashboard-open"))
    if wait:
        settle(page)


def settle(page, timeout=8000):
    page.wait_for_function(
        """() => { const ok = document.querySelector('[data-testid="summary-day"]');
                   const er = document.querySelector('[data-testid="dashboard-error"]');
                   const vis = e => e && e.getClientRects().length > 0 && getComputedStyle(e).visibility !== 'hidden';
                   return vis(ok) || vis(er); }""", timeout=timeout)


def row_ids(page) -> list:
    return page.locator(tid("exposures")).locator(":scope > *").evaluate_all(
        "els => els.map(e => e.getAttribute('data-testid'))")


def api_rows(ecosystem="", limit=50):
    s = Svc(BASE)
    q = {"limit": limit}
    if ecosystem:
        q["ecosystem"] = ecosystem
    rows = s.exposures(OPS, **q).expect(200)["exposures"]
    s.close()
    return rows


def choose(page, eco, expected_first_id=None):
    page.select_option(tid("exposures-ecosystem"), value=eco)
    want = [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in api_rows(eco)]
    page.wait_for_function(
        """(want) => { const c = document.querySelector('[data-testid="exposures"]');
                       if (!c) return false;
                       const got = [...c.children].map(e => e.getAttribute('data-testid'));
                       return JSON.stringify(got) === JSON.stringify(want); }""", arg=want, timeout=8000)
    return want


def norm(text: str) -> str:
    return " ".join(text.split())


# ---- D1 -----------------------------------------------------------------------------------------

def test_D1_served_without_a_token_and_loads_nothing_from_another_host(page):
    r = httpx.get(BASE + "/dashboard", timeout=10)
    assert r.status_code == 200 and "text/html" in r.headers["content-type"]
    host = urlparse(BASE).netloc
    for m in re.finditer(r'(?:src|href|action|data|poster)\s*=\s*["\']?\s*((?:https?:)?//[^"\'\s>]+)', r.text, re.I):
        assert urlparse(m.group(1)).netloc in ("", host), f"external reference {m.group(1)}"
    for m in re.finditer(r'url\(\s*["\']?\s*((?:https?:)?//[^"\')\s]+)', r.text, re.I):
        assert urlparse(m.group(1)).netloc in ("", host), f"external css url {m.group(1)}"
    assert not re.search(r'@import\s+(?:url\()?["\']?(?:https?:)?//', r.text, re.I)
    page.goto(BASE + "/dashboard")
    open_dashboard(page, OPS)
    for url in page.requests:
        if url.startswith(("data:", "blob:", "about:")):
            continue
        assert urlparse(url).netloc == host, f"request to another host: {url}"
    assert not page.errors, page.errors


def test_D1_no_token_needed_even_with_a_bad_authorization_header(page):
    r = httpx.get(BASE + "/dashboard", headers={"Authorization": "Bearer nonsense"}, timeout=10)
    assert r.status_code == 200
    assert httpx.get(BASE + "/dashboard", timeout=10).status_code == 200


# ---- D9 / D2 / D5 -------------------------------------------------------------------------------

def test_D2_D9_controls_exist_and_nothing_of_the_fleet_is_visible_before_open(page):
    page.goto(BASE + "/dashboard")
    for name in ("dashboard-token", "dashboard-open"):
        assert visible(page, name), name
    assert fleet_elements_visible(page) == []
    assert not visible(page, "dashboard-error")
    page.wait_for_timeout(300)
    assert fleet_elements_visible(page) == []


def test_D2_D5_open_shows_the_summary_as_plain_integers(page):
    open_dashboard(page, OPS)
    s = Svc(BASE)
    want = s.summary().expect(200)
    s.close()
    ids = {"day": "summary-day", "open_exposures": "summary-open-exposures", "overdue": "summary-overdue",
           "exploited_open": "summary-exploited-open", "risk": "summary-risk"}
    for field, name in ids.items():
        assert visible(page, name), name
        text = page.inner_text(tid(name)).strip()
        assert re.fullmatch(r"[0-9]+", text), f"{name}: {text!r}"
        assert int(text) == want[field], f"{name}: {text} != {want[field]}"
    assert not visible(page, "dashboard-error")
    assert not page.errors, page.errors


# ---- D4 / D9 errors -----------------------------------------------------------------------------

@pytest.mark.parametrize("label,token", [("unknown", "not-a-token"), ("team", T1), ("team2", T2),
                                         ("feed", FEED), ("scanner", SCAN), ("empty", ""),
                                         ("ops-uppercase", OPS.upper()), ("spaces", "   ")])
def test_D4_D9_wrong_token_shows_an_error_and_no_fleet(page, label, token):
    open_dashboard(page, token)
    assert visible(page, "dashboard-error"), label
    assert page.inner_text(tid("dashboard-error")).strip(), "the error has a message"
    assert fleet_elements_visible(page) == [], label


def test_D4_error_clears_on_success_and_fleet_hides_again_on_failure(page):
    open_dashboard(page, "nope")
    assert visible(page, "dashboard-error")
    page.fill(tid("dashboard-token"), OPS)
    page.click(tid("dashboard-open"))
    settle(page)
    assert visible(page, "summary-day") and not visible(page, "dashboard-error")
    page.fill(tid("dashboard-token"), T1)
    page.click(tid("dashboard-open"))
    page.wait_for_function("""() => { const e = document.querySelector('[data-testid="dashboard-error"]');
        return e && e.getClientRects().length > 0; }""", timeout=8000)
    assert fleet_elements_visible(page) == []


def test_D4_E_D6_network_failure_shows_an_error_state(page):
    page.goto(BASE + "/dashboard")
    page.route("**/*", lambda route: route.continue_() if route.request.url.rstrip("/").endswith("/dashboard")
               else route.abort())
    page.fill(tid("dashboard-token"), OPS)
    page.click(tid("dashboard-open"))
    page.wait_for_function("""() => { const e = document.querySelector('[data-testid="dashboard-error"]');
        return e && e.getClientRects().length > 0; }""", timeout=8000)
    assert fleet_elements_visible(page) == []


# ---- D6 / D7 / D8 ----------------------------------------------------------------------------------

def test_D6_select_has_the_five_options(page):
    open_dashboard(page, OPS)
    values = page.locator(tid("exposures-ecosystem") + " option").evaluate_all("els => els.map(e => e.value)")
    assert sorted(values) == sorted(["", *ECOS]) and len(values) == 5, values
    assert page.locator(tid("exposures-ecosystem")).evaluate("e => e.tagName") == "SELECT"


def test_D6_D7_rows_are_the_first_50_of_the_api_in_the_chosen_ecosystem(page):
    open_dashboard(page, OPS)
    for eco in ["", "heron", "plain", "wren", "crane", ""]:
        want = choose(page, eco)
        assert row_ids(page) == want, eco
    # more than 50 exist in heron: only the first 50 are shown
    s = Svc(BASE)
    assert len(s.all_exposures(ecosystem="heron")) == 60
    s.close()
    choose(page, "heron")
    assert len(row_ids(page)) == 50
    # "every ecosystem": the first 50 across all, in the API's order
    choose(page, "")
    assert len(row_ids(page)) == 50


def test_D8_row_fields(page):
    open_dashboard(page, OPS)
    choose(page, "")
    rows = api_rows("", 500)[:50]
    checked_states = set()
    for r in rows[:10] + [x for x in rows if x["advisory_id"] in ("P1", "P2", "P3", "W1")]:
        base = f"exposure-{r['deployment_id']}/{r['advisory_id']}"
        assert page.locator(tid(base)).count() == 1, base
        assert norm(page.inner_text(tid(base + "-package"))) == f"{r['ecosystem']} {r['package']}"
        assert page.inner_text(tid(base + "-version")).strip() == r["version"]
        due = page.inner_text(tid(base + "-due")).strip()
        assert re.fullmatch(r"[0-9]+", due) and int(due) == r["fix_by"], (base, due)
        state = "exploited" if r["exploited"] else "overdue" if r["overdue"] else "open"
        assert page.inner_text(tid(base + "-state")).strip() == state, (base, state)
        checked_states.add(state)
    assert {"exploited", "overdue", "open"} <= checked_states, checked_states


def test_D8_state_priority_exploited_over_overdue(page):
    open_dashboard(page, OPS)
    choose(page, "plain")
    base = "exposure-d1/P1"                      # exploited and overdue
    assert page.inner_text(tid(base + "-state")).strip() == "exploited"
    assert page.inner_text(tid("exposure-d1/P3-state")).strip() == "overdue"
    assert page.inner_text(tid("exposure-d1/P2-state")).strip() == "exploited"
    choose(page, "wren")
    assert page.inner_text(tid("exposure-d1/W1-state")).strip() == "open"


def test_D6_empty_ecosystem_shows_no_rows_and_no_error(page):
    open_dashboard(page, OPS)
    choose(page, "crane")
    assert row_ids(page) == []
    assert not visible(page, "dashboard-error")
    assert visible(page, "summary-day")


# ---- D3 refresh -----------------------------------------------------------------------------------

def test_D3_refresh_reads_again_keeping_token_and_filter(page):
    open_dashboard(page, OPS)
    choose(page, "wren")
    s = Svc(BASE)
    before = int(page.inner_text(tid("summary-exploited-open")).strip())
    s.exploit("W1", 11).expect(200)                       # the advisory behind the wren exposure
    after = s.summary().expect(200)
    s.close()
    page.click(tid("dashboard-refresh"))
    page.wait_for_function(
        """() => document.querySelector('[data-testid="exposure-d1/W1-state"]')?.textContent.trim() === 'exploited'""",
        timeout=8000)
    assert int(page.inner_text(tid("summary-exploited-open")).strip()) == after["exploited_open"] > before
    assert page.input_value(tid("dashboard-token")) == OPS
    assert page.locator(tid("exposures-ecosystem")).input_value() == "wren"
    assert int(page.inner_text(tid("summary-day")).strip()) == after["day"]
    assert not visible(page, "dashboard-error")


# ---- D10 presentation ------------------------------------------------------------------------------

@pytest.mark.parametrize("width,height", [(375, 700), (1280, 800)])
def test_D10_layout_and_screenshots_in_every_state(browser, fleet_state, width, height):
    SHOTS.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={"width": width, "height": height},
                              is_mobile=width < 500, device_scale_factor=2 if width < 500 else 1)
    page = ctx.new_page()
    errors = []
    page.on("pageerror", lambda e: errors.append(str(e)))
    page.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)

    def overflow():
        return page.evaluate("document.documentElement.scrollWidth - window.innerWidth")

    def shot(name):
        page.screenshot(path=str(SHOTS / f"dashboard-{width}-{name}.png"), full_page=True)

    page.goto(BASE + "/dashboard")
    assert page.locator('meta[name="viewport"]').count() == 1, "no viewport meta: not responsive on a phone"
    assert page.title().strip(), "the page has no title"
    shot("1-before-open")
    assert overflow() <= 1, f"horizontal overflow {overflow()} px before open"
    for name in ("dashboard-token", "dashboard-open"):
        box = page.locator(tid(name)).bounding_box()
        assert box and box["x"] >= 0 and box["x"] + box["width"] <= width + 1, (name, box)
    page.fill(tid("dashboard-token"), "wrong")
    page.click(tid("dashboard-open"))
    settle(page)
    shot("2-error")
    assert overflow() <= 1, f"horizontal overflow {overflow()} px in the error state"
    page.fill(tid("dashboard-token"), OPS)
    page.click(tid("dashboard-open"))
    settle(page)
    page.wait_for_function("document.querySelectorAll('[data-testid=\"exposures\"] > *').length > 0")
    shot("3-loaded")
    assert overflow() <= 1, f"horizontal overflow {overflow()} px with the fleet loaded"
    page.select_option(tid("exposures-ecosystem"), value="crane")
    page.wait_for_function("document.querySelectorAll('[data-testid=\"exposures\"] > *').length === 0")
    shot("4-empty-filter")
    assert overflow() <= 1, f"horizontal overflow {overflow()} px with an empty list"
    page.select_option(tid("exposures-ecosystem"), value="heron")
    page.wait_for_function("document.querySelectorAll('[data-testid=\"exposures\"] > *').length === 50")
    shot("5-heron-50-rows")
    assert overflow() <= 1
    for name in ("summary-day", "summary-risk", "dashboard-refresh"):
        box = page.locator(tid(name)).bounding_box()
        assert box and box["x"] >= -1 and box["x"] + box["width"] <= width + 1, (name, box)
    assert not errors, errors
    ctx.close()


def test_D10_slow_api_shows_a_loading_state_or_at_least_no_fleet_yet(browser, fleet_state):
    """While the fleet is being read nothing of it is visible; screenshot for the visual review."""
    SHOTS.mkdir(parents=True, exist_ok=True)
    ctx = browser.new_context(viewport={"width": 375, "height": 700})
    page = ctx.new_page()

    def slow(route):
        import time
        time.sleep(1.2)
        route.continue_()
    page.goto(BASE + "/dashboard")
    page.route("**/summary*", slow)
    page.fill(tid("dashboard-token"), OPS)
    page.click(tid("dashboard-open"))
    page.wait_for_timeout(300)
    page.screenshot(path=str(SHOTS / "dashboard-375-0-loading.png"), full_page=True)
    assert fleet_elements_visible(page) == []
    settle(page, 15000)
    assert visible(page, "summary-day")
    ctx.close()


# ---- R11-R13 sharpenings --------------------------------------------------------------------------

def test_R12_select_and_refresh_are_visible_and_enabled_from_the_start(page):
    page.goto(BASE + "/dashboard")
    for name in ("exposures-ecosystem", "dashboard-refresh", "dashboard-token", "dashboard-open"):
        assert visible(page, name), name
        assert page.locator(tid(name)).first.is_enabled(), name
    values = page.locator(tid("exposures-ecosystem") + " option").evaluate_all("els => els.map(e => e.value)")
    assert values == ["", "plain", "wren", "heron", "crane"] or sorted(values) == sorted(["", *ECOS]), values


def test_R12_empty_choice_sends_no_ecosystem_parameter(page):
    open_dashboard(page, OPS)
    choose(page, "heron")
    page.requests.clear()
    choose(page, "")
    urls = [u for u in page.requests if "/exposures" in u]
    assert urls, "choosing an ecosystem reads the exposures again"
    assert all("ecosystem=" not in u for u in urls), urls


def test_R12_a_slow_earlier_response_never_overwrites_a_later_one(browser, fleet_state):
    ctx = browser.new_context(viewport={"width": 1280, "height": 800})
    page = ctx.new_page()
    page.add_init_script("""
        const realFetch = window.fetch.bind(window);
        window.fetch = (input, init) => {
          const url = typeof input === 'string' ? input : input.url;
          const p = realFetch(input, init);
          if (url.includes('ecosystem=heron')) return p.then(r => new Promise(res => setTimeout(() => res(r), 1500)));
          return p;
        };""")
    open_dashboard(page, OPS)
    page.select_option(tid("exposures-ecosystem"), value="heron")
    page.select_option(tid("exposures-ecosystem"), value="wren")
    want = [f"exposure-{e['deployment_id']}/{e['advisory_id']}" for e in api_rows("wren")]
    page.wait_for_timeout(2600)
    assert page.locator(tid("exposures-ecosystem")).input_value() == "wren"
    assert row_ids(page) == want, "a stale response replaced the chosen ecosystem's rows"
    ctx.close()


def test_R13_token_is_a_text_like_field_and_is_never_stored(page):
    open_dashboard(page, OPS)
    kind = page.locator(tid("dashboard-token")).evaluate("e => e.tagName + ':' + (e.type || '')")
    assert kind.lower() in ("input:text", "input:password", "input:search", "input:"), kind
    stores = page.evaluate("""() => JSON.stringify([
        Object.entries(localStorage), Object.entries(sessionStorage), document.cookie])""")
    assert OPS not in stores
    assert OPS not in page.url


def test_R13_numbers_have_no_locale_formatting(page):
    open_dashboard(page, OPS)
    for name in ("summary-day", "summary-open-exposures", "summary-overdue", "summary-exploited-open",
                 "summary-risk"):
        assert re.fullmatch(r"[0-9]+", page.inner_text(tid(name)).strip()), name


def test_R11_exposures_container_holds_only_rows(page):
    open_dashboard(page, OPS)
    for eco in ("", "plain", "crane"):
        want = choose(page, eco)
        assert row_ids(page) == want
        assert all(i and i.startswith("exposure-") for i in row_ids(page))
