"""
Court planner: your requests, the London venue catalogue, the Court Score
rating, ranking by distance, February-style look-ahead suggestions, and the
calendar feed (confirmed / provisional / suggestion).

Your private data (requests, home area, calendar) lives in a secret GitHub
gist, not in this public repo. See README.md.
"""

import datetime as dt
import json
import math
import os
import re
import urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
CATALOGUE_FILE = HERE / "venues.json"
LOCAL_PRIVATE = HERE / "private"          # Mac fallback when no gist is set (gitignored)
DAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

# ----------------------------- defaults ------------------------------------
DEFAULT_SETTINGS = {"home": "Leyton"}
DEFAULT_REQUESTS = [
    {"id": "weekends", "label": "Weekend evenings",
     "days": ["Sat", "Sun"], "times": {"Sat": "18:00-22:00", "Sun": "16:00-22:00"},
     "hours": 2, "near": None, "max_km": 25, "min_rating": 0,
     "prefer": "Score (Leyton)", "max_per_week": 2, "auto_basket": True},
    {"id": "february", "label": "February weekends",
     "days": ["Sat", "Sun"], "from": "2027-02-01", "to": "2027-02-28",
     "times": {"Sat": "18:00-22:00", "Sun": "16:00-22:00"},
     "hours": 2, "near": None, "max_km": 25, "min_rating": 0,
     "prefer": "Score (Leyton)", "max_per_week": 2, "auto_basket": True},
]
LOOKAHEAD_WEEKS = 8      # suggestions for open-ended requests this far ahead
BETTER_OPEN_DAYS = 6     # Better opens a day 6 days ahead, at 22:00

# Approximate centres of London areas, for "near ..." in requests.
AREAS = {
    "leyton": (51.5600, -0.0150), "leytonstone": (51.5683, 0.0083), "walthamstow": (51.5830, -0.0200),
    "chingford": (51.6310, 0.0000), "stratford": (51.5416, -0.0034), "hackney": (51.5450, -0.0553),
    "dalston": (51.5462, -0.0750), "homerton": (51.5470, -0.0420), "stoke newington": (51.5620, -0.0750),
    "shoreditch": (51.5265, -0.0786), "bethnal green": (51.5270, -0.0550), "bow": (51.5290, -0.0200),
    "mile end": (51.5250, -0.0333), "whitechapel": (51.5190, -0.0600), "canary wharf": (51.5054, -0.0235),
    "poplar": (51.5080, -0.0170), "west ham": (51.5280, 0.0050), "east ham": (51.5390, 0.0520),
    "forest gate": (51.5490, 0.0240), "barking": (51.5396, 0.0809), "dagenham": (51.5410, 0.1480),
    "ilford": (51.5590, 0.0741), "romford": (51.5750, 0.1830), "woodford": (51.6070, 0.0340),
    "tottenham": (51.5880, -0.0720), "wood green": (51.5970, -0.1090), "finsbury park": (51.5640, -0.1060),
    "holloway": (51.5530, -0.1170), "highbury": (51.5490, -0.0990), "islington": (51.5360, -0.1030),
    "angel": (51.5322, -0.1058), "old street": (51.5260, -0.0880), "king's cross": (51.5308, -0.1238),
    "kings cross": (51.5308, -0.1238), "camden": (51.5390, -0.1426), "kentish town": (51.5500, -0.1400),
    "hampstead": (51.5560, -0.1780), "swiss cottage": (51.5430, -0.1740), "kilburn": (51.5470, -0.1910),
    "enfield": (51.6520, -0.0810), "edmonton": (51.6150, -0.0620), "barnet": (51.6530, -0.2000),
    "finchley": (51.6000, -0.1900), "hendon": (51.5830, -0.2260), "wembley": (51.5560, -0.2800),
    "harrow": (51.5800, -0.3350), "ealing": (51.5130, -0.3050), "acton": (51.5080, -0.2700),
    "shepherd's bush": (51.5050, -0.2250), "white city": (51.5120, -0.2240), "hammersmith": (51.4927, -0.2240),
    "chiswick": (51.4920, -0.2580), "brentford": (51.4860, -0.3090), "fulham": (51.4730, -0.2000),
    "chelsea": (51.4870, -0.1680), "kensington": (51.5010, -0.1930), "notting hill": (51.5090, -0.1960),
    "paddington": (51.5160, -0.1750), "marylebone": (51.5220, -0.1550), "westminster": (51.4975, -0.1357),
    "central london": (51.5074, -0.1278), "central": (51.5074, -0.1278), "city": (51.5155, -0.0922),
    "bermondsey": (51.4980, -0.0640), "southwark": (51.5030, -0.0930), "elephant and castle": (51.4950, -0.1000),
    "peckham": (51.4740, -0.0690), "camberwell": (51.4740, -0.0930), "brixton": (51.4613, -0.1150),
    "clapham": (51.4620, -0.1380), "battersea": (51.4700, -0.1550), "wandsworth": (51.4570, -0.1920),
    "putney": (51.4610, -0.2160), "streatham": (51.4280, -0.1310), "tooting": (51.4270, -0.1680),
    "wimbledon": (51.4214, -0.2064), "mitcham": (51.4030, -0.1680), "croydon": (51.3762, -0.0982),
    "thornton heath": (51.3990, -0.1000), "crystal palace": (51.4200, -0.0730), "sydenham": (51.4270, -0.0540),
    "lewisham": (51.4615, -0.0140), "catford": (51.4450, -0.0200), "greenwich": (51.4826, -0.0077),
    "deptford": (51.4780, -0.0260), "woolwich": (51.4900, 0.0650), "eltham": (51.4510, 0.0530),
    "bromley": (51.4060, 0.0150), "kingston": (51.4120, -0.3000), "richmond": (51.4613, -0.3037),
    "twickenham": (51.4470, -0.3280), "teddington": (51.4270, -0.3330), "hampton": (51.4160, -0.3680),
    "hounslow": (51.4680, -0.3610), "southall": (51.5110, -0.3760), "hayes": (51.5120, -0.4210),
    "uxbridge": (51.5460, -0.4780),
}


