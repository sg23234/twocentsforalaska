"""Alaska Railroad high-frequency proxies, written to site/data/railroad.json.

Two parts, each runs on its own (a failure in one keeps the other's last data):

  1. Rail-barge sailings, Seattle to Whittier (weekly). The railroad posts its marine
     shipping schedule (voyage number, Seattle departure, Whittier arrival) at
     alaskarailroad.com/freight/shipping-schedule. Each run logs every voyage it sees.
     A voyage keeps the departure date it was first posted with, so a slip shows up as
     days late. From the log: northbound sailings per week and per four weeks.

  2. Interior coal and fuel receipts (monthly). EIA-923 fuel receipts at Alaska power
     plants, all sectors, from the EIA API (electricity/electric-power-operational-data).
     Every coal-fired plant in Alaska is in the Interior (Healy, Fairbanks, North Pole
     area), and most of that coal moves from Usibelli by rail. Petroleum liquids are
     statewide, so they include rural diesel; the page says so.

The annual series (tons, railcars, revenue) is hand-kept in data/manual/railroad.json.

Usage:  python3 scripts/fetch_railroad.py           (EIA part needs EIA_API_KEY)
        RAIL_HTML=file.html python3 scripts/fetch_railroad.py   # parse a saved page (testing)
"""
import html as htmllib
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "site" / "data"
OUT = DATA / "railroad.json"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
SCHEDULE = "https://alaskarailroad.com/freight/shipping-schedule"
EIA_ROUTE = "https://api.eia.gov/v2/electricity/electric-power-operational-data/"
TODAY = datetime.now(timezone.utc).date()
DATE = r"(\d{1,2})/(\d{1,2})/(\d{4})"


def get(url, tries=3):
    err = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception as e:
            err = e
            time.sleep(6 * (i + 1))
    raise RuntimeError(f"request failed: {type(err).__name__}")


def iso(m, d, y):
    return date(int(y), int(m), int(d)).isoformat()


# ---------------------------------------------------------------- 1. sailings

def parse_schedule(raw):
    """Rows of the marine schedule: (direction, voyage, etd_seattle, eta_whittier)."""
    text = re.sub(r"<[^>]+>", " ", raw)
    text = re.sub(r"\s+", " ", htmllib.unescape(text))
    rows = []
    for m in re.finditer(r"(North|South)bound\s*(\d{4})((?:\s*" + DATE + r"){2,6})", text, re.I):
        dates = re.findall(DATE, m.group(3))
        try:
            etd, whit = iso(*dates[0]), iso(*dates[1])
        except ValueError:
            continue
        rows.append((m.group(1).capitalize(), m.group(2), etd, whit))
    return rows


def week_start(d):
    d = date.fromisoformat(d) if isinstance(d, str) else d
    return (d - timedelta(days=d.weekday())).isoformat()


def update_sailings(old):
    log = (old.get("sailings") or {}).get("voyages", {})
    local = os.environ.get("RAIL_HTML")
    raw = Path(local).read_text() if local else get(SCHEDULE).decode("utf-8", "replace")
    rows = parse_schedule(raw)
    if not rows:
        raise RuntimeError("no voyages found on the shipping schedule page")
    seen = TODAY.isoformat()
    for direction, voy, etd, whit in rows:
        v = log.get(voy)
        if not v:
            log[voy] = {"dir": direction, "etd_posted": etd, "etd": etd, "eta_whittier": whit,
                        "first_seen": seen, "last_seen": seen}
        else:
            v.update({"etd": etd, "eta_whittier": whit, "last_seen": seen})
    for v in log.values():
        v["slip_days"] = (date.fromisoformat(v["etd"]) - date.fromisoformat(v["etd_posted"])).days

    nb = sorted((v for v in log.values() if v["dir"] == "North"), key=lambda v: v["etd"])
    # Weekly counts from the first logged week through the current week.
    weeks = {}
    for v in nb:
        weeks.setdefault(week_start(v["etd"]), []).append(v)
    if nb:
        w, end = date.fromisoformat(week_start(nb[0]["etd"])), date.fromisoformat(week_start(TODAY))
        dates, counts = [], []
        while w <= end:
            dates.append(w.isoformat())
            counts.append(len(weeks.get(w.isoformat(), [])))
            w += timedelta(days=7)
    else:
        dates, counts = [], []
    upcoming = [{"voyage": k, **v} for k, v in sorted(log.items(), key=lambda kv: kv[1]["etd"])
                if v["dir"] == "North" and v["etd"] > seen][:4]
    return {"voyages": dict(sorted(log.items())), "weekly": {"dates": dates, "values": counts},
            "upcoming": upcoming,
            "checked": seen, "voyages_on_page": len(rows)}


