#!/usr/bin/env python3
"""
London basketball court watcher.

Searches London basketball courts for the requests you give it (day, hours,
times, area, minimum Court Score - see planner.py). When it finds a block it:
  1. sends a push notification to your phone (ntfy app) with one-tap links, and
  2. for Better venues: logs in and adds both hours to your Better basket.
     (Battersea uses a different system, Places Leisure, so for that one you
     get the alert + link and book it yourself.)

Runs on your Mac or in the cloud (GitHub Actions, see README.md).

Usage:
  python3 court_watcher.py --check         # just print matching blocks
  python3 court_watcher.py --once          # check once; on a match: alert + basket
  python3 court_watcher.py --loop          # keep watching (Mac must stay awake)
  python3 court_watcher.py --cloud         # one GitHub Actions run (see README)
  python3 court_watcher.py --test-alert    # send a test notification to your phone
  python3 court_watcher.py --login         # Mac only: log in to Better once in a browser window
  python3 court_watcher.py --add "2 hours on Fridays 6-10pm near Stratford"   # new request
  python3 court_watcher.py --list          # your requests
  python3 court_watcher.py --plan r1       # ranked venues for a request
  python3 court_watcher.py --calendar      # refresh suggestions + calendar now

Environment variables (set as GitHub secrets in the cloud):
  NTFY_TOPIC       your private ntfy topic name (phone alerts)
  BETTER_EMAIL     Better email or customer ID   } only needed for auto-basket
  BETTER_PASSWORD  Better password               } in the cloud
  GIST_ID          secret gist holding your requests + calendar (private)
  GIST_TOKEN       GitHub token allowed to edit gists
  HEADLESS=1       run the browser invisibly (set automatically by --cloud)
"""

import argparse
import datetime as dt
import json
import os
import subprocess
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from zoneinfo import ZoneInfo

import planner

LONDON = ZoneInfo("Europe/London")

# ----------------------------- settings ------------------------------------
# What to look for (days, times, hours, area, Court Score, favourite venue,
# weekly limit) is set by your requests - see planner.py and README.md.
# Venues come from venues.json (all London Better venues with court hire,
# plus Battersea).
SAME_COURT_ONLY = True      # False = accept two different courts if needed
AUTO_BASKET = True          # False = phone alerts only, never add to basket
POLL_MINUTES = 10           # normal polling interval in --loop
# ---------------------------------------------------------------------------

BETTER_DAYS_AHEAD = 7       # Better shows 6 days ahead; one extra is harmless
BETTER_RELEASE = "22:00"    # Better releases a new day at 10pm
PLACES_DAYS_AHEAD = 9       # Places releases each slot 8 days ahead, at that slot's time

HERE = Path(__file__).resolve().parent
PROFILE_DIR = HERE / "better-profile"
STATE_FILE = HERE / "watcher_state.json"
BETTER_API = "https://better-admin.org.uk/api/activities"
BETTER_SITE = "https://bookings.better.org.uk"
BETTER_BASKET = BETTER_SITE + "/basket"
PLACES_SITE = "https://placesleisure.gladstonego.cloud"
HEADERS = {
    "Accept": "application/json",
    "Origin": BETTER_SITE,
    "Referer": BETTER_SITE + "/",
    "User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
                  "(KHTML, like Gecko) Chrome/130.0 Safari/537.36",
}


def now_london():
    return dt.datetime.now(LONDON)


def log(msg):
    print(f"[{now_london():%Y-%m-%d %H:%M:%S}] {msg}", flush=True)