# ----------------------------- private store (secret gist) -----------------
class Store:
    """Reads/writes private JSON + the calendar. Uses the secret gist in
    GIST_ID (with GIST_TOKEN) when set, otherwise the local private/ folder."""

    def __init__(self):
        self.gist = os.environ.get("GIST_ID", "").strip()
        id_file = LOCAL_PRIVATE / "gist_id"          # Mac: the gist id, kept out of git
        if not self.gist and id_file.exists():
            self.gist = id_file.read_text().strip()
        self.token = os.environ.get("GIST_TOKEN", "").strip()
        self.gh = None if self.token else find_gh()   # Mac: use your existing `gh` login
        self.files = {}
        self.dirty = {}
        self.ok = True
        if self.gist:
            try:
                g = self._api("GET")
                for name, f in g.get("files", {}).items():
                    content = f.get("content")
                    if f.get("truncated") and f.get("raw_url"):
                        content = urllib.request.urlopen(f["raw_url"], timeout=30).read().decode()
                    self.files[name] = content
            except Exception as e:
                print(f"  couldn't read the gist: {e}")
                self.ok = False
        else:
            LOCAL_PRIVATE.mkdir(exist_ok=True)
            for p in LOCAL_PRIVATE.glob("*"):
                self.files[p.name] = p.read_text()

    def _api(self, method, body=None):
        if self.gh:
            import subprocess
            r = subprocess.run([self.gh, "api", "-X", method, f"gists/{self.gist}"]
                               + (["--input", "-"] if body is not None else []),
                               input=json.dumps(body) if body is not None else None,
                               capture_output=True, text=True, timeout=60)
            if r.returncode:
                raise RuntimeError(r.stderr.strip()[:200])
            return json.loads(r.stdout)
        req = urllib.request.Request(
            f"https://api.github.com/gists/{self.gist}", method=method,
            data=json.dumps(body).encode() if body is not None else None,
            headers={"Accept": "application/vnd.github+json", "User-Agent": "court-watcher",
                     **({"Authorization": f"Bearer {self.token}"} if self.token else {})})
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)

    def get_json(self, name, default):
        try:
            return json.loads(self.files[name]) if self.files.get(name) else default
        except Exception:
            return default

    def put(self, name, text):
        if self.files.get(name) != text:
            self.files[name] = text
            self.dirty[name] = text

    def put_json(self, name, data):
        self.put(name, json.dumps(data, indent=2) + "\n")

    def save(self):
        if not self.dirty:
            return True
        if self.gist:
            if not ((self.token or self.gh) and self.ok):
                print("  calendar not saved: add the GIST_TOKEN secret (see README)")
                return False
            try:
                self._api("PATCH", {"files": {n: {"content": t} for n, t in self.dirty.items()}})
            except Exception as e:
                print(f"  couldn't update the gist: {e}")
                return False
        else:
            for n, t in self.dirty.items():
                (LOCAL_PRIVATE / n).write_text(t)
        self.dirty = {}
        return True


