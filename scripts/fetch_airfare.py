"""Anchorage airfare: BTS average fares (quarterly) and monthly fares from BTS ticket data.

Two sources, both free with no key:

1. BTS TransStats "Average Domestic Airline Itinerary Fares" (transtats.bts.gov/AverageFare/).
   The page with no options shows the latest quarter; ?Year=YYYY shows a calendar year.
   BTS posts a new quarter about three months after it ends (Q2 2026 came out Sept 29, 2026).
   When a new quarter appears, this script stores it and refetches every year since 2010,
   since BTS revises past years and moves the base year of its inflation-adjusted fares.

2. BTS Origin and Destination Survey, DB1C ticket files ("OD40", a 40% ticket sample,
   monthly since July 2025). One zip per month, posted about 2.5 months after the month ends
   and sometimes re-posted with revisions (the release date is in the file name). The BTS page
   that lists them refuses GitHub's runners, so new files are found by checking the public
   download server for each possible release date since the last run. From each
   file this script computes, for the month: the average itinerary fare for trips starting at
   ANC, FAI, JNU and SEA and for all U.S. trips, plus the average fare for nonstop trips from
   Anchorage to Seattle (one-way, or round trip back to Anchorage). These are the site's own
   averages, using the same screens BTS lists for its published averages (fare at least $50,
   fare per mile no more than $3, credible dollar amounts), so they come close to BTS's
   official figures but won't match exactly. BTS's published averages also drop bulk fares,
   which the public DB1C file doesn't flag.

Writes site/data/airfare.json, keeping the keys the airfare page always used
(annual, latest_quarter, next_update) and adding:
  quarters  every BTS quarter seen since automation began, {"2026Q2": {ANC: .., ...}}
  monthly   {"YYYYMM": {"file", "processed", "origins": {code: [fare_sum, passengers]},
                        "anc_sea": {"all"|"rt"|"ow": [fare_sum, passengers]}}}

Usage:  python3 scripts/fetch_airfare.py
        AIRFARE_MAX_FILES=3   ticket files to process per run (default 4; newest first)
        AIRFARE_SKIP_TICKETS=1   only check the quarterly averages
        AIRFARE_LOCAL_HTML=page.html  parse a saved TransStats page instead (testing)
        AIRFARE_LOCAL_ZIP=file.zip:YYYYMM  process a saved ticket zip instead (testing)
"""
import csv
import html
import io
import json
import os
import re
import sys
import tempfile
import time
import urllib.request
import zipfile
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "airfare.json"
AVG_URL = "https://transtats.bts.gov/AverageFare/"
TICKET_PAGE = "https://www.bts.gov/topics/airlines-and-airports/origin-and-destination-survey-data-ticket"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
CODES = ("ANC", "FAI", "JNU", "SEA")
FIRST_YEAR = 2010
FIRST_MONTH = "202507"   # DB1C starts July 2025

# DB1C ticket layout (record description, positions from 1), used when the file has no header row.
POS = {"ORIGIN": 12, "ORIGINCOUNTRY": 13, "AIRPORTGROUPSTRING": 18, "ROUNDTRIP": 20, "PASSENGERS": 28,
       "ITINYIELD": 29, "TOTALAMOUNT": 30, "DOLLARCRED": 32}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get(url, tries=3, timeout=120):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if attempt == tries - 1:
                raise
            log(f"  retry {url}: {e}")
            time.sleep(10 * (attempt + 1))


def num(s):
    s = (s or "").replace(",", "").replace("$", "").strip()
    try:
        return float(s)
    except ValueError:
        return None


# ------------------------------------------------------------------ TransStats averages

def parse_avg_page(page):
    """-> (period, base, {code: (fare, real)}) from a TransStats AverageFare page.
    period is 'Q2 2026' for a quarter page or '2025' for a year page."""
    m = re.search(r"By Origin City for\s+((?:Q[1-4]\s+)?\d{4})", page)
    if not m:
        raise ValueError("no 'By Origin City for ...' heading on the page")
    period = " ".join(m.group(1).split())
    b = re.search(r"Base (?:Quarter|Year):\s*([^)<]+)\)", page)
    base = b.group(1).strip() if b else ""
    rows = {}
    for tr in re.findall(r"<tr[^>]*>(.*?)</tr>", page, re.S | re.I):
        cells = [html.unescape(re.sub(r"<[^>]+>", "", c)).strip()
                 for c in re.findall(r"<td[^>]*>(.*?)</td>", tr, re.S | re.I)]
        if len(cells) >= 6 and cells[1] in CODES:
            rows[cells[1]] = (num(cells[4]), num(cells[5]))
        elif len(cells) >= 3 and cells[0].startswith("National Average"):
            rows["US"] = (num(cells[1]), num(cells[2]))
    missing = [k for k in CODES + ("US",) if k not in rows or rows[k][0] is None]
    if missing:
        raise ValueError(f"{period}: no fare for {missing}")
    return period, base, rows