def hm_to_min(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


# ----------------------------- alerts --------------------------------------
def mac_notify(title, message):
    if sys.platform != "darwin":
        return
    script = f'display notification {json.dumps(message)} with title {json.dumps(title)} sound name "Glass"'
    try:
        subprocess.run(["osascript", "-e", script], check=False, timeout=10)
    except Exception:
        pass


def phone_alert(title, message, click_url=None, actions=None, priority="high"):
    """Push notification via ntfy.sh to the topic in NTFY_TOPIC."""
    topic = os.environ.get("NTFY_TOPIC", "").strip()
    if not topic:
        return False
    headers = {"Title": title.encode("ascii", "ignore").decode(),
               "Priority": priority, "Tags": "basketball"}
    if click_url:
        headers["Click"] = click_url
    if actions:   # [(label, url), ...]  -> buttons on the notification
        headers["Actions"] = "; ".join(f"view, {label}, {url}" for label, url in actions)
    req = urllib.request.Request(f"https://ntfy.sh/{topic}", data=message.encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        urllib.request.urlopen(req, timeout=15).read()
        return True
    except Exception as e:
        log(f"  phone alert failed: {e}")
        return False


def alert(title, message, click_url=None, actions=None):
    log(f"ALERT: {title} - {message}")
    mac_notify(title, message)
    phone_alert(title, message, click_url, actions)


# ----------------------------- state ---------------------------------------
def load_state():
    try:
        state = json.loads(STATE_FILE.read_text())
    except Exception:
        state = {}
    state.setdefault("basketed", [])
    state.setdefault("venues", {})   # date -> venue handled for that date
    return state


def save_state(state):
    STATE_FILE.write_text(json.dumps(state, indent=2) + "\n")


# ----------------------------- Better venues -------------------------------
_SLOT_CACHE = {}


def better_slots(venue_slug, activity, date, max_age=10):
    key = (venue_slug, activity, date)
    hit = _SLOT_CACHE.get(key)
    if hit and time.time() - hit[0] < max_age:
        return hit[1]
    data = _better_slots(venue_slug, activity, date)
    _SLOT_CACHE[key] = (time.time(), data)
    return data


def _better_slots(venue_slug, activity, date):
    url = f"{BETTER_API}/venue/{venue_slug}/activity/{activity}/v2/slots?date={date}"
    req = urllib.request.Request(url, headers=HEADERS)
    try:
        with urllib.request.urlopen(req, timeout=20) as r:
            data = json.load(r).get("data")
    except urllib.error.HTTPError as e:
        if e.code == 422:   # date outside the bookable window
            return []
        raise
    return data if isinstance(data, list) else []


def bhm(s):
    return s["starts_at"]["format_24_hour"], s["ends_at"]["format_24_hour"]


def chain_blocks(by_start, end_of, loc_of, hours=None):
    """Given {start: [slots]} find `hours`-long chains, preferring one court.
    Returns a list of lists of slots."""
    hours = hours or 2
    blocks = []
    for start in sorted(by_start):
        chain = [start]
        # Keep adding back-to-back slots until they cover `hours`
        # (two 60-min slots, or three 40-min slots, etc.)
        total = 0
        while True:
            end = end_of(by_start[chain[-1]][0])
            total += hm_to_min(end) - hm_to_min(chain[-1])
            if total >= hours * 60 or end not in by_start:
                break
            chain.append(end)
        if total < hours * 60:
            continue
        loc_sets = [{loc_of(s): s for s in by_start[t]} for t in chain]
        common = set(loc_sets[0]).intersection(*loc_sets[1:])
        if common:
            loc = sorted(common)[0]
            blocks.append([ls[loc] for ls in loc_sets])
        elif not SAME_COURT_ONLY:
            blocks.append([by_start[t][0] for t in chain])
    return blocks


def better_slot_url(venue_slug, slot):
    start, end = bhm(slot)
    return (f"{BETTER_SITE}/location/{venue_slug}/{slot['category_slug']}/{slot['date']['raw']}"
            f"/by-time/slot/{start}-{end}/{slot['composite_key']}")


# ----------------------------- your requests -------------------------------
class Ctx:
    """Requests, venue catalogue and private calendar for this run."""
    _ctx = None

    def __init__(self):
        self.store = planner.Store()
        self.settings = {**planner.DEFAULT_SETTINGS, **self.store.get_json("settings.json", {})}
        self.reqs = planner.load_requests(self.store)
        self.cat = planner.load_catalogue()
        self.cal = self.store.get_json("calendar-state.json", {})
        for k in ("confirmed", "provisional", "free", "projected"):
            self.cal.setdefault(k, [])

    @classmethod
    def get(cls):
        if cls._ctx is None:
            cls._ctx = cls()
        return cls._ctx

    def cands(self, req):
        return planner.candidates(req, self.cat, self.settings)


def describe_requests():
    return "; ".join(planner.describe_request(r).split(": ", 1)[-1] for r in Ctx.get().reqs) or "no requests"


def scan_better(venue, dates, rules, any_status=False):
    """Yield normalised blocks for one Better venue.
    rules: {date: ((start, end), hours)}. any_status=True ignores whether
    slots are free (used to project the weekly timetable into the future)."""
    # Fetch every (date, activity) in parallel - matters during the 10pm race
    jobs = [(d, a) for d in dates for a in venue["activities"]]
    with ThreadPoolExecutor(max_workers=8) as ex:
        futures = {job: ex.submit(better_slots, venue["slug"], job[1], job[0]) for job in jobs}
    for date in dates:
        for act in venue["activities"]:
            try:
                slots = futures[(date, act)].result()
            except Exception as e:
                log(f"  error reading {venue['name']} {act} {date}: {e}")
                continue
            (w_start, w_end), hours = rules[date]
            ok = [s for s in slots
                  if (any_status or ((s.get("action_to_show") or {}).get("status") == "BOOK"
                                     and (s.get("spaces") or 0) > 0))
                  and bhm(s)[0] >= w_start and bhm(s)[1] <= w_end]
            by_start = {}
            for s in ok:
                by_start.setdefault(bhm(s)[0], []).append(s)
            blocks = chain_blocks(by_start, lambda s: bhm(s)[1], lambda s: s["location"]["id"],
                                  hours=hours)
            if blocks:
                b = blocks[0]
                yield {
                    "venue": venue["name"], "system": "better", "slug": venue["slug"],
                    "date": date, "start": bhm(b[0])[0], "end": bhm(b[-1])[1],
                    "kind": ("Full court" if "full" in act else
                             "Single court" if "single" in act else "Half court"),
                    "court": b[0]["location"]["name"].split(",")[0],
                    "price": sum((s.get("price") or {}).get("raw") or 0 for s in b) / 100,
                    "book_url": better_slot_url(venue["slug"], b[0]),
                    "slots": b, "note": "",
                }
                break   # first activity type (e.g. full court) wins for this date


# ----------------------------- Places venues (Battersea) -------------------
def places_sessions(activity_id, _cache={}):
    """Load Places' public booking calendar like a visitor and read the
    availability data the page receives. Needs Playwright."""
    if activity_id in _cache and time.time() - _cache[activity_id][0] < 15:
        return _cache[activity_id][1]
    from playwright.sync_api import sync_playwright
    got = []
    with sync_playwright() as p:
        browser = p.chromium.launch(headless=True)
        page = browser.new_page()

        def on_response(r):
            if "/api/availability/V2/sessions" in r.url and r.status == 200:
                try:
                    got.append(r.json())
                except Exception:
                    pass
        page.on("response", on_response)
        page.goto(f"{PLACES_SITE}/book/calendar/{activity_id}", wait_until="networkidle", timeout=60000)
        for _ in range(20):
            if got:
                break
            page.wait_for_timeout(500)
        browser.close()
    data = got[0] if got else []
    _cache[activity_id] = (time.time(), data)
    return data


def parse_utc(s):
    return dt.datetime.fromisoformat(s.replace("Z", "+00:00"))


def scan_places(venue, dates, rules):
    now = now_london()
    wanted = set(dates)
    for act_id, kind in venue["activities"].items():
        try:
            days = places_sessions(act_id)
        except Exception as e:
            log(f"  error reading {venue['name']} {kind}: {e}")
            continue
        for day in days:
            if day.get("date") not in wanted:
                continue
            (w_start, w_end), hours = rules[day["date"]]
            for loc in day.get("locations", []):
                by_start = {}
                for s in loc.get("slots", []):
                    st = parse_utc(s["startTime"]).astimezone(LONDON)
                    # slots are 55 min; treat as ending on the hour
                    en = (parse_utc(s["endTime"]) + dt.timedelta(seconds=1)).astimezone(LONDON)
                    en = en + dt.timedelta(minutes=(-en.minute) % 60)
                    s["_start"], s["_end"] = f"{st:%H:%M}", f"{en:%H:%M}"
                    if s.get("status") == "Available" and s["_start"] >= w_start and s["_end"] <= w_end:
                        by_start.setdefault(s["_start"], []).append(s)
                blocks = chain_blocks(by_start, lambda s: s["_end"], lambda s: loc["locationNameToDisplay"],
                                      hours=hours)
                for b in blocks:
                    # Only report once the first hour can actually be booked
                    if parse_utc(b[0]["bookableFrom"]) > now:
                        continue
                    later = [s for s in b[1:] if parse_utc(s["bookableFrom"]) > now]
                    note = ""
                    if later:
                        opens = parse_utc(later[0]["bookableFrom"]).astimezone(LONDON)
                        note = f"The {later[0]['_start']} hour opens at {opens:%H:%M} today - book it then."
                    yield {
                        "venue": venue["name"], "system": "places",
                        "date": day["date"], "start": b[0]["_start"], "end": b[-1]["_end"],
                        "kind": kind, "court": loc["locationNameToDisplay"], "price": None,
                        "book_url": f"{PLACES_SITE}/book/calendar/{act_id}",
                        "slots": b, "note": note,
                    }
                    break


# ----------------------------- scanning ------------------------------------
def scan(systems=None, only_dates=None, max_venues=None):
    """Best block per date across all your requests: each request's venues
    are searched and blocks ranked (favourite venue, Court Score, distance,
    price). systems: e.g. {"better"}; only_dates: limit to these dates."""
    ctx = Ctx.get()
    today = now_london().date()
    best = {}     # date -> (rank, block)
    for req in ctx.reqs:
        cands = ctx.cands(req)[:max_venues] if max_venues else ctx.cands(req)
        jobs = []
        for v in cands:
            if systems and v["system"] not in systems:
                continue
            n = BETTER_DAYS_AHEAD if v["system"] == "better" else PLACES_DAYS_AHEAD
            ds = [d for d in planner.req_dates(req, today, today + dt.timedelta(days=n))
                  if not only_dates or d in only_dates]
            if ds:
                jobs.append((v, ds))
        rules_for = lambda ds: {d: (planner.req_window(req, d), req.get("hours", 2)) for d in ds}

        def run(job):
            v, ds = job
            scanner = scan_better if v["system"] == "better" else scan_places
            try:
                return v, list(scanner(v, ds, rules_for(ds)))
            except Exception as e:
                log(f"  error scanning {v['name']}: {e}")
                return v, []
        better_jobs = [j for j in jobs if j[0]["system"] == "better"]
        other_jobs = [j for j in jobs if j[0]["system"] != "better"]
        with ThreadPoolExecutor(max_workers=4) as ex:
            results = list(ex.map(run, better_jobs))
        results += [run(j) for j in other_jobs]
        for v, blocks in results:
            for blk in blocks:
                blk.update(score=v["score"], km=v["km"], req=req,
                           address=f"{v['name']}, {v.get('postcode', '')}".strip(", "))
                rk = planner.block_rank(blk, req)
                if blk["date"] not in best or rk > best[blk["date"]][0]:
                    best[blk["date"]] = (rk, blk)
    return [best[d][1] for d in sorted(best)]


def describe(b, km=False):
    """One-line summary. km=True adds the distance from your area - only for
    phone alerts, never for the (public) GitHub log."""
    day = dt.date.fromisoformat(b["date"]).strftime("%a %d %b")
    price = f", £{b['price']:.2f}" if b.get("price") else ""
    extra = f", Court Score {b['score']}" if b.get("score") else ""
    extra += f", {b['km']}km" if km and b.get("km") is not None else ""
    return f"{day} {b['start']}-{b['end']}, {b['venue']}, {b['kind']} ({b['court']}){price}{extra}"


# ----------------------------- browser (Better basket) ---------------------
def headless():
    return os.environ.get("HEADLESS", "") not in ("", "0", "false")


def open_browser(p):
    return p.chromium.launch_persistent_context(
        str(PROFILE_DIR), headless=headless(), viewport={"width": 1200, "height": 900})


def dismiss_cookies(page):
    btn = page.get_by_role("button", name="Reject All")
    if btn.count():
        try:
            btn.first.click(timeout=2000)
        except Exception:
            pass


def logged_out(page):
    return page.get_by_role("button", name="Log in", exact=True).count() > 0


def ensure_logged_in(page, venue_slug):
    page.goto(f"{BETTER_SITE}/location/{venue_slug}", wait_until="networkidle")
    dismiss_cookies(page)
    if not logged_out(page):
        return True
    email, pw = os.environ.get("BETTER_EMAIL"), os.environ.get("BETTER_PASSWORD")
    if not (email and pw):
        return False
    log("  logging in to Better")
    page.get_by_role("button", name="Log in", exact=True).first.click()
    page.locator("#username").fill(email)
    page.locator("#password").fill(pw)
    page.locator("#password").press("Enter")
    try:
        page.wait_for_function(
            "() => ![...document.querySelectorAll('button')].some(b => b.textContent.trim() === 'Log in')",
            timeout=20000)
    except Exception:
        pass
    page.wait_for_timeout(1500)
    return not logged_out(page)


def add_slot_to_basket(page, venue_slug, slot):
    start, end = bhm(slot)
    page.goto(better_slot_url(venue_slug, slot), wait_until="networkidle")
    dismiss_cookies(page)
    add_btn = page.get_by_role("button", name="Add to basket")
    add_btn.wait_for(timeout=15000)

    # Pick the specific court in the react-select "Select location" dropdown
    court_name = slot["location"]["name"]
    combo = page.get_by_role("combobox", name="Select location")
    if combo.count():
        combo.first.focus()
        page.keyboard.press("ArrowDown")      # opens the react-select menu
        option = page.get_by_role("option", name=court_name)
        if option.count() == 0:
            option = page.get_by_text(court_name, exact=False)
        option.first.click(timeout=5000)

    add_btn.click()
    page.wait_for_timeout(3000)
    log(f"  added {start}-{end} on {court_name.split(',')[0]}")


def basket_better_block(blk):
    """Log in and add every slot in the block to the Better basket."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError:
        return False, "Playwright isn't installed"
    with sync_playwright() as p:
        ctx = open_browser(p)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        try:
            if not ensure_logged_in(page, blk["slug"]):
                return False, "couldn't log in to Better"
            for slot in blk["slots"]:
                add_slot_to_basket(page, blk["slug"], slot)
            page.goto(BETTER_BASKET, wait_until="networkidle")
            page.screenshot(path=str(HERE / "basket.png"), full_page=True)
            if not headless():
                log("Both slots are in your basket. Pay in the browser window, then close it.")
                try:
                    page.wait_for_event("close", timeout=0)
                except Exception:
                    pass
            return True, ""
        except Exception as e:
            try:
                page.screenshot(path=str(HERE / "error.png"), full_page=True)
            except Exception:
                pass
            return False, f"basket step failed: {e}"
        finally:
            ctx.close()


def prelogin(venue_slug):
    """Log in ahead of a race so the saved session is ready at 10pm."""
    try:
        from playwright.sync_api import sync_playwright
        with sync_playwright() as p:
            ctx = open_browser(p)
            page = ctx.pages[0] if ctx.pages else ctx.new_page()
            ok = ensure_logged_in(page, venue_slug)
            ctx.close()
        log(f"Pre-login to Better: {'ok' if ok else 'failed'}")
    except Exception as e:
        log(f"Pre-login error: {e}")


def do_login():
    from playwright.sync_api import sync_playwright
    with sync_playwright() as p:
        ctx = p.chromium.launch_persistent_context(str(PROFILE_DIR), headless=False)
        page = ctx.pages[0] if ctx.pages else ctx.new_page()
        page.goto(BETTER_SITE)
        print("Log in to Better in the browser window, then close the window.")
        try:
            page.wait_for_event("close", timeout=0)
        except Exception:
            pass
        ctx.close()
    print("Session saved in", PROFILE_DIR)


# ----------------------------- main ----------------------------------------
def handle_match(blk, replaces=None):
    req = blk.get("req") or {}
    log("MATCH: " + describe(blk) + (f" (preferred over {replaces})" if replaces else ""))
    desc = describe(blk, km=True)
    extra = f"\n{blk['note']}" if blk["note"] else ""
    if replaces:
        swap = (f"\n{blk['venue']} is your first choice. You already have {replaces} "
                f"that day, so remove or cancel that one.")
        desc += swap

    if blk["system"] != "better" or not AUTO_BASKET or not req.get("auto_basket", True):
        alert("Basketball court free - book now!", f"{desc}{extra}\nTap to book.",
              blk["book_url"], [("Book", blk["book_url"])])
        return "alerted"

    links = [("Open basket", BETTER_BASKET), ("Book slot", blk["book_url"])]
    alert("Basketball court found", desc + "\nAdding to your basket...", blk["book_url"], links)
    ok, reason = basket_better_block(blk)
    if ok:
        alert("Court in your basket - pay now!",
              desc + "\nOpen your Better basket and pay before it expires.", BETTER_BASKET, links)
        return "basketed"
    alert("Book it yourself - auto-basket failed",
          f"{desc}\n({reason}) Tap to book.", blk["book_url"], links)
    return "basket_failed"


def week_count(state, date):
    """How many handled dates fall in the same Mon-Sun week as `date`."""
    wk = dt.date.fromisoformat(date).isocalendar()[:2]
    return sum(1 for d in state["basketed"] if dt.date.fromisoformat(d).isocalendar()[:2] == wk)


def run_once(dry_run=False, systems=None, only_dates=None, max_venues=None):
    """One scan. Returns a report: {"found": [blocks], "outcomes": [(block, outcome)]}
    where outcome is basketed / basket_failed / alerted / already_handled / weekly_limit."""
    report = {"found": [], "outcomes": []}
    state = load_state()
    found = scan(systems, only_dates, max_venues)
    report["found"] = found
    if not dry_run:
        note_free(found)
    if not found:
        log(f"No block for your requests ({len(Ctx.get().reqs)} request(s)).")
        return report
    for blk in found:
        if dry_run:
            log("MATCH: " + describe(blk) + (f"  [{blk['note']}]" if blk["note"] else ""))
            continue
        req = blk["req"]
        pref = (req.get("prefer") or "").lower()
        had = state["venues"].get(blk["date"], "another venue")
        upgrade = (blk["date"] in state["basketed"] and pref and pref in blk["venue"].lower()
                   and pref not in had.lower())
        if upgrade:
            # Favourite venue came free on a day already booked elsewhere: take it
            # (it replaces that booking, so the weekly limit doesn't apply).
            outcome = handle_match(blk, replaces=had)
            note_outcome(blk, outcome)
            report["outcomes"].append((blk, outcome))
            state["venues"][blk["date"]] = blk["venue"]
            save_state(state)
            continue
        if blk["date"] in state["basketed"]:
            log(f"Already handled {blk['date']}; skipping ({describe(blk)})")
            report["outcomes"].append((blk, "already_handled"))
            continue
        limit = req.get("max_per_week")
        if limit is not None and week_count(state, blk["date"]) >= limit:
            log(f"Already have {limit} this week; skipping ({describe(blk)})")
            report["outcomes"].append((blk, "weekly_limit"))
            continue
        outcome = handle_match(blk)
        note_outcome(blk, outcome)
        report["outcomes"].append((blk, outcome))
        state["basketed"].append(blk["date"])
        state["venues"][blk["date"]] = blk["venue"]
        save_state(state)
    return report


# ----------------------------- timing --------------------------------------
def release_times():
    """Times of day (London) when new slots appear."""
    ctx = Ctx.get()
    times = {BETTER_RELEASE}
    for req in ctx.reqs:
        if not any(v["system"] == "places" for v in ctx.cands(req)):
            continue
        # Places opens each slot at its own start time, 8 days ahead
        t = req.get("times") or "16:00-22:00"
        for w in (t.values() if isinstance(t, dict) else [t]):
            a, b = w.split("-")
            s, e = hm_to_min(a), hm_to_min(b) - int(60 * req.get("hours", 2))
            times |= {f"{m // 60:02d}:00" for m in range(s - s % 60, e + 1, 60)}
    return sorted(times)


def current_burst(t, before=1, after=8):
    """If t is inside a release burst, return that release datetime."""
    for hm in release_times():
        h, m = map(int, hm.split(":"))
        rel = t.replace(hour=h, minute=m, second=0, microsecond=0)
        if rel - dt.timedelta(minutes=before) <= t <= rel + dt.timedelta(minutes=after):
            return rel
    return None


def seconds_until_next_poll():
    t = now_london()
    if current_burst(t):
        return 20
    nxt = t + dt.timedelta(minutes=POLL_MINUTES)
    for hm in release_times():
        h, m = map(int, hm.split(":"))
        pre = t.replace(hour=h, minute=m, second=0, microsecond=0) - dt.timedelta(minutes=1)
        if t < pre < nxt:
            nxt = pre
    return max(1, (nxt - t).total_seconds())


def burst_systems(release):
    """Which booking systems to poll during a release burst. At Better's 10pm
    release only Better is checked: Battersea releases nothing then, and its
    pages are slow to load, which would slow down the race for Better slots."""
    if release is not None and f"{release:%H:%M}" == BETTER_RELEASE:
        return {"better"}
    return None


NIGHTLY_START_ALERT = 5     # minutes before 10pm: "scan starting" alert (9:55pm)
NIGHTLY_SUMMARY_AFTER = 4.5 # minutes after 10pm: stop and send the summary (by 10:05pm)


def nightly_flag(name, tonight, set_it=False):
    """Remember (in watcher_state.json) which nightly alerts were sent, so a
    second, overlapping GitHub run doesn't send them again."""
    state = load_state()
    flags = state.setdefault("nightly", {})
    if set_it:
        flags[name] = tonight
        save_state(state)
    return flags.get(name) == tonight


def sleep_until(t):
    while (left := (t - now_london()).total_seconds()) > 0:
        time.sleep(min(left, 30))


def summary_message(found, outcomes):
    """Title, body and tap-link for the nightly summary."""
    added = [b for b, o in outcomes if o == "basketed"]
    failed = [b for b, o in outcomes if o == "basket_failed"]
    alerted = [b for b, o in outcomes if o == "alerted"]
    held = [(b, o) for b, o in outcomes if o in ("already_handled", "weekly_limit")]
    n = len(found)
    if added:
        title = f"Court scan done: {len(added)} added to basket"
    elif n:
        title = f"Court scan done: {n} found, none added"
    else:
        title = "Court scan done: no courts found"
    lines = [f"{n} free block{'s' if n != 1 else ''} for your requests."]
    for b in added:
        lines.append(f"Added to basket: {describe(b, km=True)}")
    for b in failed:
        lines.append(f"Couldn't add (book it yourself): {describe(b, km=True)}")
    for b in alerted:
        lines.append(f"Book yourself: {describe(b, km=True)}")
    for b, o in held:
        why = "already have that day" if o == "already_handled" else "weekly limit reached"
        lines.append(f"Skipped ({why}): {describe(b, km=True)}")
    if added:
        lines.append("Pay in your Better basket before it expires.")
    elif not failed and not alerted:
        lines.append("Nothing added to your basket.")
    link = BETTER_BASKET if added else (failed or alerted or [{}])[0].get("book_url", BETTER_SITE)
    return title, "\n".join(lines), link


def run_nightly(release):
    """Better's 10pm release: alert at 9:55pm, poll 9:59-10:04pm, then send a
    summary of what was found and added to the basket."""
    ctx = Ctx.get()
    tonight = f"{release:%Y-%m-%d}"
    opening = (release.date() + dt.timedelta(days=planner.BETTER_OPEN_DAYS)).isoformat()
    opening_txt = dt.date.fromisoformat(opening).strftime("%a %d %b")
    start_alert_at = release - dt.timedelta(minutes=NIGHTLY_START_ALERT)
    end = release + dt.timedelta(minutes=NIGHTLY_SUMMARY_AFTER)
    systems = burst_systems(release)
    wanting = [r for r in ctx.reqs if planner.req_window(r, opening)]
    venues = {v["name"] for r in wanting for v in ctx.cands(r) if v["system"] == "better"}
    log(f"Nightly scan for the {release:%H:%M} release ({opening} opens): summary at {end:%H:%M:%S}")

    sleep_until(start_alert_at)
    if not nightly_flag("start", tonight) and now_london() < end:
        what = (f"Checking {len(venues)} venues for {opening_txt}, which goes on sale at 10pm."
                if wanting else f"None of your requests want {opening_txt}; checking for cancellations only.")
        phone_alert("Court scan starts at 10pm" if now_london() < release else "Court scan running now",
                    f"{what} Results by 10:05pm.", priority="default")
        nightly_flag("start", tonight, set_it=True)

    found, outcomes = {}, []

    def record(report):
        for b in report["found"]:
            found[(b["date"], b["venue"], b["start"])] = b
        for b, o in report["outcomes"]:
            # keep only the latest outcome per block, and every real action
            outcomes[:] = [(x, y) for x, y in outcomes
                           if not ((x["date"], x["venue"]) == (b["date"], b["venue"])
                                   and y in ("already_handled", "weekly_limit"))]
            if not any((x["date"], x["venue"], x["start"]) == (b["date"], b["venue"], b["start"])
                       for x, _ in outcomes):
                outcomes.append((b, o))

    try:
        record(run_once(systems=systems))           # full check first (cancellations too)
    except Exception as e:
        log(f"error: {e}")
    race = any(r.get("auto_basket", True) for r in wanting) and AUTO_BASKET
    if race and BETTER_EMAIL_SET():
        first = ctx.cands(wanting[0])
        slug = next((v["slug"] for v in first if v["system"] == "better"), None)
        if slug:
            prelogin(slug)
    while now_london() < end:
        t = now_london()
        fast = race and release - dt.timedelta(seconds=20) <= t <= release + dt.timedelta(minutes=2)
        time.sleep(4 if fast else 20 if current_burst(t) else 30)
        try:
            # around the release only the new date matters; top 10 venues keeps each poll quick
            record(run_once(systems=systems, only_dates=[opening], max_venues=10 if fast else None))
        except Exception as e:
            log(f"error: {e}")

    if not nightly_flag("summary", tonight):
        title, body, link = summary_message(list(found.values()), outcomes)
        log(f"SUMMARY: {title}")
        phone_alert(title, body, link, [("Open basket", BETTER_BASKET)], priority="default")
        nightly_flag("summary", tonight, set_it=True)


def BETTER_EMAIL_SET():
    return bool(os.environ.get("BETTER_EMAIL") and os.environ.get("BETTER_PASSWORD"))


# ----------------------------- calendar ------------------------------------
def note_free(found):
    """Free blocks seen in this scan (for 'Free now' suggestions)."""
    cal = Ctx.get().cal
    today = now_london().date().isoformat()
    cal["free"] = [cal_entry(b) for b in found if b["date"] >= today]


def note_outcome(blk, outcome):
    if outcome == "basketed":
        cal = Ctx.get().cal
        e = cal_entry(blk)
        e["added"] = f"{now_london():%a %d %b %H:%M}"
        cal["provisional"] = [x for x in cal["provisional"] if x["date"] != blk["date"]] + [e]


def cal_entry(b):
    return {k: b.get(k) for k in ("date", "start", "end", "venue", "court", "kind", "price",
                                   "score", "km", "address", "book_url")}


def day_url(b, date):
    """Better's booking page for this venue's activity on `date` (it lists the
    slots once that day goes on sale)."""
    slot = (b.get("slots") or [{}])[0]
    if b.get("system") != "better" or not slot.get("category_slug"):
        return None
    return f"{BETTER_SITE}/location/{b['slug']}/{slot['category_slug']}/{date}/by-time"


def project_options(req, today, cands=None):
    """{future date: [(rank, block), ...] best first} for dates of `req` that
    aren't on sale yet, from this week's timetable for the same weekday."""
    ctx = Ctx.get()
    visible = [today + dt.timedelta(days=i) for i in range(planner.BETTER_OPEN_DAYS + 1)]
    start = today + dt.timedelta(days=planner.BETTER_OPEN_DAYS + 1)
    future = planner.req_dates(req, start, planner.req_end(req, today))
    cands = [v for v in (cands or ctx.cands(req)) if v["system"] == "better"][:12]
    out = {}
    for wd in sorted({dt.date.fromisoformat(d).weekday() for d in future}):
        ref = next(d.isoformat() for d in visible if d.weekday() == wd)
        dates_wd = [d for d in future if dt.date.fromisoformat(d).weekday() == wd]
        rule = {ref: (planner.req_window(req, dates_wd[0]), req.get("hours", 2))}

        def project(v):
            try:
                return v, list(scan_better(v, [ref], rule, any_status=True))
            except Exception as e:
                log(f"  projection error {v['name']}: {e}")
                return v, []
        with ThreadPoolExecutor(max_workers=4) as ex:
            res = list(ex.map(project, cands))
        options = []
        for v, blocks in res:
            for b in blocks:
                b.update(score=v["score"], km=v["km"],
                         address=f"{v['name']}, {v.get('postcode', '')}".strip(", "))
                options.append((planner.block_rank(b, req), b))
        options.sort(key=lambda x: -x[0])
        for d in dates_wd:
            if options:
                out[d] = [(rk, dict(b, date=d, book_url=day_url(b, d))) for rk, b in options]
    return out


def refresh_projections(force=False):
    """Suggestions for dates not on sale yet (e.g. February): Better's
    timetable repeats weekly, so take this week's sessions for the same
    weekday and rank them. Runs about once a day."""
    ctx = Ctx.get()
    cal = ctx.cal
    last = cal.get("projected_at")
    if not force and last and dt.datetime.fromisoformat(last) > now_london() - dt.timedelta(hours=20):
        return
    today = now_london().date()
    by_date = {}
    for req in ctx.reqs:
        for d, options in project_options(req, today).items():
            top = cal_entry(options[0][1])
            top["alternatives"] = [f"{b['venue']} {b['start']}-{b['end']} (Court Score {b['score']}, "
                                   f"{b['km']}km)" for _, b in options[1:3]]
            top["rank"] = options[0][0]
            top["label"] = req.get("label") or req.get("id", "")
            # one suggestion per date per request (a tournament request doesn't hide the weekly runs)
            k = (d, req.get("id"))
            if k not in by_date or top["rank"] > by_date[k]["rank"]:
                by_date[k] = top
    seen, out = set(), []
    for k in sorted(by_date):
        e = by_date[k]
        same = (e["date"], e["start"], e["venue"])
        if same not in seen:
            seen.add(same)
            out.append(e)
    cal["projected"] = out
    cal["projected_at"] = now_london().isoformat()
    log(f"Suggestions refreshed: {len(cal['projected'])} future dates")


def sync_bookings(probe=False):
    """Read your upcoming Better bookings (confirmed = paid) from your account
    page, the same way the page itself loads them."""
    from playwright.sync_api import sync_playwright
    if not BETTER_EMAIL_SET() and headless():
        log("  booking sync skipped: no Better login")
        return False
    payloads = []
    with sync_playwright() as p:
        ctx_b = open_browser(p)
        page = ctx_b.pages[0] if ctx_b.pages else ctx_b.new_page()

        def on_response(r):
            if "better-admin.org.uk" in r.url and r.status == 200 and "json" in (r.headers.get("content-type") or ""):
                try:
                    payloads.append((r.url, r.json()))
                except Exception:
                    pass
        page.on("response", on_response)
        try:
            if not ensure_logged_in(page, "score-leisure-centre"):
                log("  booking sync: couldn't log in")
                return False
            payloads.clear()
            page.goto("https://myaccount.better.org.uk/bookings/upcoming", wait_until="networkidle", timeout=60000)
            page.wait_for_timeout(4000)
        finally:
            ctx_b.close()
    if probe:   # structure only - no values, safe for public logs
        import re as _re
        for url, data in payloads:
            path = _re.sub(r"\d+", "N", url.split("?")[0].replace("https://better-admin.org.uk", ""))
            print("PROBE", path, json.dumps(planner.key_shape(data))[:1500])
    rel = [d for u, d in payloads if "booking" in u.lower()]
    bookings = planner.parse_bookings(rel or [d for _, d in payloads])
    log(f"  booking sync: {len(bookings)} upcoming booking(s) from {len(payloads)} responses")
    cal = Ctx.get().cal
    if rel:
        for b in bookings:
            v = next((x for x in Ctx.get().cat if x["name"].split(" (")[0].lower() in b["venue"].lower()
                      or b["venue"].lower() in x["name"].lower()), None)
            if v:
                b["address"] = f"{v['name']}, {v.get('postcode', '')}"
        cal["confirmed"] = bookings
        cal["synced_at"] = now_london().isoformat()
    return bool(rel)


def publish_calendar():
    ctx = Ctx.get()
    ics = planner.build_ics(planner.calendar_events(ctx.cal, now_london().date()))
    ctx.store.put_json("calendar-state.json", ctx.cal)
    ctx.store.put("court-calendar.ics", ics)
    if ctx.store.save():
        log("Calendar updated")


def court_types(v):
    """['full', 'half', ...] for a catalogue venue (Better lists slugs, Battersea a dict of names)."""
    acts = v.get("activities") or []
    names = acts.values() if isinstance(acts, dict) else acts
    return sorted({t for n in names for t in ("full", "half", "single") if t in n.lower()})


def push_site():
    """Send courts, venue ranking and requests to the FULLCOURT website's
    organiser dashboard (Organiser -> Courts). Needs SITE_URL and SITE_SYNC_KEY
    (GitHub secrets in the cloud). Nothing here is printed to the log."""
    import urllib.request
    base, key = os.environ.get("SITE_URL", "").rstrip("/"), os.environ.get("SITE_SYNC_KEY", "")
    if not base or not key:
        return False
    ctx = Ctx.get()
    today = now_london().date().isoformat()
    on_sale = lambda d: f"{planner.on_sale_at(d):%a %d %b %H:%M}"
    courts = []
    for kind, src in (("booked", "confirmed"), ("provisional", "provisional"), ("free", "free"), ("suggestion", "projected")):
        for e in ctx.cal.get(src, []):
            if e.get("date", "") < today:
                continue
            c = venue_contact(e.get("venue", ""))
            courts.append({"kind": kind, "date": e["date"], "start": e["start"], "end": e["end"], "venue": e.get("venue", ""),
                           "court": e.get("court") or "", "courtType": e.get("kind") or "", "price": e.get("price"),
                           "score": e.get("score"), "km": e.get("km"), "address": c["address"] or e.get("address") or "",
                           "phone": c["phone"], "website": c["website"], "venuePage": c["venue_page"],
                           "url": BETTER_BASKET if kind == "provisional" else (e.get("book_url") or ""),
                           "onSale": on_sale(e["date"]) if kind == "suggestion" else "",
                           "added": e.get("added", ""), "alternatives": e.get("alternatives", []), "label": e.get("label", "")})
    req = ctx.reqs[0] if ctx.reqs else planner.DEFAULT_REQUESTS[0]
    venues = [{"name": v["name"], "score": v["score"], "km": v["km"], "rating": v.get("rating"), "reviews": v.get("reviews") or 0,
               "source": v.get("rating_source") or "", "courts": court_types(v)}
              for v in ctx.cands(dict(req, max_km=40))[:15]]
    run = os.environ.get("GITHUB_RUN_ID")
    payload = {"generatedAt": now_london().isoformat(), "source": "court-watcher", "courts": courts, "venues": venues,
               "requests": [planner.describe_request(r) for r in ctx.reqs],
               "health": {"lastRun": now_london().isoformat(), "bookingsSyncedAt": ctx.cal.get("synced_at") or "",
                          "runUrl": f"{os.environ.get('GITHUB_SERVER_URL', 'https://github.com')}/{os.environ.get('GITHUB_REPOSITORY', '')}/actions/runs/{run}" if run else ""}}
    rq = urllib.request.Request(f"{base}/api/courts-sync", data=json.dumps(payload, default=str).encode(), method="POST",
                                headers={"content-type": "application/json", "x-sync-key": key, "user-agent": "court-watcher"})
    try:
        with urllib.request.urlopen(rq, timeout=30) as r:
            n = json.loads(r.read() or b"{}").get("courts")
        log(f"Website updated ({n} courts)")
        return True
    except Exception as e:
        log(f"website sync failed: {getattr(e, 'code', '') or type(e).__name__}")
        return False


def housekeeping(sync=True):
    """Suggestions, booking sync and calendar publish - outside the 10pm race."""
    try:
        refresh_projections()
    except Exception as e:
        log(f"projection error: {e}")
    cal = Ctx.get().cal
    last = cal.get("synced_at")
    if sync and (not last or dt.datetime.fromisoformat(last) < now_london() - dt.timedelta(hours=3)):
        try:
            sync_bookings()
        except Exception as e:
            log(f"booking sync error: {e}")
    publish_calendar()
    push_site()


def run_cloud():
    """One GitHub Actions run. If a release is coming up within 25 minutes
    (or just happened), stay and poll through it; otherwise check once.
    Around Better's 10pm release it runs the nightly scan with its alerts."""
    os.environ.setdefault("HEADLESS", "1")
    t = now_london()
    h, m = map(int, BETTER_RELEASE.split(":"))
    release = t.replace(hour=h, minute=m, second=0, microsecond=0)
    tonight = f"{release:%Y-%m-%d}"
    if (release - dt.timedelta(minutes=45) <= t <= release + dt.timedelta(minutes=60)
            and not nightly_flag("summary", tonight)):
        run_nightly(release)
        return housekeeping(sync=False)
    if release <= t <= release + dt.timedelta(minutes=60):
        run_once()   # tonight's summary already went out; just a normal check
        return housekeeping()
    upcoming = current_burst(t, before=25, after=8)
    if not upcoming:
        run_once()
        return housekeeping()
    end = upcoming + dt.timedelta(minutes=8)
    systems = burst_systems(upcoming)
    log(f"Release at {upcoming:%H:%M}: polling until {end:%H:%M}"
        + (f" ({', '.join(sorted(systems))} only)" if systems else ""))
    run_once()   # one full check first
    while now_london() < end:
        time.sleep(20 if current_burst(now_london()) else 60)
        try:
            run_once(systems=systems)
        except Exception as e:
            log(f"error: {e}")
    housekeeping()


def cmd_add(text, scan=True):
    ctx = Ctx.get()
    r = planner.add_request(ctx.store, text)
    ctx.reqs = planner.load_requests(ctx.store)
    cands = ctx.cands(r)
    log(f"Added request {r['id']} ({len(cands)} venues match)")
    if not scan:   # save only; the cloud watcher picks it up on its next run
        refresh_projections(force=True)
        publish_calendar()
        print(json.dumps({"added": r, "summary": planner.describe_request(r),
                          "top_venues": [{"name": v["name"], "score": v["score"], "km": v["km"]}
                                         for v in cands[:5]]}, indent=1))
        return
    top = "\n".join(f"{i + 1}. {v['name']} - Court Score {v['score']}, {v['km']}km"
                    for i, v in enumerate(cands[:5])) or "No venues match - try a bigger distance or lower rating."
    report = run_once()
    refresh_projections(force=True)
    publish_calendar()
    mine = [b for b in report["found"] if b["req"]["id"] == r["id"]]
    soon = [p for p in ctx.cal["projected"] if planner.req_window(r, p["date"])][:3]
    body = f"{planner.describe_request(r)}\n\nBest venues:\n{top}"
    if mine:
        body += "\n\nFree now:\n" + "\n".join(describe(b, km=True) for b in mine[:3])
    if soon:
        body += "\n\nLater (suggestions in your calendar):\n" + "\n".join(
            f"{dt.date.fromisoformat(p['date']):%a %d %b} {p['start']}-{p['end']} {p['venue']}" for p in soon)
    phone_alert(f"Request {r['id']} added", body, priority="default")
    if not os.environ.get("GITHUB_ACTIONS"):   # the GitHub log is public
        print(body)


def venue_contact(name):
    """Address, phone, website and booking page for a venue (from venues.json)."""
    v = next((x for x in Ctx.get().cat if x["name"] == name), {})
    return {"address": v.get("address") or v.get("postcode") or "", "phone": v.get("phone") or "",
            "website": v.get("website") or "", "venue_page": v.get("booking_url") or ""}


def cmd_find(text, as_json=False, limit=15):
    """One-off search (nothing saved, nothing booked) for a plain-English
    request or time frame. Results come in priority order:
      1. book_now     - free and on sale right now (pay on Better to confirm)
      2. provisional  - already held in your basket, then dates that aren't on
                        sale yet (the watcher can hold these when they open)
    Every result carries the venue's address, phone, website and booking link."""
    ctx = Ctx.get()
    req = dict(planner.parse_request(text), id="find")
    today = now_london().date()
    last = planner.req_end(req, today)
    wanted = set(planner.req_dates(req, today, last))
    cands = ctx.cands(req)
    free = []

    def run(v):
        n = BETTER_DAYS_AHEAD if v["system"] == "better" else PLACES_DAYS_AHEAD
        ds = planner.req_dates(req, today, min(last, today + dt.timedelta(days=n)))
        if not ds:
            return v, []
        rules = {d: (planner.req_window(req, d), req.get("hours", 2)) for d in ds}
        scanner = scan_better if v["system"] == "better" else scan_places
        try:
            return v, list(scanner(v, ds, rules))
        except Exception as e:
            log(f"  error scanning {v['name']}: {e}")
            return v, []
    with ThreadPoolExecutor(max_workers=4) as ex:
        res = list(ex.map(run, [v for v in cands if v["system"] == "better"]))
    if os.environ.get("FIND_PLACES") == "1":
        res += [run(v) for v in cands if v["system"] != "better"]
    for v, blocks in res:
        for b in blocks:
            b.update(score=v["score"], km=v["km"])
            free.append(dict(cal_entry(b), rank=round(planner.block_rank(b, req), 3),
                             status="Book now", **venue_contact(b["venue"])))
    free.sort(key=lambda b: (-b["rank"], b["date"]))

    held = [dict(e, status="Provisional - in your basket, pay to confirm", **venue_contact(e["venue"]))
            for e in sorted(ctx.cal["provisional"], key=lambda e: (e["date"], e["start"]))
            if e["date"] in wanted]
    booked = [dict(e, status="Booked", **venue_contact(e["venue"]))
              for e in ctx.cal["confirmed"] if e["date"] in wanted]
    taken = {e["date"] for e in held + booked}
    mine = {(e["date"], e["start"], e["venue"]) for e in held + booked}
    free = [b for b in free if (b["date"], b["start"], b["venue"]) not in mine]
    later = []
    for d, options in sorted(project_options(req, today, cands).items())[:31]:
        if d in taken:
            continue
        rk, b = options[0]
        later.append(dict(cal_entry(b), rank=round(rk, 3), on_sale=f"{planner.on_sale_at(d):%Y-%m-%d %H:%M}",
                          status="Provisional - opens later, can be held when it goes on sale",
                          alternatives=[f"{x['venue']} {x['start']}-{x['end']}" for _, x in options[1:3]],
                          **venue_contact(b["venue"])))
    result = {"request": planner.describe_request(req).split(": ", 1)[-1], "parsed": req,
              "venues_considered": [{"name": v["name"], "score": v["score"], "km": v["km"]} for v in cands],
              "already_booked": booked, "book_now": free[:limit], "provisional": held + later}
    if as_json:
        print(json.dumps(result, indent=1, default=str))
        return result

    def contact_lines(b):
        bits = [b["address"], b["phone"] and f"tel {b['phone']}"]
        out = "    " + " | ".join(x for x in bits if x)
        links = (("Book", b.get("book_url")), ("Website", b["website"])) if b.get("book_url") else \
            (("Venue bookings", b["venue_page"]), ("Website", b["website"]))
        for label, u in links:
            if u:
                out += f"\n    {label}: {u}"
        return out

    print(f"Request: {result['request']}")
    print(f"Venues considered: {len(cands)}")
    for b in booked:
        print(f"\nAlready booked: {b['date']} {b['start']}-{b['end']} {b['venue']}")
    print("\n1) BOOK NOW (on sale, best first):" if free else "\n1) BOOK NOW: nothing free and on sale in this time frame.")
    for b in free[:limit]:
        d = dt.date.fromisoformat(b["date"])
        print(f"  {d:%a %d %b} {b['start']}-{b['end']}  {b['venue']} - {b['kind']} ({b['court']})"
              f"  £{b['price'] or 0:.2f}  Court Score {b['score']}  {b['km']}km")
        print(contact_lines(b))
    if held or later:
        print("\n2) PROVISIONAL:")
    for b in held:
        d = dt.date.fromisoformat(b["date"])
        print(f"  {d:%a %d %b} {b['start']}-{b['end']}  {b['venue']} - in your basket, pay to confirm")
        print(contact_lines(b))
    for b in later:
        d = dt.date.fromisoformat(b["date"])
        print(f"  {d:%a %d %b} {b['start']}-{b['end']}  {b['venue']} - {b['kind']}  £{b['price'] or 0:.2f}"
              f"  (goes on sale {b['on_sale']})")
        print(contact_lines(b))
    return result


def cmd_dashboard_data(out):
    """Snapshot for the private dashboard page (Mac only): calendar, requests,
    venue ranking, recent cloud runs. Written to `out` (keep it out of git)."""
    import subprocess
    ctx = Ctx.get()
    today = now_london().date()
    events = []
    for e in sorted(planner.calendar_events(ctx.cal, today), key=lambda e: (e["date"], e["start"])):
        kind = {"c": "booked", "p": "provisional"}.get(e["uid"][0], "free" if "Free now" in e["title"] else "suggestion")
        events.append({"date": e["date"], "start": e["start"], "end": e["end"], "kind": kind,
                       "venue": e["title"].split(": ", 1)[-1].replace(" (pay to confirm)", ""),
                       "details": e.get("description", ""), "url": e.get("url") or ""})
    req_main = ctx.reqs[0] if ctx.reqs else planner.DEFAULT_REQUESTS[0]
    venues = [{"name": v["name"], "score": v["score"], "km": v["km"], "rating": v.get("rating"),
               "reviews": v.get("reviews"), "source": v.get("rating_source"), "area": v.get("area"),
               "courts": sorted({("Full" if "full" in a.lower() else "Single" if "single" in a.lower() else "Half")
                                 for a in (v["activities"] if isinstance(v["activities"], list)
                                           else v["activities"].values())})}
              for v in planner.candidates(dict(req_main, max_km=40, min_rating=0, venues=None),
                                          ctx.cat, ctx.settings)]
    gh = planner.find_gh()
    runs, secrets = [], []
    if gh:
        repo = ["-R", "kunleojosipe15-beep/court-watcher"]
        try:
            r = subprocess.run([gh, "run", "list", *repo, "-w", "court-watcher.yml", "-L", "8", "--json",
                                "status,conclusion,createdAt,event,databaseId"],
                               capture_output=True, text=True, timeout=30)
            runs = json.loads(r.stdout or "[]")
            r = subprocess.run([gh, "secret", "list", *repo, "--json", "name"], capture_output=True, text=True, timeout=30)
            secrets = [x["name"] for x in json.loads(r.stdout or "[]")]
        except Exception as e:
            log(f"  couldn't read GitHub runs: {e}")
    state = load_state()
    data = {"generated": now_london().isoformat(timespec="minutes"), "home": ctx.settings.get("home"),
            "events": events,
            "requests": [planner.describe_request(r) for r in ctx.store.get_json("requests.json", [])],
            "venues": venues, "runs": runs,
            "gist_token": "GIST_TOKEN" in secrets, "synced_at": ctx.cal.get("synced_at"),
            "nightly": state.get("nightly", {}),
            "links": {"basket": BETTER_BASKET, "bookings": "https://myaccount.better.org.uk/bookings/upcoming",
                      "actions": "https://github.com/kunleojosipe15-beep/court-watcher/actions/workflows/court-watcher.yml"}}
    Path(out).write_text(json.dumps(data, indent=1))
    log(f"Dashboard data: {len(events)} events, {len(venues)} venues -> {out}")


def cmd_list():
    reqs = Ctx.get().store.get_json("requests.json", planner.DEFAULT_REQUESTS)
    body = "\n".join(planner.describe_request(r) for r in reqs) or "No requests."
    phone_alert("Your court requests", body + "\n\nRemove one with action 'remove' and its id.",
                priority="default")
    if not os.environ.get("GITHUB_ACTIONS"):
        print(body)


def cmd_plan(rid):
    ctx = Ctx.get()
    req = next((r for r in ctx.reqs if r["id"] == rid), None)
    if not req:
        sys.exit(f"No request {rid}. Try --list.")
    print(planner.describe_request(req))
    for i, v in enumerate(ctx.cands(req), 1):
        print(f"{i:2}. {v['name']:<42} Court Score {v['score']:.2f}  {v['km']:>5}km  "
              f"(reviews {v.get('rating') or '-'} from {v.get('reviews') or 0}, {v['rating_source']})")


def main():
    global AUTO_BASKET
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    g = ap.add_mutually_exclusive_group(required=True)
    g.add_argument("--login", action="store_true", help="Mac: open a browser to log in to Better once")
    g.add_argument("--check", action="store_true", help="print matches only")
    g.add_argument("--once", action="store_true", help="check once and act on a match")
    g.add_argument("--loop", action="store_true", help="keep watching")
    g.add_argument("--cloud", action="store_true", help="one GitHub Actions run")
    g.add_argument("--test-alert", action="store_true", help="send a test phone notification")
    g.add_argument("--add", metavar="TEXT", help='new request, e.g. "2 hours on Fridays near Stratford"')
    g.add_argument("--remove", metavar="ID", help="remove a request by id")
    g.add_argument("--list", action="store_true", help="list your requests")
    g.add_argument("--find", metavar="TEXT", help="one-off search now, nothing saved or booked")
    g.add_argument("--plan", metavar="ID", help="ranked venues for a request")
    g.add_argument("--calendar", action="store_true", help="refresh suggestions and the calendar now")
    g.add_argument("--sync-bookings", action="store_true", help="read your Better bookings into the calendar")
    g.add_argument("--push-site", action="store_true", help="send courts to the website's organiser page (needs SITE_URL + SITE_SYNC_KEY)")
    g.add_argument("--dashboard-data", metavar="FILE", help="write the dashboard snapshot (Mac only)")
    g.add_argument("--probe-bookings", action="store_true", help="debug: print the bookings page's data shape")
    ap.add_argument("--no-basket", action="store_true", help="alert only, don't add to basket")
    ap.add_argument("--no-scan", action="store_true", help="with --add: save only, don't scan or book")
    ap.add_argument("--json", action="store_true", help="machine-readable output (--find, --list, --status)")
    args = ap.parse_args()
    if args.no_basket:
        AUTO_BASKET = False

    if args.login:
        return do_login()
    if args.test_alert:
        if not os.environ.get("NTFY_TOPIC"):
            sys.exit("Set NTFY_TOPIC first.")
        ok = phone_alert("Court watcher test", "Phone alerts are working.", BETTER_SITE, priority="default")
        print("sent" if ok else "failed")
        return 0 if ok else 1
    if args.add:
        return cmd_add(args.add, scan=not args.no_scan)
    if args.remove:
        ctx = Ctx.get()
        ok = planner.remove_request(ctx.store, args.remove.strip())
        if ok:   # drop that request's suggestions from the calendar
            ctx.reqs = planner.load_requests(ctx.store)
            refresh_projections(force=True)
            ctx.cal["free"] = []
        publish_calendar()
        phone_alert("Court request removed" if ok else "No such request",
                    f"Request {args.remove}", priority="default")
        print("removed" if ok else "not found")
        return 0
    if args.dashboard_data:
        return cmd_dashboard_data(args.dashboard_data)
    if args.find:
        cmd_find(args.find, as_json=args.json)
        return 0
    if args.list:
        if args.json:
            print(json.dumps(Ctx.get().store.get_json("requests.json", planner.DEFAULT_REQUESTS), indent=1))
            return 0
        return cmd_list()
    if args.plan:
        return cmd_plan(args.plan)
    if args.calendar:
        refresh_projections(force=True)
        publish_calendar()
        push_site()
        return 0
    if args.push_site:
        return 0 if push_site() else 1
    if args.sync_bookings or args.probe_bookings:
        sync_bookings(probe=args.probe_bookings)
        return publish_calendar()
    if args.check:
        run_once(dry_run=True)
        return 0
    if args.once:
        run_once()
        return housekeeping(sync=False)
    if args.cloud:
        run_cloud()
        return 0
    log(f"Watching for: {describe_requests()}. Ctrl+C to stop.")
    while True:
        try:
            run_once(systems=burst_systems(current_burst(now_london())))
            publish_calendar()
        except Exception as e:
            log(f"error: {e}")
        time.sleep(seconds_until_next_poll())


if __name__ == "__main__":
    sys.exit(main())