def find_gh():
    """The GitHub CLI, if installed and logged in (Mac only, never in CI)."""
    import shutil
    if os.environ.get("GITHUB_ACTIONS"):
        return None
    for c in [os.environ.get("GH_BIN"), shutil.which("gh"), *sorted(HERE.glob(".tools/gh_*/bin/gh"))]:
        if c and Path(c).exists():
            return str(c)
    return None


# ----------------------------- catalogue + rating --------------------------
def load_catalogue():
    return json.loads(CATALOGUE_FILE.read_text())


def court_score(v):
    """Our own 0-5 Court Score for a venue.
    70%: online reviews, shrunk towards 3.7 when there are few of them
         (so 4.5 from 16 reviews doesn't beat 4.2 from 1,500).
    30%: the best court on offer (full 5, single 4.5, half 3.5)."""
    n = v.get("reviews") or 0
    r = v.get("rating") or 3.7
    reviews = (r * n + 3.7 * 25) / (n + 25)
    acts = v["activities"] if isinstance(v["activities"], list) else list(v["activities"].values())
    text = " ".join(acts).lower()
    court = 5.0 if "full" in text else 4.5 if "single" in text else 3.5
    return round(0.7 * reviews + 0.3 * court, 2)


def km_between(a, b):
    (la1, lo1), (la2, lo2) = a, b
    p = math.radians
    h = math.sin(p(la2 - la1) / 2) ** 2 + math.cos(p(la1)) * math.cos(p(la2)) * math.sin(p(lo2 - lo1) / 2) ** 2
    return 2 * 6371 * math.asin(math.sqrt(h))


def locate(place, catalogue=None):
    """'Leyton' / 'Score' / '51.56,-0.01' -> (lat, lng) or None."""
    if not place:
        return None
    s = place.strip().lower()
    m = re.match(r"^(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)$", s)
    if m:
        return float(m.group(1)), float(m.group(2))
    if s in AREAS:
        return AREAS[s]
    for name, ll in AREAS.items():
        if s.startswith(name) or name.startswith(s):
            return ll
    for v in catalogue or []:
        if s in v["name"].lower() or s in (v.get("area") or "").lower():
            return v["lat"], v["lng"]
    return None


def candidates(req, catalogue, settings):
    """Venues allowed by a request, each with distance and Court Score,
    best first (preferred venue always first)."""
    here = locate(req.get("near") or settings.get("home"), catalogue)
    out = []
    for v in catalogue:
        if req.get("venues") and not any(x.lower() in v["name"].lower() for x in req["venues"]):
            continue
        cs = court_score(v)
        if cs < (req.get("min_rating") or 0):
            continue
        km = km_between(here, (v["lat"], v["lng"])) if here else None
        if km is not None and req.get("max_km") and km > req["max_km"]:
            continue
        out.append(dict(v, score=cs, km=round(km, 1) if km is not None else None))
    pref = (req.get("prefer") or "").lower()
    out.sort(key=lambda v: (not (pref and pref in v["name"].lower()), -venue_rank(v, req)))
    return out


def venue_rank(v, req):
    near = 1 - min(1, (v["km"] or 0) / (req.get("max_km") or 25))
    return 0.6 * v["score"] / 5 + 0.4 * near