def quarter_date(period):
    q, y = period.split()
    return f"{y}-{3 * (int(q[1]) - 1) + 1:02d}-01"


def next_update(period):
    """Rough date of the next quarterly release: about 100 days after the next quarter ends."""
    q, y = int(period.split()[0][1]), int(period.split()[1])
    nq, ny = (1, y + 1) if q == 4 else (q + 1, y)
    end = date(ny, 3 * nq, 1) + timedelta(days=31)
    end = end.replace(day=1) - timedelta(days=1)
    rel = end + timedelta(days=100)
    part = "early" if rel.day <= 10 else "mid" if rel.day <= 20 else "late"
    return f"Q{nq} {ny}, about {part} {rel:%B %Y}"


def update_averages(d):
    """Check TransStats for a new quarter. Returns True if anything changed."""
    local = os.environ.get("AIRFARE_LOCAL_HTML")
    page = Path(local).read_text() if local else get(AVG_URL).decode("utf-8", "replace")
    period, qbase, rows = parse_avg_page(page)
    if not period.startswith("Q"):
        raise ValueError(f"expected the latest quarter on the default page, got {period!r}")
    log(f"TransStats latest quarter: {period} (ANC ${rows['ANC'][0]:.2f}, U.S. ${rows['US'][0]:.2f})")
    old = d.get("latest_quarter") or {}
    fares = {k: rows[k][0] for k in CODES + ("US",)}
    key = period.split()[1] + period.split()[0]          # '2026Q2'
    d.setdefault("quarters", {})[key] = fares
    if old.get("period") == period and old.get("fares") == fares and not os.environ.get("AIRFARE_FULL"):
        log("  no new quarter")
        return False
    d["latest_quarter"] = dict(period=period, date=quarter_date(period), fares=fares)
    d["next_update"] = next_update(period)
    if local:
        return True

    # A new release: refetch every complete calendar year (BTS revises and rebases them).
    q, y = int(period.split()[0][1]), int(period.split()[1])
    last_full = y if q == 4 else y - 1
    years, nominal, real, base = [], {k: [] for k in CODES + ("US",)}, {k: [] for k in CODES + ("US",)}, ""
    for yr in range(FIRST_YEAR, last_full + 1):
        p, b, r = parse_avg_page(get(f"{AVG_URL}?Year={yr}").decode("utf-8", "replace"))
        if p != str(yr):
            raise ValueError(f"asked for {yr}, page shows {p!r}")
        years.append(yr)
        base = base or b
        for k in nominal:
            nominal[k].append(r[k][0])
            real[k].append(r[k][1])
        time.sleep(1)
    a = d.setdefault("annual", {})
    a.update(years=years, nominal=nominal, real=real, real_base=base or a.get("real_base", ""))
    log(f"  annual {years[0]}–{years[-1]} refreshed, inflation base {base}")
    return True


# ------------------------------------------------------------------ DB1C ticket files

BLOB = "https://ostrapeispubdownloadprod.blob.core.windows.net/ostrapeis-pub-download-prod/ond40/products/db1c_public/"
# Files listed on the BTS ticket page as of Dec 2026. www.bts.gov answers GitHub's runners with
# HTTP 403, so the script starts from this list (plus files it already processed) and finds
# newer files by asking BTS's public download server about each possible release date.
KNOWN = {"202507": "18SEP2026", "202508": "21SEP2026", "202509": "21SEP2026", "202510": "21SEP2026",
         "202511": "22SEP2026", "202512": "22SEP2026", "202601": "01JUN2026", "202602": "02JUN2026",
         "202603": "02JUL2026", "202604": "15JUL2026", "202605": "20AUG2026", "202606": "16SEP2026",
         "202607": "15OCT2026", "202608": "17NOV2026"}


def ticket_name(ym, rel):
    return f"DB1C.TICKET.{ym}.{rel}.zip"


