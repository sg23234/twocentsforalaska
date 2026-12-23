"""New housing units by borough and census area (Alaska Housing Unit Survey).

DOLWD's Research and Analysis Section runs the Alaska Housing Unit Survey for the Alaska
Housing Finance Corporation. It counts units permitted where local governments issue building
permits and units built where they don't, so it covers places that don't issue
permits (most of the Mat-Su and rural Alaska), which the Census permit series misses.

DOLWD posts one HTML page per year, 2009 on:
    https://live.laborstats.alaska.gov/housing/{year}/new.html
Each page has one table per borough or census area (the area name is in the top-left
header cell with the year), with a row per community plus "Balance of Borough". Columns
are four groups (Total New Units, Single-Family, Multi-Family, Mobile Home), each with
Q1-Q4 and YR. Only the YR columns are used: many areas report the whole year in Q4.

This script reads every year page that exists, so a new year shows up on its own once
DOLWD posts it (a page that is up but still blank counts as not posted). Until then the
site can show a year typed into data/manual/new-housing.json. Writes site/data/new-housing-units.json:
    years      ["2009", ...]
    areas      {area name: {"total": [...], "sf": [...], "mf": [...], "mh": [...]}}  (by year;
               null where the area didn't exist that year, e.g. after a census area split)
    state      {"total": [...], "sf": [...], "mf": [...], "mh": [...]}  sum of the areas
    state_reported  statewide totals as printed on each page, when the page has them
    places     {year: {area: [[place, total, sf, mf, mh], ...]}}  latest year only

Usage:  python3 scripts/fetch_new_units.py
        NEWUNITS_LOCAL=dir python3 scripts/fetch_new_units.py   # read saved {year}.html files
"""
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date
from html.parser import HTMLParser
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "new-housing-units.json"
URL = "https://live.laborstats.alaska.gov/housing/{year}/new.html"
FIRST = 2009
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
GROUPS = ("total", "sf", "mf", "mh")


class Tables(HTMLParser):
    """Collects every <table> as a list of rows; each row a list of cell texts, with colspans expanded."""

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.tables, self._stack = [], []

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag == "table":
            self._stack.append({"rows": [], "row": None, "cell": None, "span": 1})
        elif not self._stack:
            return
        elif tag == "tr":
            self._stack[-1]["row"] = []
        elif tag in ("td", "th"):
            t = self._stack[-1]
            if t["row"] is None:
                t["row"] = []
            t["cell"] = []
            try:
                t["span"] = max(1, int(a.get("colspan") or 1))
            except ValueError:
                t["span"] = 1
        elif tag == "br" and self._stack[-1]["cell"] is not None:
            self._stack[-1]["cell"].append(" ")

    def handle_endtag(self, tag):
        if not self._stack:
            return
        t = self._stack[-1]
        if tag in ("td", "th") and t["cell"] is not None:
            txt = re.sub(r"\s+", " ", "".join(t["cell"])).strip()
            t["row"].extend([txt] * t["span"])
            t["cell"] = None
        elif tag == "tr" and t["row"] is not None:
            t["rows"].append(t["row"])
            t["row"] = None
        elif tag == "table":
            self.tables.append(self._stack.pop()["rows"])

    def handle_data(self, data):
        if self._stack and self._stack[-1]["cell"] is not None:
            self._stack[-1]["cell"].append(data)