def block_rank(blk, req):
    """Higher is better. Preferred venue wins outright; then Court Score,
    closeness and price per hour."""
    pref = (req.get("prefer") or "").lower()
    if pref and pref in blk["venue"].lower():
        return 10
    hrs = max(0.5, (hm(blk["end"]) - hm(blk["start"])) / 60)
    per_hour = (blk.get("price") or 0) / hrs
    value = 0.5 if not blk.get("price") else max(0, min(1, (80 - per_hour) / 65))
    near = 1 - min(1, (blk.get("km") or 0) / (req.get("max_km") or 25))
    return 0.45 * (blk.get("score") or 3.7) / 5 + 0.35 * near + 0.2 * value


# ----------------------------- requests ------------------------------------
def hm(s):
    h, m = map(int, s.split(":"))
    return h * 60 + m


def req_window(req, date):
    """(start, end) for this request on this date, or None if not wanted."""
    d = dt.date.fromisoformat(date)
    if req.get("dates") and date not in req["dates"]:
        return None
    if req.get("from") and date < req["from"]:
        return None
    if req.get("to") and date > req["to"]:
        return None
    if req.get("days") and DAYS[d.weekday()] not in req["days"]:
        return None
    t = req.get("times") or "16:00-22:00"
    if isinstance(t, dict):
        t = t.get(DAYS[d.weekday()]) or t.get("default") or "16:00-22:00"
    a, b = t.split("-")
    return a, b


def req_dates(req, start, end):
    """Dates (YYYY-MM-DD) in [start, end] this request wants."""
    out, d = [], start
    while d <= end:
        if req_window(req, d.isoformat()):
            out.append(d.isoformat())
        d += dt.timedelta(days=1)
    return out


def req_end(req, today):
    if req.get("to"):
        return dt.date.fromisoformat(req["to"])
    if req.get("dates"):
        return max(dt.date.fromisoformat(x) for x in req["dates"])
    return today + dt.timedelta(weeks=LOOKAHEAD_WEEKS)


def describe_request(r):
    days = "/".join(r["days"]) if r.get("days") else "any day"
    if r.get("dates"):
        days = ", ".join(r["dates"])
    t = r.get("times") or "16:00-22:00"
    if isinstance(t, dict):
        t, days = ", ".join(f"{k} {v}" for k, v in t.items()), ""
    span = f" from {r['from']}" if r.get("from") else ""
    span += f" to {r['to']}" if r.get("to") else ""
    where = f" near {r['near']}" if r.get("near") else " near home"
    extra = f", within {r['max_km']}km" if r.get("max_km") else ""
    extra += f", Court Score {r['min_rating']}+" if r.get("min_rating") else ""
    extra += f", {r['prefer']} first" if r.get("prefer") else ""
    extra += "" if r.get("auto_basket", True) else ", suggest only"
    return f"[{r['id']}] {r.get('label', '')}: {r.get('hours', 2)}h, {' '.join(x for x in (days, t) if x)}{span}{where}{extra}"


MONTHS = ["january", "february", "march", "april", "may", "june", "july",
          "august", "september", "october", "november", "december"]


def _clock(h, m, ap, other_ap=None):
    h, m = int(h), int(m or 0)
    ap = ap or other_ap
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    if not ap and h < 9:          # "6-10" means evening
        h += 12
    return f"{h:02d}:{m:02d}"


_MON = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*"


def _day(d, mon, today):
    i = [m[:3] for m in MONTHS].index(mon[:3])
    y = today.year + (1 if i + 1 < today.month else 0)
    return dt.date(y, i + 1, int(d))