def rel_date(name):
    m = re.search(r"\.(\d{2}[A-Z]{3}\d{4})\.zip$", name or "")
    return datetime.strptime(m.group(1).title(), "%d%b%Y").date() if m else None


def exists(url):
    try:
        with urllib.request.urlopen(urllib.request.Request(url, headers=UA, method="HEAD"), timeout=30) as r:
            return r.status == 200
    except Exception:
        return False


def months_through(today):
    out, k = [], FIRST_MONTH
    while k <= f"{today.year}{today.month:02d}":
        out.append(k)
        k = f"{int(k[:4]) + (k[4:] == '12')}{int(k[4:]) % 12 + 1:02d}"
    return out


def probe_releases(files, today=None, since=None):
    """For each month, ask the download server for a file released on each day after the newest
    one known (or, for a month with none, from about five weeks after the month) through today.
    since: dates up to this day were already checked by an earlier run."""
    from concurrent.futures import ThreadPoolExecutor
    today = today or date.today()
    jobs = []
    for ym in months_through(today):
        dd = (rel_date(files[ym][0]) + timedelta(days=1)) if ym in files else \
            date(int(ym[:4]), int(ym[4:]), 28) + timedelta(days=35)
        if since:
            dd = max(dd, since + timedelta(days=1))
        while dd <= today:
            jobs.append((ym, dd))
            dd += timedelta(days=1)
    log(f"  checking {len(jobs):,} possible new file names on the download server")
    found = {}
    with ThreadPoolExecutor(8) as ex:
        hits = ex.map(lambda j: (j, exists(BLOB + ticket_name(j[0], j[1].strftime("%d%b%Y").upper()))), jobs)
        for (ym, dd), ok in hits:
            if ok and (ym not in found or dd > found[ym]):
                found[ym] = dd
    for ym, dd in sorted(found.items()):
        name = ticket_name(ym, dd.strftime("%d%b%Y").upper())
        log(f"  new file: {name}")
        files[ym] = (name, BLOB + name)
    return files


def ticket_files(mo, today=None, since=None):
    """{'YYYYMM': (file_name, url)}: the known list, newer files already processed, and any
    newer files found on the download server."""
    files = {ym: (ticket_name(ym, rel), BLOB + ticket_name(ym, rel)) for ym, rel in KNOWN.items()}
    for ym, v in mo.items():
        n = v.get("file") or ""
        if n.startswith("DB1C.TICKET.") and (rel_date(n) or date.min) > (rel_date(files.get(ym, ("",))[0]) or date.min):
            files[ym] = (n, BLOB + n)
    return probe_releases(files, today, since)


def crunch(fh):
    """Aggregate one DB1C ticket CSV (text stream). Returns the month's sums."""
    rdr = csv.reader(fh)
    first = next(rdr)
    hdr = [c.strip().upper() for c in first]
    if "ORIGIN" in hdr and "TOTALAMOUNT" in hdr:
        idx = {k: hdr.index(k) for k in POS}
        pending = []
    else:
        idx = {k: v - 1 for k, v in POS.items()}
        pending = [first]
    io_, ia, irt, ip, iy, it, ic, ico = (idx["ORIGIN"], idx["AIRPORTGROUPSTRING"], idx["ROUNDTRIP"], idx["PASSENGERS"],
                                         idx["ITINYIELD"], idx["TOTALAMOUNT"], idx["DOLLARCRED"], idx["ORIGINCOUNTRY"])
    need = max(idx.values())
    origins = {k: [0.0, 0] for k in CODES + ("US",)}
    route = {k: [0.0, 0] for k in ("all", "rt", "ow")}
    seen = kept = 0
    cred = {}
    split = re.compile(r"[^A-Z0-9]+")

    def rows():
        yield from pending
        yield from rdr

    for r in rows():
        if len(r) <= need:
            continue
        seen += 1
        c = r[ic].strip()
        cred[c] = cred.get(c, 0) + 1
        fare = num(r[it])
        if fare is None or fare < 50 or c == "0":
            continue
        y = num(r[iy])
        if y is not None and y > 3:
            continue
        if r[ico].strip() not in ("", "US"):
            continue
        pax = int(num(r[ip]) or 1)
        kept += 1
        o = r[io_].strip()
        origins["US"][0] += fare * pax
        origins["US"][1] += pax
        if o in origins:
            origins[o][0] += fare * pax
            origins[o][1] += pax
            if o == "ANC":
                path = [a for a in split.split(r[ia].upper()) if a]
                if path in (["ANC", "SEA"], ["ANC", "SEA", "ANC"]):
                    rt = "rt" if len(path) == 3 or r[irt].strip() == "1" else "ow"
                    for k in ("all", rt):
                        route[k][0] += fare * pax
                        route[k][1] += pax
    log(f"    {seen:,} tickets read, {kept:,} kept; credibility codes {dict(sorted(cred.items())[:6])}")
    if not kept or origins["ANC"][1] == 0:
        raise ValueError("no usable tickets (check the file layout)")
    return dict(origins={k: [round(s, 2), n] for k, (s, n) in origins.items()},
                anc_sea={k: [round(s, 2), n] for k, (s, n) in route.items()}, tickets=seen)


