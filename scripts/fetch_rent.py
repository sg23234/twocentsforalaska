"""Alaska Rental Market Survey (Alaska DOLWD and Alaska Housing Finance Corporation).

The survey is taken every March. DOLWD publishes every year since 2010 as one CSV:
rent and vacancy by survey area, unit type (single-family, apartment, all units)
and number of bedrooms.

Writes site/data/rent.json:
  series   yearly series for site/js/ind.js charts:
             apt2:<area>  median adjusted rent, 2-bedroom apartments
             vac2:<area>  March vacancy rate, 2-bedroom apartments
             vacall:<area> March vacancy rate, all units surveyed
  detail   the latest two survey years in full, for the tables on the Rent page:
             detail[year][area][unit_type][bedrooms] = [median adjusted rent,
             vacancy rate, units surveyed]   (unit_type "All" holds bedrooms "All")
  areas    survey areas in the latest year, with their short names

Usage:  python3 scripts/fetch_rent.py
        RENT_LOCAL=file.csv python3 scripts/fetch_rent.py   # read a saved copy (testing)
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "rent.json"
PAGE = "https://live.laborstats.alaska.gov/housing/rentnumbedrms.html"
CSV_URL = "https://live.laborstats.alaska.gov/housing/csv/1/rentnumbedrms.csv"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}

# Short names used on the site; areas not listed keep their survey name.
SHORT = {
    "Municipality of Anchorage": "Anchorage",
    "Matanuska-Susitna Borough": "Mat-Su",
    "Kenai Peninsula Borough": "Kenai Peninsula",
    "Fairbanks North Star Borough": "Fairbanks",
    "City and Borough of Juneau": "Juneau",
    "Ketchikan Gateway Borough": "Ketchikan",
    "Kodiak Island Borough": "Kodiak",
    "City and Borough of Sitka": "Sitka",
    "Bethel Census Area": "Bethel",
    "Valdez-Cordova Census Area": "Valdez-Cordova",
    "Wrangell-Petersburg": "Wrangell-Petersburg",
}


def get(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(8 * (attempt + 1))


def num(x):
    x = (x or "").strip().replace(",", "").replace("$", "").replace("%", "")
    if x in ("", "*", "-", "N/A", "NA", "n/a"):
        return None
    try:
        return float(x)
    except ValueError:
        return None


def short(area):
    if area in SHORT:
        return SHORT[area]
    return re.sub(r"^(Municipality of|City and Borough of)\s+|\s+(Borough|Census Area|Municipality)$", "", area).strip()


def slug(area):
    return re.sub(r"[^a-z0-9]+", "-", short(area).lower()).strip("-")


def unit_key(t):
    t = (t or "").strip().lower()
    if t.startswith("apart"):
        return "Apartment"
    if t.startswith("single"):
        return "Single-Family"
    if t.startswith("all"):
        return "All"
    return None


def br_key(b):
    b = (b or "").strip()
    if b.lower().startswith("all"):
        return "All"
    m = re.match(r"^(\d+)", b)
    return m.group(1) if m else None


def parse(text):
    rows = list(csv.DictReader(io.StringIO(text.lstrip("﻿"))))
    if not rows:
        raise RuntimeError("CSV had no rows")
    need = {"year", "survey_area", "unit_type", "number_bedrooms", "median_adjusted_rent", "vacancy_rate", "units_surveyed"}
    missing = need - set(rows[0])
    if missing:
        raise RuntimeError(f"CSV columns changed; missing {sorted(missing)}")
    out = []
    for r in rows:
        y = num(r["year"])
        u, b = unit_key(r["unit_type"]), br_key(r["number_bedrooms"])
        area = (r["survey_area"] or "").strip()
        if not y or not u or not b or not area:
            continue
        out.append({"year": int(y), "area": area, "unit": u, "br": b,
                    "rent": num(r["median_adjusted_rent"]), "vac": num(r["vacancy_rate"]), "n": num(r["units_surveyed"])})
    if len(out) < 200:
        raise RuntimeError(f"only {len(out)} usable rows")
    return out


def build(recs):
    years = sorted({r["year"] for r in recs})
    latest = years[-1]
    areas = []
    for r in recs:  # survey order of the latest year
        if r["year"] == latest and r["area"] not in areas:
            areas.append(r["area"])

    detail = {}
    for r in recs:
        if r["year"] < latest - 1:
            continue
        cell = detail.setdefault(str(r["year"]), {}).setdefault(r["area"], {}).setdefault(r["unit"], {})
        cell[r["br"]] = [r["rent"], r["vac"], int(r["n"]) if r["n"] is not None else None]

    series = {}

    def add(prefix, label, units, pick):
        for a in areas:
            pts = sorted((r["year"], pick(r)) for r in recs if r["area"] == a and pick(r) is not None)
            pts = [p for p in pts if p[1] is not None]
            if pts:
                series[f"{prefix}:{slug(a)}"] = {"label": f"{label}, {short(a)}", "units": units, "freq": "annual", "kind": "level",
                                                  "dates": [f"{y}-01-01" for y, _ in pts], "values": [v for _, v in pts]}

    add("apt2", "Median adjusted rent, 2-bedroom apartments", "dollars",
        lambda r: r["rent"] if r["unit"] == "Apartment" and r["br"] == "2" else None)
    add("vac2", "March vacancy rate, 2-bedroom apartments", "percent",
        lambda r: r["vac"] if r["unit"] == "Apartment" and r["br"] == "2" else None)
    add("vacall", "March vacancy rate, all units surveyed", "percent",
        lambda r: r["vac"] if r["unit"] == "All" else None)

    return {"fetched": date.today().isoformat(),
            "source": "Alaska Department of Labor and Workforce Development and Alaska Housing Finance Corporation, Alaska Rental Market Survey",
            "url": PAGE, "csv": CSV_URL, "first_year": years[0], "latest_year": latest,
            "areas": [{"name": a, "short": short(a), "slug": slug(a)} for a in areas],
            "detail": detail, "series": series}


def main():
    try:
        p = os.environ.get("RENT_LOCAL")
        text = Path(p).read_text() if p else get(CSV_URL).decode("utf-8", "replace")
        data = build(parse(text))
    except Exception as e:
        print(f"::warning::rent: {type(e).__name__}: {e}")
        sys.exit("rent: nothing fetched; kept the last file")
    a2 = data["series"].get("apt2:anchorage", {})
    print(f"  rent: {data['first_year']}-{data['latest_year']}, {len(data['areas'])} areas, {len(data['series'])} series"
          + (f"; Anchorage 2BR {a2['values'][-1]:,.0f}" if a2 else ""))
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    if {k: v for k, v in old.items() if k != "fetched"} == {k: v for k, v in data.items() if k != "fetched"}:
        print("  rent: no new data")
        return
    OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
    print(f"  wrote {OUT.name}")


if __name__ == "__main__":
    main()
