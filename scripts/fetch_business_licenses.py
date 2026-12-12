"""New business licenses: Alaska DCCED's business license database download.

DCCED's Division of Corporations, Business and Professional Licensing (CBPL) publishes two
free CSV downloads, regenerated from its license database (no key):

  BusinessLicenseDownload.csv  every active license: number, status, IssueDate, RenewDate,
                               ExpireDate, physical and mailing address
  NaicsDownload.csv            one row per line of business (NAICS code) on an active license

The download holds only licenses that are active now, so a license that has closed or lapsed
drops out. A month's count of new licenses (licenses whose IssueDate falls in that month) is
therefore most complete just after the month ends and drifts down slowly afterwards. This
script updates each month's count on every run until 31 days after the month ends, then
freezes it ("final"). Months that were already older than that when automation began are counted
from the first download and flagged "late": they miss licenses that have since closed (about
5% of FY2026's new licenses were gone by December 2026).

The annual report (new, renewed and active licenses by state fiscal year) is a PDF published
each summer or fall; those counts stay hand-kept in 'annual'. This script looks for the next
report on DCCED's reports page and prints a GitHub warning when it appears.

Writes site/data/business-licenses.json, keeping 'annual' and the fee-waiver keys and adding:
  monthly   {"YYYY-MM": {"new": n, "counted": "YYYY-MM-DD", "final": true?, "late": true?}}
  snapshot  {"date", "active", "active_ak", "fy", "fy_new_to_date", "month_to_date"}
  lines_of_business  rebuilt from NaicsDownload on every run

Usage:  python3 scripts/fetch_business_licenses.py
        BL_LOCAL_LICENSES=file.csv BL_LOCAL_NAICS=file.csv   use saved downloads (testing)
        BL_TODAY=YYYY-MM-DD   pretend today is this date (testing)
"""
import csv
import io
import json
import os
import re
import sys
import time
import urllib.request
from calendar import monthrange
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "business-licenses.json"
BASE = "https://www.commerce.alaska.gov/cbp/main/dbDownload/"
REPORTS = "https://www.commerce.alaska.gov/web/cbpl/DivisionReports"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
FIRST_MONTH = "2025-07"   # start of FY2026; earlier months are too far gone in the active-only file
SETTLE_DAYS = 31          # keep updating a month's count until this many days after it ends


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get(url, tries=3, timeout=300):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if attempt == tries - 1:
                raise
            log(f"  retry {url}: {e}")
            time.sleep(15 * (attempt + 1))


def rows(local_env, name):
    p = os.environ.get(local_env)
    raw = Path(p).read_bytes() if p else get(BASE + name)
    return csv.DictReader(io.StringIO(raw.decode("utf-8-sig", "replace")))


def mdy(s):
    try:
        m, d, y = (int(x) for x in (s or "").strip().split("/"))
        return date(y, m, d)
    except ValueError:
        return None


def fy_of(d):
    return d.year + 1 if d.month >= 7 else d.year


def month_end(key):
    y, m = int(key[:4]), int(key[5:])
    return date(y, m, monthrange(y, m)[1])


def sector_label(lob):
    """'53 - Real Estate, Rental and Leasing' -> 'Real estate, rental and leasing'."""
    s = re.sub(r"^[\d\-]+\s*-\s*", "", lob or "").strip()
    s = re.sub(r"\s*\(.*?\)", "", s)
    return s[:1].upper() + s[1:].lower() if s else "Not given"


def dump(o, ind=0):
    """JSON with one key per line but lists of numbers, strings and table rows kept on one line."""
    sp = " " * (ind + 1)
    if isinstance(o, dict):
        if not o:
            return "{}"
        return "{\n" + ",\n".join(f"{sp}{json.dumps(k)}: {dump(v, ind + 1)}" for k, v in o.items()) + "\n" + " " * ind + "}"
    if isinstance(o, list) and o and all(isinstance(x, list) for x in o):
        return "[\n" + ",\n".join(sp + json.dumps(x, ensure_ascii=False) for x in o) + "\n" + " " * ind + "]"
    return json.dumps(o, ensure_ascii=False)