def get(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read().decode("utf-8", "replace")
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if attempt == tries - 1:
                raise
        except Exception:
            if attempt == tries - 1:
                raise
        time.sleep(8 * (attempt + 1))


def num(x):
    x = (x or "").strip().replace(",", "")
    if x in ("", "-", "--", "*", "N/A", "NA"):
        return 0
    return int(float(x)) if re.fullmatch(r"-?\d+(\.\d+)?", x) else None


def area_name(rows, year):
    """The area name sits in the table's top-left header cell, beside the year."""
    for r in rows[:3]:
        for c in r[:1]:
            name = re.sub(r"\b(19|20)\d\d\b", " ", c)
            name = re.sub(r"\s+", " ", name).strip(" :-–")
            if name and not re.fullmatch(r"(Q[1-4]|YR|Total.*New Units|Single.Family\*?|Multi.Family\*?|Mobile Homes?)", name, re.I):
                return name
    return None


def parse_page(html, year):
    p = Tables()
    p.feed(html)
    areas, reported, places = {}, None, {}
    for rows in p.tables:
        name = area_name(rows, year)
        if not name:
            continue
        sums, plist = [0, 0, 0, 0], []
        for r in rows:
            if len(r) < 21 or not r[0]:
                continue
            vals = [num(c) for c in r[-20:]]
            if any(v is None for v in vals) or num(r[0]) is not None:
                continue           # a header row, or not a data row
            yr = [vals[4], vals[9], vals[14], vals[19]]
            label = r[0]
            if re.match(r"(?i)(borough |census area )?totals?\b", label) and not re.search(r"(?i)statewide|alaska", name):
                continue           # an area subtotal row would double count its places
            plist.append([label] + yr)
            sums = [a + b for a, b in zip(sums, yr)]
        if not plist:
            continue
        if re.search(r"(?i)\btotals?\b|statewide|^alaska$", name):
            reported = dict(zip(GROUPS, plist[-1][1:] if len(plist) == 1 else sums))
            continue
        areas[name] = dict(zip(GROUPS, sums))
        places[name] = plist
    return areas, reported, places


def check(year, areas, reported):
    bad = [a for a, v in areas.items() if v["total"] != v["sf"] + v["mf"] + v["mh"]]
    if len(bad) > len(areas) / 2:
        raise SystemExit(f"{year}: total isn't single-family + multifamily + mobile homes in most areas; the table layout may have changed")
    for a in bad:
        print(f"  note {year}: {a} total {areas[a]['total']} vs parts {areas[a]['sf'] + areas[a]['mf'] + areas[a]['mh']}")
    tot = sum(v["total"] for v in areas.values())
    if reported and abs(reported["total"] - tot) > max(3, reported["total"] * 0.005):
        raise SystemExit(f"{year}: areas add to {tot}, but the page's statewide total is {reported['total']}; the table layout may have changed")
    if reported and reported["total"] != tot:
        print(f"  note {year}: areas add to {tot}, page total says {reported['total']}")


def main():
    local = os.environ.get("NEWUNITS_LOCAL")
    data = {}
    y = FIRST
    while y <= date.today().year:
        if local:
            f = Path(local) / f"{y}.html"
            html = f.read_text() if f.exists() else None
        else:
            html = get(URL.format(year=y))
        if html is None:
            print(f"{y}: no page yet")
            if y < date.today().year - 1:
                raise SystemExit(f"{y}: page missing; DOLWD may have moved the new housing pages")
            break
        areas, reported, places = parse_page(html, y)
        if not areas and data and y >= date.today().year - 2:
            # DOLWD puts the page up with headers and blank cells before the numbers are in it
            print(f"{y}: page is up but has no numbers yet")
            break
        if len(areas) < 20:
            raise SystemExit(f"{y}: found only {len(areas)} area tables; the page layout may have changed")
        check(y, areas, reported)
        data[str(y)] = (areas, reported, places)
        print(f"{y}: {len(areas)} areas, {sum(v['total'] for v in areas.values())} new units")
        y += 1
    if not data:
        raise SystemExit("no years read")
    years = sorted(data)
    names = sorted({a for yy in years for a in data[yy][0]})
    out = {
        "source": "Alaska DOLWD, Research and Analysis Section, Alaska Housing Unit Survey (for AHFC)",
        "url": "https://live.laborstats.alaska.gov/housing/new.html",
        "fetched": date.today().isoformat(),
        "years": years,
        "areas": {a: {g: [data[yy][0][a][g] if a in data[yy][0] else None for yy in years] for g in GROUPS} for a in names},
        "state": {g: [sum(v[g] for v in data[yy][0].values()) for yy in years] for g in GROUPS},
        "state_reported": {yy: data[yy][1] for yy in years if data[yy][1]},
        "places": {years[-1]: data[years[-1]][2]},
    }
    OUT.write_text(json.dumps(out, indent=1) + "\n")
    print(f"wrote {OUT.relative_to(OUT.parent.parent.parent)}: {years[0]}-{years[-1]}, {len(names)} areas")


if __name__ == "__main__":
    main()
