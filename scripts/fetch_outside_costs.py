"""Inputs for the out-of-state areas on the Young-worker cost of living page.

The page compares five Alaska areas with the five counties outside Alaska that the most
Alaskans move to. The out-of-state areas are listed under "outside" in
site/data/manual/young-worker.json. For them this script fetches the same measures the
Alaska areas use, from national sources:

  migration  IRS SOI county-to-county outflow files: people (exemptions, n2) moving from an
             Alaska borough to each county outside Alaska, for the latest five years. This is
             how the five areas were chosen; the page notes if the ranking changes.
  rent       Census ACS 5-year, table B25031: median gross rent (rent plus utilities) for
             one-bedroom units, for all ten areas. Alaska's own rental survey has no national
             equivalent, and it runs well above the ACS in Alaska (it surveys current market
             rents; the ACS asks every renter, including long-time tenants), so the ten-area
             comparison uses the ACS for every area. 5-year because Juneau is too small for
             the 1-year estimates.
  wages      BLS QCEW average weekly wage for the county, all ownerships, for the same year as
             data/qcew.json (which holds the Alaska boroughs).
  fares      BTS average domestic itinerary fare by origin airport for the same year as
             data/airfare.json (which holds ANC, FAI, JNU and SEA).

Childcare has no national source that matches Alaska's survey; it is kept by hand in the
manual file, from each state's own market rate survey.

Writes site/data/outside-costs.json. Each part is kept from the last run if its fetch fails.

Usage:  CENSUS_API_KEY=... python3 scripts/fetch_outside_costs.py
"""
import csv
import html
import io
import json
import os
import re
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import date
from pathlib import Path

DATA = Path(__file__).resolve().parent.parent / "site" / "data"
OUT = DATA / "outside-costs.json"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
IRS = "https://www.irs.gov/pub/irs-soi/countyoutflow{a:02d}{b:02d}.csv"
ACS = "https://api.census.gov/data/{y}/acs/acs5"
QCEW = "https://data.bls.gov/cew/data/api/{y}/a/area/{fips}.csv"
FARES = "https://transtats.bts.gov/AverageFare/?Year={y}"


def log(*a):
    print(*a, flush=True)


def get(url, tries=3, timeout=120):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404 or attempt == tries - 1:
                raise
        except Exception:
            if attempt == tries - 1:
                raise
        time.sleep(6 * (attempt + 1))


def num(x):
    try:
        return float(str(x).replace(",", "").replace("$", "").strip())
    except (TypeError, ValueError):
        return None


def migration(years=5):
    """People moving from Alaska to each county outside Alaska, latest `years` IRS files."""
    this = date.today().year
    files = []
    for start in range(this - 1, this - 12, -1):
        if len(files) == years:
            break
        try:
            files.append((start, get(IRS.format(a=start % 100, b=(start + 1) % 100))))
        except Exception as e:
            log(f"  IRS {start}-{start + 1}: {e}")
    if not files:
        raise RuntimeError("no IRS county outflow files")
    files.sort()
    flows = {}
    for start, text in files:
        for r in csv.DictReader(io.StringIO(text)):
            r = {k.strip(): (v or "").strip() for k, v in r.items() if k}
            if int(r["y1_statefips"]) != 2 or r["y1_countyfips"] == "000":
                continue
            s2, c2 = int(r["y2_statefips"]), r["y2_countyfips"]
            if s2 == 2 or s2 > 56 or c2 == "000":    # in-state, foreign or summary rows
                continue
            fips = f"{s2:02d}{int(c2):03d}"
            f = flows.setdefault(fips, {"name": f"{r['y2_countyname']}, {r['y2_state']}", "people": {}})
            y = f"{start}-{start + 1}"
            f["people"][y] = f["people"].get(y, 0) + int(num(r["n2"]) or 0)
    for f in flows.values():
        f["total"] = sum(f["people"].values())
    top = sorted(flows.items(), key=lambda kv: -kv[1]["total"])[:15]
    yrs = [f"{s}-{s + 1}" for s, _ in files]
    log(f"  IRS {yrs[0]} to {yrs[-1]}: top destination {top[0][1]['name']} ({top[0][1]['total']:,} people)")
    return {"years": yrs, "top": [{"fips": k, **v} for k, v in top]}