def process_zip(path):
    with zipfile.ZipFile(path) as z:
        names = [n for n in z.namelist() if not n.endswith("/")]
        name = max(names, key=lambda n: z.getinfo(n).file_size)
        log(f"    {name}: {z.getinfo(name).file_size / 1e6:,.0f} MB unzipped")
        with z.open(name) as raw:
            return crunch(io.TextIOWrapper(raw, encoding="utf-8", errors="replace", newline=""))


def download(url, dest):
    for attempt in range(3):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=300) as r, open(dest, "wb") as f:
                while True:
                    b = r.read(1 << 20)
                    if not b:
                        break
                    f.write(b)
            return
        except Exception as e:
            if attempt == 2:
                raise
            log(f"  retry download: {e}")
            time.sleep(20 * (attempt + 1))


def update_monthly(d):
    mo = d.setdefault("monthly", {})
    local = os.environ.get("AIRFARE_LOCAL_ZIP")
    if local:
        path, ym = local.rsplit(":", 1)
        mo[ym] = dict(file=Path(path).name, processed=date.today().isoformat(), **process_zip(path))
        return True
    since = d.get("ticket_probe_through")
    files = ticket_files(mo, since=date.fromisoformat(since) if since else None)
    d["ticket_probe_through"] = (date.today() - timedelta(days=1)).isoformat()   # today's may still be posting
    log(f"DB1C ticket files listed: {', '.join(sorted(files)) or 'none'}")
    if not files:
        raise ValueError("no DB1C ticket files known")
    todo = [ym for ym in sorted(files, reverse=True) if (mo.get(ym) or {}).get("file") != files[ym][0]]
    cap = int(os.environ.get("AIRFARE_MAX_FILES", "4"))
    if not todo:
        log("  all months up to date")
        return False
    changed = False
    with tempfile.TemporaryDirectory() as tmp:
        for ym in todo[:cap]:
            name, url = files[ym]
            log(f"  {ym}: {name}")
            dest = Path(tmp) / name
            t0 = time.time()
            download(url, dest)
            log(f"    downloaded {dest.stat().st_size / 1e6:,.0f} MB in {time.time() - t0:.0f}s")
            mo[ym] = dict(file=name, processed=date.today().isoformat(), **process_zip(dest))
            a = mo[ym]["origins"]["ANC"]
            s = mo[ym]["anc_sea"]["all"]
            log(f"    ANC ${a[0] / a[1]:.2f} ({a[1]:,} tickets); ANC–SEA nonstop ${s[0] / max(s[1], 1):.2f} ({s[1]:,})")
            dest.unlink()
            changed = True
            save(d)   # keep progress if a later file fails
    if len(todo) > cap:
        log(f"  {len(todo) - cap} more month(s) left for the next run")
    return changed


# ------------------------------------------------------------------ main

def save(d):
    d["monthly"] = dict(sorted((d.get("monthly") or {}).items()))
    d["quarters"] = dict(sorted((d.get("quarters") or {}).items()))
    OUT.write_text(json.dumps(d, indent=1) + "\n")


def main():
    d = json.loads(OUT.read_text()) if OUT.exists() else {}
    errors, changed = [], False
    try:
        changed |= update_averages(d)
    except Exception as e:
        errors.append(f"TransStats averages: {e}")
    if not os.environ.get("AIRFARE_SKIP_TICKETS"):
        try:
            changed |= update_monthly(d)
        except Exception as e:
            errors.append(f"DB1C ticket files: {e}")
    if changed:   # only touch the file when the data moved, so quiet weeks commit nothing
        d["fetched"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ")
        save(d)
    for e in errors:
        log("ERROR", e)
    sys.exit(1 if errors else 0)


if __name__ == "__main__":
    main()
