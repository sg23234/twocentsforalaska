"""Weather disruption log for Alaska's freight hubs, from National Weather Service alerts.

Uses the NWS API (api.weather.gov, no key) and the rules in
site/data/manual/disruption-rules.json, which say which alert types count as freight
disruptions and which hub an alert's area belongs to. The /disruptions/ page shows
alerts in effect right now straight from the NWS in the browser; this script keeps
the history the NWS doesn't:

  * new disruption alerts issued each day (Alaska time), by category and by hub,
    recounted for the last 7 days on every run so a missed day fills itself in
  * a snapshot of the alerts in effect at run time (a fallback for the page)

Writes site/data/disruptions.json:
  days      {date: {"cats": {cat: n}, "hubs": {hub: n}, "all": n}}
  series    issued:all, issued:<cat> (daily counts) and issued7:<...> (7-day totals)
  active    snapshot list of alerts in effect, with hubs and category

Usage:  python3 scripts/fetch_alerts.py
        ALERTS_LOCAL=dir python3 scripts/fetch_alerts.py   # read active.json, recent.json (testing)
"""
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "disruptions.json"
RULES = ROOT / "site" / "data" / "manual" / "disruption-rules.json"
API = "https://api.weather.gov/alerts"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)", "Accept": "application/geo+json"}
AKT = timezone(timedelta(hours=-9))  # Alaska standard time; close enough for daily buckets


def get(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(8 * (attempt + 1))


def pages(url, cap=20):
    feats = []
    for _ in range(cap):
        d = get(url)
        feats += d.get("features") or []
        nxt = (d.get("pagination") or {}).get("next")
        if not nxt or not d.get("features"):
            break
        url = nxt
    return feats


class Rules:
    def __init__(self, r):
        self.cats = [(c["key"], re.compile(c["event"], re.I)) for c in r["categories"]]
        self.ex = re.compile(r.get("exclude") or "$^", re.I)
        self.hubs = [(h["key"], re.compile(h["area"], re.I)) for h in r["hubs"]]

    def classify(self, p):
        ev = p.get("event") or ""
        if self.ex.search(ev):
            return None, []
        cat = next((k for k, rx in self.cats if rx.search(ev)), None)
        if not cat:
            return None, []
        area = p.get("areaDesc") or ""
        return cat, [k for k, rx in self.hubs if rx.search(area)] or ["other"]


def ak_date(s):
    try:
        return datetime.fromisoformat(s.replace("Z", "+00:00")).astimezone(AKT).date().isoformat()
    except Exception:
        return None


def main():
    rules = Rules(json.loads(RULES.read_text()))
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    days = old.get("days", {})
    loc = os.environ.get("ALERTS_LOCAL")
    now = datetime.now(AKT)
    problems = []

    # new alerts over the last 7 days, recounted each run
    try:
        if loc:
            recent = json.loads((Path(loc) / "recent.json").read_text())["features"]
        else:
            start = (now - timedelta(days=7)).replace(hour=0, minute=0, second=0, microsecond=0)
            q = {"area": "AK", "status": "actual", "message_type": "alert", "start": start.isoformat(timespec="seconds"), "limit": "500"}
            recent = pages(API + "?" + urllib.parse.urlencode(q))
        fresh, seen = {}, set()
        for f in recent:
            p = f.get("properties") or {}
            if p.get("messageType") not in (None, "Alert") or p.get("id") in seen:
                continue
            seen.add(p.get("id"))
            cat, hubs = rules.classify(p)
            d = ak_date(p.get("sent") or p.get("effective") or "")
            if not cat or not d:
                continue
            day = fresh.setdefault(d, {"cats": {}, "hubs": {}, "all": 0})
            day["all"] += 1
            day["cats"][cat] = day["cats"].get(cat, 0) + 1
            for h in hubs:
                day["hubs"][h] = day["hubs"].get(h, 0) + 1
        first = (now - timedelta(days=7)).date().isoformat()
        for d in [d for d in days if d >= first]:
            days.pop(d)  # replaced by the recount
        d = (now - timedelta(days=7)).date()
        while d <= now.date():  # days with no alerts are zeros, not gaps
            days.setdefault(d.isoformat(), {"cats": {}, "hubs": {}, "all": 0})
            d += timedelta(days=1)
        days.update(fresh)
        print(f"  alerts: {len(recent)} issued in 7 days, {sum(v['all'] for v in fresh.values())} count as disruptions")
    except Exception as e:
        problems.append(f"recent alerts: {type(e).__name__}: {e}")

    active = old.get("active", {})
    try:
        feats = json.loads((Path(loc) / "active.json").read_text())["features"] if loc else pages(API + "/active?area=AK")
        lst = []
        for f in feats:
            p = f.get("properties") or {}
            cat, hubs = rules.classify(p)
            if cat:
                lst.append({"event": p.get("event"), "cat": cat, "hubs": hubs, "area": p.get("areaDesc"),
                            "ends": p.get("ends") or p.get("expires"), "severity": p.get("severity")})
        active = {"as_of": now.isoformat(timespec="minutes"), "alerts": lst}
        print(f"  alerts: {len(lst)} disruption alerts in effect")
    except Exception as e:
        problems.append(f"active alerts: {type(e).__name__}: {e}")

    ds = sorted(days)
    cats = [c["key"] for c in json.loads(RULES.read_text())["categories"]]
    S = {}

    def put(key, label, vals):
        S[key] = {"label": label, "units": "alerts", "freq": "daily", "kind": "flow", "dates": ds, "values": vals}
        roll = [sum(vals[max(0, i - 6): i + 1]) for i in range(len(vals))]
        S["issued7:" + key.split(":", 1)[1]] = {"label": label + ", 7-day total", "units": "alerts", "freq": "daily", "kind": "level",
                                                 "dates": ds[6:], "values": roll[6:]}
    if ds:
        put("issued:all", "New weather disruption alerts", [days[d]["all"] for d in ds])
        for c in cats:
            put(f"issued:{c}", f"New alerts, {c}", [days[d]["cats"].get(c, 0) for d in ds])
        S["active"] = {"label": "Disruption alerts in effect at the morning check", "units": "alerts", "freq": "daily", "kind": "level",
                       "dates": (old.get("series", {}).get("active", {}).get("dates", []) + [now.date().isoformat()])[-800:],
                       "values": (old.get("series", {}).get("active", {}).get("values", []) + [len(active.get("alerts", []))])[-800:]}
        # one reading per day
        a = S["active"]
        dd = dict(zip(a["dates"], a["values"]))
        a["dates"] = sorted(dd)
        a["values"] = [dd[x] for x in a["dates"]]

    data = {"fetched": now.date().isoformat(), "source": "National Weather Service alerts (api.weather.gov)",
            "first_day": ds[0] if ds else None, "days": days, "series": S, "active": active}
    for p in problems:
        print(f"::warning::alerts {p}")
    if {k: v for k, v in old.items() if k != "fetched"} != {k: v for k, v in data.items() if k != "fetched"}:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        print(f"  wrote {OUT.name}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