def rent(fips_list, key):
    """ACS 5-year median gross rent, one bedroom (B25031_004), latest year published."""
    by_state = {}
    for f in fips_list:
        by_state.setdefault(f[:2], []).append(f[2:])
    for y in range(date.today().year - 1, date.today().year - 4, -1):
        out = {}
        try:
            for st, cos in by_state.items():
                q = {"get": "NAME,B25031_004E,B25031_004M", "for": "county:" + ",".join(cos), "in": f"state:{st}", "key": key}
                rows = json.loads(get(ACS.format(y=y) + "?" + urllib.parse.urlencode(q, safe=",:")))
                h = rows[0]
                for r in rows[1:]:
                    d = dict(zip(h, r))
                    est = num(d["B25031_004E"])
                    out[d["state"] + d["county"]] = {"name": d["NAME"], "rent": est if est and est > 0 else None,
                                                     "moe": num(d["B25031_004M"])}
        except urllib.error.HTTPError as e:
            if e.code in (400, 404):
                continue
            raise
        log(f"  ACS 5-year {y}: one-bedroom rent for {sum(1 for v in out.values() if v['rent'])} of {len(fips_list)} areas")
        return {"year": y, "areas": out}
    raise RuntimeError("no ACS 5-year year found")


def wages(fips_list, year):
    out = {}
    for f in fips_list:
        rows = list(csv.DictReader(io.StringIO(get(QCEW.format(y=year, fips=f)))))
        r = next((r for r in rows if r["own_code"] == "0" and r["agglvl_code"] == "70"), None)
        if r and r.get("disclosure_code", "") != "N":
            out[f] = {"wage": num(r["annual_avg_wkly_wage"]), "jobs": num(r["annual_avg_emplvl"])}
        time.sleep(1)
    log(f"  QCEW {year}: weekly wage for {len(out)} of {len(fips_list)} counties")
    return {"year": year, "counties": out}


def fares(codes, year):
    page = get(FARES.format(y=year))
    if not re.search(rf"By Origin City for\s+{year}", page):
        raise ValueError(f"TransStats page isn't for {year}")
    out = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip() for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(cells) >= 6 and cells[1] in codes:
            out[cells[1]] = num(cells[4])
    log(f"  BTS {year}: fares for {sorted(out)}")
    return {"year": year, "airports": out}


def main():
    m = json.loads((DATA / "manual" / "young-worker.json").read_text())
    outside = m.get("outside") or []
    home = [a["fips"] for a in m.get("areas") or []]
    fips = [a["fips"] for a in outside]
    codes = sorted({a["airport"] for a in outside})
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    d = {"_about": "Inputs for the out-of-state areas on the Young-worker cost of living page, kept up to date by "
                   "scripts/fetch_outside_costs.py. See that script for sources.", **{k: v for k, v in old.items() if k != "_about"}}
    failed = []

    def part(name, fn):
        try:
            d[name] = fn()
        except Exception as e:
            failed.append(name)
            log(f"  {name}: failed ({e}); keeping the last copy")

    part("migration", migration)
    key = os.environ.get("CENSUS_API_KEY")
    if key:
        part("rent", lambda: rent(fips + home, key))
    else:
        log("  rent: CENSUS_API_KEY not set; keeping the last copy")
    qy = (json.loads((DATA / "qcew.json").read_text()).get("annual") or {}).get("year")
    if qy:
        part("wages", lambda: wages(fips, qy))
    ay = ((json.loads((DATA / "airfare.json").read_text()).get("annual") or {}).get("years") or [None])[-1]
    if ay:
        part("fares", lambda: fares(codes, ay))
    d["fetched"] = date.today().isoformat()
    OUT.write_text(json.dumps(d, indent=1) + "\n")
    log(f"wrote {OUT.relative_to(DATA.parent.parent)}")
    if failed:
        sys.exit(1)


if __name__ == "__main__":
    main()