def check_report(d):
    """Warn when DCCED posts the annual report for the fiscal year after the last one stored."""
    fy = (d.get("annual") or {}).get("fy") or []
    if not fy:
        return
    nxt = int(fy[-1][2:]) + 1
    try:
        page = get(REPORTS, timeout=60).decode("utf-8", "replace")
    except Exception as e:
        log(f"  reports page check failed: {e}")
        return
    pat = re.compile(r'href="([^"]*(?:FY%d|FY%02d|%d)[^"]*\.pdf)"' % (nxt, nxt % 100, nxt), re.I)
    hit = next((h for h in pat.findall(page) if re.search(r"BL|business", h, re.I)), None)
    if hit:
        url = hit if hit.startswith("http") else "https://www.commerce.alaska.gov" + ("" if hit.startswith("/") else "/") + hit
        d["new_report"] = {"fy": f"FY{nxt}", "url": url}
        print(f"::warning title=Business license report::DCCED posted the FY{nxt} business license annual report ({url}). "
              f"Add FY{nxt} to 'annual' in site/data/business-licenses.json.")


def main():
    today = date.fromisoformat(os.environ["BL_TODAY"]) if os.environ.get("BL_TODAY") else datetime.now(timezone.utc).date()
    if OUT.exists():
        d = json.loads(OUT.read_text())
    else:
        d = json.loads((ROOT / "site" / "data" / "manual" / "business-licenses.json").read_text())

    issued, active, active_ak = Counter(), 0, 0
    for r in rows("BL_LOCAL_LICENSES", "BusinessLicenseDownload"):
        if (r.get("Status") or "").strip().lower() != "active":
            continue
        active += 1
        if (r.get("PhysicalState") or "").strip().upper() == "AK":
            active_ak += 1
        dt = mdy(r.get("IssueDate"))
        if dt and dt <= today:
            issued[f"{dt.year}-{dt.month:02d}"] += 1
    if active < 50_000:
        raise SystemExit(f"only {active} active licenses in the download; not updating")

    cur = f"{today.year}-{today.month:02d}"
    monthly = d.get("monthly") or {}
    for key in sorted(k for k in issued if FIRST_MONTH <= k < cur):
        old = monthly.get(key)
        if old and old.get("final"):
            continue   # frozen once the settling window has passed
        rec = {"new": issued[key], "counted": today.isoformat()}
        if today > month_end(key) + timedelta(days=SETTLE_DAYS):
            rec["final"] = True
            if not old:
                rec["late"] = True   # first seen after the window: undercounts closed licenses
        monthly[key] = rec
    d["monthly"] = dict(sorted(monthly.items()))

    fy = fy_of(today)
    fy_start = f"{fy - 1}-07"
    d["snapshot"] = {
        "date": today.isoformat(),
        "active": active,
        "active_ak": active_ak,
        "fy": f"FY{fy}",
        "fy_new_to_date": sum(v for k, v in issued.items() if fy_start <= k <= cur),
        "month_to_date": issued.get(cur, 0),
    }

    lob, entries = Counter(), 0
    for r in rows("BL_LOCAL_NAICS", "NaicsDownload"):
        entries += 1
        lob[sector_label(r.get("Lob"))] += 1
    if entries > 10_000:
        d["lines_of_business"] = {
            "as_of": today.strftime("%b %Y"),
            "label": "Lines of business on active Alaska business licenses, top five",
            "total_entries": entries,
            "note": "Covers all active licenses, not only new ones. A license can list up to ten lines of business (NAICS codes), so entries outnumber licenses.",
            "rows": [[k, v] for k, v in lob.most_common(5)],
            "all": [[k, v] for k, v in lob.most_common()],
        }

    if not os.environ.get("BL_LOCAL_LICENSES"):
        check_report(d)
    d["checked"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.write_text(dump(d) + "\n")
    log(f"business licenses: {active} active, FY{fy} new to date {d['snapshot']['fy_new_to_date']}, "
        f"{len(d['monthly'])} months stored")


if __name__ == "__main__":
    main()