# ---------------------------------------------------------------- 2. coal and fuel receipts

def eia(path_params, key):
    url = EIA_ROUTE + path_params + ("&" if "?" in path_params else "?") + urllib.parse.urlencode({"api_key": key})
    return json.loads(get(url))


def update_receipts():
    key = os.environ.get("EIA_API_KEY", "").strip()
    if not key:
        raise RuntimeError("EIA_API_KEY not set")
    meta = eia("", key).get("response", {})
    data = meta.get("data") or {}
    cols = set(data) if isinstance(data, dict) else {c.get("id") if isinstance(c, dict) else c for c in data}
    field = "receipts" if "receipts" in cols else None
    if not field:
        raise RuntimeError(f"EIA route has no receipts column (columns: {', '.join(list(cols)[:12])})")
    out = {}
    for fuel, name in (("COW", "coal"), ("PEL", "petroleum")):
        q = urllib.parse.urlencode([("frequency", "monthly"), ("data[]", field), ("facets[location][]", "AK"),
                                    ("facets[sectorid][]", "99"), ("facets[fueltypeid][]", fuel),
                                    ("start", "2015-01"), ("sort[0][column]", "period"),
                                    ("sort[0][direction]", "asc"), ("length", "5000")])
        rows = eia("data/?" + q, key).get("response", {}).get("data", [])
        pts = []
        for r in rows:
            try:
                pts.append((r["period"][:7] + "-01", float(r[field])))
            except (TypeError, ValueError, KeyError):
                continue  # EIA withholds some Alaska months
        if not pts:
            raise RuntimeError(f"EIA returned no {name} receipts for Alaska")
        unit = rows[0].get(f"{field}-units") or ("thousand tons" if name == "coal" else "thousand barrels")
        out[name] = {"dates": [p[0] for p in pts], "values": [p[1] for p in pts], "units": unit}
    return out


# ---------------------------------------------------------------- main

def main():
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    new = dict(old)
    problems = []
    try:
        new["sailings"] = update_sailings(old)
        s = new["sailings"]
        print(f"sailings: {s['voyages_on_page']} voyages on page, {len(s['voyages'])} logged")
    except Exception as e:
        problems.append(f"Rail-barge schedule: {e}")
    if os.environ.get("RAIL_HTML") is None:
        try:
            new["receipts"] = update_receipts()
            c = new["receipts"]["coal"]
            print(f"receipts: coal through {c['dates'][-1]}")
        except Exception as e:
            problems.append(f"EIA fuel receipts: {e}")
    new["fetched"] = TODAY.isoformat()
    OUT.write_text(json.dumps(new, indent=1) + "\n")

    sp = DATA / "status.json"
    st = json.loads(sp.read_text()) if sp.exists() else {}
    st["railroad"] = {"source": "Alaska Railroad shipping schedule; EIA API (EIA-923 receipts)",
                      "fetched": TODAY.isoformat(), "problems": problems}
    sp.write_text(json.dumps(dict(sorted(st.items())), indent=1) + "\n")
    if problems:
        print("problems:", *problems, sep="\n  ")
        sys.exit(1)


if __name__ == "__main__":
    main()