def _parse_dates(s, r, today):
    """Time frame -> r["dates"] / r["from"]+r["to"]. Returns `s` with the date
    words blanked out, so "from 15 Dec" isn't read as a 3pm start.
    Understands: 2027-02-06, 14 Feb, 15-20 Dec, 15 Dec to 10 Jan,
    between 1 and 14 Feb, February, today, tomorrow, this/next week(end),
    this/next month, next 10 days / next 3 weeks."""
    blank = lambda m: " " * (m.end() - m.start())
    span = lambda a, b: r.update({"from": a.isoformat(), "to": b.isoformat()})
    sep = r"\s*(?:-|to|until|till|through|and)\s*"
    # ranges first
    m = re.search(rf"(20\d\d-\d\d-\d\d){sep}(20\d\d-\d\d-\d\d)", s)
    if m:
        span(*sorted([dt.date.fromisoformat(m.group(1)), dt.date.fromisoformat(m.group(2))]))
        return s[:m.start()] + blank(m) + s[m.end():]
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}{sep}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b", s)
    if m:
        a, b = _day(m.group(1), m.group(2), today), _day(m.group(3), m.group(4), today)
        if b < a:
            b = b.replace(year=b.year + 1)
        span(a, b)
        return s[:m.start()] + blank(m) + s[m.end():]
    m = re.search(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?{sep}(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b", s)
    if m:
        span(_day(m.group(1), m.group(3), today), _day(m.group(2), m.group(3), today))
        return s[:m.start()] + blank(m) + s[m.end():]
    # relative frames
    wk = today - dt.timedelta(days=today.weekday())
    rel = [
        (r"\btoday\b", today, today), (r"\btomorrow\b", today + dt.timedelta(1), today + dt.timedelta(1)),
        (r"\bthis weekend\b", wk + dt.timedelta(5), wk + dt.timedelta(6)),
        (r"\bnext weekend\b", wk + dt.timedelta(12), wk + dt.timedelta(13)),
        (r"\bthis week\b", today, wk + dt.timedelta(6)),
        (r"\bnext week\b", wk + dt.timedelta(7), wk + dt.timedelta(13)),
        (r"\bthis month\b", today, dt.date(today.year + (today.month == 12), today.month % 12 + 1, 1) - dt.timedelta(1)),
    ]
    for pat, a, b in rel:
        m = re.search(pat, s)
        if m:
            span(a, b)
            return s[:m.start()] + blank(m) + s[m.end():]
    m = re.search(r"\b(?:next|in the next|over the next|within the next)\s+(\d+)\s*(days?|weeks?)\b", s)
    if m:
        n = int(m.group(1)) * (7 if m.group(2).startswith("w") else 1)
        span(today, today + dt.timedelta(days=n))
        return s[:m.start()] + blank(m) + s[m.end():]
    if re.search(r"\bnext month\b", s):
        y, mo = today.year + (today.month == 12), today.month % 12 + 1
        span(dt.date(y, mo, 1), dt.date(y + (mo == 12), mo % 12 + 1, 1) - dt.timedelta(1))
        return re.sub(r"\bnext month\b", "          ", s)
    # single dates / months
    iso = re.findall(r"\b(20\d\d-\d\d-\d\d)\b", s)
    if iso:
        r["dates"] = sorted(set(iso))
        return re.sub(r"\b20\d\d-\d\d-\d\d\b", "          ", s)
    days = [m for m in re.finditer(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MON}\b", s)]
    if days:
        r["dates"] = sorted({_day(m.group(1), m.group(2), today).isoformat() for m in days})
        for m in days:
            s = s[:m.start()] + blank(m) + s[m.end():]
        return s
    for i, mon in enumerate(MONTHS):
        m = re.search(rf"\b({mon}|{mon[:3]})\b", s)
        if m:
            y = today.year + (1 if i + 1 < today.month else 0)
            span(dt.date(y, i + 1, 1), dt.date(y + (i == 11), (i + 1) % 12 + 1, 1) - dt.timedelta(days=1))
            return s[:m.start()] + blank(m) + s[m.end():]
    return s



def parse_request(text, today=None):
    """Plain English -> request dict, e.g.
    'court for 2 hours on Fridays 6pm-10pm near Stratford within 8km rating 3.8 in February'."""
    today = today or dt.date.today()
    s = " " + text.lower().replace("–", "-").replace("—", "-") + " "
    r = {"hours": 2, "auto_basket": True}

    m = re.search(r"(\d+(?:\.\d+)?)\s*(?:h|hr|hrs|hour|hours)\b", s)
    if m:
        r["hours"] = float(m.group(1)) if "." in m.group(1) else int(m.group(1))
    elif re.search(r"\b(an|one) hour\b", s):
        r["hours"] = 1
    m = re.search(r"(\d+)\s*(?:min|mins|minutes)\b", s)
    if m and not re.search(r"\d\s*(?:h|hr|hrs|hour|hours)\b", s):
        r["hours"] = round(int(m.group(1)) / 60, 2)

    days = set()
    for i, d in enumerate(["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]):
        if re.search(rf"\b({d}s?|{d[:3]}s?)\b", s):
            days.add(DAYS[i])
    if re.search(r"\bweekends?\b", s):
        days |= {"Sat", "Sun"}
    if re.search(r"\bweekdays?\b", s):
        days |= {"Mon", "Tue", "Wed", "Thu", "Fri"}
    if days:
        r["days"] = [d for d in DAYS if d in days]

    s = _parse_dates(s, r, today)

    m = re.search(r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\s*(?:-|to|until)\s*(\d{1,2})(?::(\d{2}))?\s*(am|pm)?\b", s)
    if m and not re.match(r"\d{4}", s[m.start():m.start() + 4]):
        r["times"] = f"{_clock(m.group(1), m.group(2), m.group(3), m.group(6))}-" \
                     f"{_clock(m.group(4), m.group(5), m.group(6))}"
    else:
        m = re.search(r"\b(?:after|from)\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
        if m:
            r["times"] = f"{_clock(m.group(1), m.group(2), m.group(3))}-22:00"
        else:
            m = re.search(r"\bbefore\s+(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", s)
            if m:
                r["times"] = f"16:00-{_clock(m.group(1), m.group(2), m.group(3))}"
    if "times" not in r and re.search(r"\bmorning\b", s):
        r["times"] = "07:00-12:00"
    if "times" not in r and re.search(r"\bafternoon\b", s):
        r["times"] = "12:00-17:00"

    m = re.search(r"\bnear\s+([a-z' .\-]+?)(?=,|\s+(?:within|rating|from|on|in|for|between|at|after|before|max|under|\d)|\s*$)", s)
    if m:
        r["near"] = m.group(1).strip(" ,.").title()
    m = re.search(r"\bwithin\s+(\d+(?:\.\d+)?)\s*(km|kilomet\w*|mi|miles?)\b", s)
    if m:
        k = float(m.group(1))
        r["max_km"] = round(k * 1.609 if m.group(2).startswith("mi") else k, 1)
    m = re.search(r"\b(?:rating|rated|score)\s*(?:of\s*)?(?:at least\s*|above\s*|over\s*)?(\d(?:\.\d)?)", s) \
        or re.search(r"\b(\d(?:\.\d)?)\s*\+?\s*stars?\b", s)
    if m:
        r["min_rating"] = float(m.group(1))
    m = re.search(r"\bat\s+([a-z' ]+?)(?=\s+(?:near|within|rating|from|on|in|for|between|\d)|\s*$)", s)
    if m and not re.match(r"\d", m.group(1)):
        r["venues"] = [m.group(1).strip().title()]
        r["prefer"] = r["venues"][0]
    if re.search(r"\b(suggest(ions)? only|just suggest|don'?t (book|basket)|no basket)\b", s):
        r["auto_basket"] = False

    if r.get("dates") is None and not r.get("days") and not r.get("from"):
        r["days"] = list(DAYS)
    r.setdefault("max_km", 10 if r.get("near") or not r.get("venues") else 40)
    m = re.match(r"\s*([A-Za-z][\w '&-]{1,30}):", text)   # "Name: ..." -> label "Name"
    r["label"] = m.group(1).strip() if m else text.strip()[:80]
    return r


def load_requests(store):
    reqs = store.get_json("requests.json", None)
    if reqs is None:
        reqs = DEFAULT_REQUESTS
        store.put_json("requests.json", reqs)
    return [r for r in reqs if r.get("active", True)]


def add_request(store, text):
    reqs = store.get_json("requests.json", None) or list(DEFAULT_REQUESTS)
    r = parse_request(text)
    used = {x["id"] for x in reqs}
    n = 1
    while f"r{n}" in used:
        n += 1
    r["id"] = f"r{n}"
    reqs.append(r)
    store.put_json("requests.json", reqs)
    return r


def remove_request(store, rid):
    reqs = store.get_json("requests.json", None) or list(DEFAULT_REQUESTS)
    keep = [r for r in reqs if r["id"] != rid]
    store.put_json("requests.json", keep)
    return len(keep) != len(reqs)


# ----------------------------- calendar (.ics) -----------------------------
LONDON_TZ = None


def _utc(date, hhmm):
    from zoneinfo import ZoneInfo
    local = dt.datetime.fromisoformat(f"{date}T{hhmm}").replace(tzinfo=ZoneInfo("Europe/London"))
    return local.astimezone(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")


def _esc(s):
    return str(s).replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")


def build_ics(events):
    """events: dicts with uid, date, start, end, title, status, description, url, location."""
    now = dt.datetime.now(dt.timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    lines = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//court-watcher//EN", "CALSCALE:GREGORIAN",
             "METHOD:PUBLISH", "X-WR-CALNAME:Basketball courts", "X-WR-TIMEZONE:Europe/London",
             "REFRESH-INTERVAL;VALUE=DURATION:PT1H", "X-PUBLISHED-TTL:PT1H"]
    for e in sorted(events, key=lambda e: (e["date"], e["start"])):
        lines += ["BEGIN:VEVENT", f"UID:{e['uid']}@court-watcher", f"DTSTAMP:{now}",
                  f"DTSTART:{_utc(e['date'], e['start'])}", f"DTEND:{_utc(e['date'], e['end'])}",
                  f"SUMMARY:{_esc(e['title'])}", f"STATUS:{e['status']}",
                  f"TRANSP:{'OPAQUE' if e['status'] == 'CONFIRMED' else 'TRANSPARENT'}"]
        if e.get("location"):
            lines.append(f"LOCATION:{_esc(e['location'])}")
        if e.get("description"):
            lines.append(f"DESCRIPTION:{_esc(e['description'])}")
        if e.get("url"):
            lines.append(f"URL:{e['url']}")
        if e.get("alarm_minutes"):
            lines += ["BEGIN:VALARM", "ACTION:DISPLAY", f"DESCRIPTION:{_esc(e['title'])}",
                      f"TRIGGER:-PT{int(e['alarm_minutes'])}M", "END:VALARM"]
        lines.append("END:VEVENT")
    lines.append("END:VCALENDAR")
    # fold long lines (RFC 5545: 75 octets)
    out = []
    for ln in lines:
        while len(ln.encode()) > 75:
            cut = 74
            while len(ln[:cut].encode()) > 74:
                cut -= 1
            out.append(ln[:cut])
            ln = " " + ln[cut:]
        out.append(ln)
    return "\r\n".join(out) + "\r\n"


def on_sale_at(date):
    d = dt.date.fromisoformat(date) - dt.timedelta(days=BETTER_OPEN_DAYS)
    return dt.datetime.combine(d, dt.time(22, 0))


def calendar_events(cal, today):
    """cal = private calendar state:
       {"confirmed": [...], "provisional": [...], "free": [...], "projected": [...]}"""
    events, taken = [], set()
    for b in cal.get("confirmed", []):
        if b["date"] < today.isoformat():
            continue
        taken.add(b["date"])
        events.append({"uid": f"c-{b['date']}-{b['start']}-{slug(b['venue'])}", "date": b["date"],
                       "start": b["start"], "end": b["end"], "status": "CONFIRMED",
                       "title": f"🏀 Booked: {b['venue']}", "location": b.get("address") or b["venue"],
                       "description": f"Confirmed booking. {b.get('court', '')}".strip(),
                       "url": "https://myaccount.better.org.uk/bookings/upcoming", "alarm_minutes": 120})
    for b in cal.get("provisional", []):
        if b["date"] < today.isoformat() or any(
                c["date"] == b["date"] and c["start"] == b["start"] for c in cal.get("confirmed", [])):
            continue
        taken.add(b["date"])
        events.append({"uid": f"p-{b['date']}-{b['start']}-{slug(b['venue'])}", "date": b["date"],
                       "start": b["start"], "end": b["end"], "status": "TENTATIVE",
                       "title": f"⏳ Provisional: {b['venue']} (pay to confirm)",
                       "location": b.get("address") or b["venue"],
                       "description": f"In your Better basket on {b.get('added', '')} - not paid yet. "
                                      f"{b.get('court', '')} £{b.get('price') or 0:.2f}. "
                                      f"Pay at https://bookings.better.org.uk/basket",
                       "url": b.get("book_url") or "https://bookings.better.org.uk/basket"})
    for kind in ("free", "projected"):
        for b in cal.get(kind, []):
            if b["date"] < today.isoformat() or b["date"] in taken:
                continue
            taken.add(b["date"])
            alts = "\n".join(f"Alt: {a}" for a in b.get("alternatives", []))
            if kind == "free":
                title = f"💡 Free now: {b['venue']}"
                desc = f"Free right now - not booked. {b.get('court', '')}"
            else:
                sale = on_sale_at(b["date"])
                title = f"💡 Suggestion: {b['venue']}"
                desc = (f"Usually runs at this time. Goes on sale {sale:%a %d %b} at 10pm - "
                        f"the watcher will try for you.")
            desc += f"\nCourt Score {b.get('score', '?')}/5, {b.get('km', '?')}km away"
            if b.get("price"):
                desc += f", £{b['price']:.2f}"
            if alts:
                desc += "\n" + alts
            events.append({"uid": f"s-{b['date']}", "date": b["date"], "start": b["start"], "end": b["end"],
                           "status": "TENTATIVE", "title": title, "location": b.get("address") or b["venue"],
                           "description": desc, "url": b.get("book_url")})
    return events


def slug(s):
    return re.sub(r"[^a-z0-9]+", "-", s.lower()).strip("-")


# ----------------------------- your Better bookings ------------------------
def parse_bookings(payloads):
    """Find bookings in the JSON the account page loads. Tolerant of shape:
    looks for objects with a date, a start time and a venue/location name."""
    found = []

    def text_of(x):
        if isinstance(x, dict):
            return x.get("name") or x.get("format_24_hour") or x.get("raw") or ""
        return x if isinstance(x, str) else ""

    def walk(o):
        if isinstance(o, list):
            for x in o:
                walk(x)
            return
        if not isinstance(o, dict):
            return
        start = o.get("starts_at") or o.get("start_time") or o.get("startTime") or o.get("start")
        end = o.get("ends_at") or o.get("end_time") or o.get("endTime") or o.get("end")
        date = o.get("date") or o.get("booking_date") or o.get("startDate")
        venue = o.get("venue") or o.get("venue_name") or o.get("location") or o.get("site")
        name = o.get("name") or o.get("activity_name") or o.get("activity") or o.get("category")
        st, en = _time(start), _time(end)
        d = _date(date) or _date(start)
        if st and d and (venue or name):
            vtxt = text_of(venue)
            ntxt = text_of(name)
            if "basket" in f"{vtxt} {ntxt}".lower() or not vtxt:
                pass
            found.append({"date": d, "start": st, "end": en or st, "venue": vtxt or ntxt,
                          "court": ntxt, "status": str(o.get("status") or "")})
            return
        for x in o.values():
            if isinstance(x, (list, dict)):
                walk(x)

    for p in payloads:
        walk(p)
    seen, out = set(), []
    for b in found:
        k = (b["date"], b["start"], b["venue"])
        if k not in seen and "cancel" not in b["status"].lower():
            seen.add(k)
            out.append(b)
    return out


def _time(x):
    if isinstance(x, dict):
        x = x.get("format_24_hour") or x.get("raw") or x.get("time") or x.get("local") or ""
    if not isinstance(x, str):
        return None
    m = re.search(r"(?:T|\s|^)(\d{2}):(\d{2})", x)
    return f"{m.group(1)}:{m.group(2)}" if m else None


def _date(x):
    if isinstance(x, dict):
        x = x.get("raw") or x.get("date") or x.get("local") or ""
    if not isinstance(x, str):
        return None
    m = re.search(r"(20\d\d-\d\d-\d\d)", x)
    return m.group(1) if m else None


def key_shape(o, depth=0):
    """Structure of JSON without any values - safe to print in public logs."""
    if depth > 5:
        return "..."
    if isinstance(o, dict):
        return {k: key_shape(v, depth + 1) for k, v in list(o.items())[:40]}
    if isinstance(o, list):
        return [key_shape(o[0], depth + 1)] if o else []
    return type(o).__name__
