"""BEA's gross flows of earnings for Alaska (table SAINC91), for the Where the paychecks go page.

BEA's residence adjustment (FRED AKEADJ) is a net figure: earnings that people who live
elsewhere take out of Alaska, less earnings Alaska residents bring in from jobs in other
states. Table SAINC91 publishes the two sides separately, once a year (late September, with
revisions to earlier years). FRED doesn't carry them, so this script reads them from BEA's
bulk download, apps.bea.gov/regional/zip/SAINC.zip (about 17 MB), file
SAINC91__ALL_AREAS_<first>_<last>.csv, and writes site/data/bea-residence-flows.json:

  years        calendar years
  inflows      earnings of Alaska residents from jobs in other states, thousands of dollars
  outflows     earnings in Alaska of people who live in other states, thousands of dollars
  adjustment   inflows - outflows (BEA's residence adjustment), thousands of dollars

Usage:  python3 scripts/fetch_bea_flows.py
        BEA_FLOWS_LOCAL_ZIP=SAINC.zip   read a saved copy instead of the web (testing)
"""
import csv
import io
import json
import os
import sys
import time
import urllib.request
import zipfile
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "bea-residence-flows.json"
ZIP = "https://apps.bea.gov/regional/zip/SAINC.zip"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
LINES = {"10": "inflows", "20": "outflows", "30": "adjustment"}


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get(url, tries=3, timeout=180):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            if attempt == tries - 1:
                raise
            log(f"  retry {url}: {e}")
            time.sleep(10 * (attempt + 1))


def main():
    raw = Path(os.environ["BEA_FLOWS_LOCAL_ZIP"]).read_bytes() if os.environ.get("BEA_FLOWS_LOCAL_ZIP") else get(ZIP)
    z = zipfile.ZipFile(io.BytesIO(raw))
    name = next((n for n in z.namelist() if n.startswith("SAINC91__ALL_AREAS") and n.endswith(".csv")), None)
    if not name:
        raise SystemExit("no SAINC91 file in BEA's SAINC.zip; not updating")
    rows = list(csv.reader(io.StringIO(z.read(name).decode("latin-1"))))
    head = [h.strip() for h in rows[0]]
    ycols = [(i, int(h)) for i, h in enumerate(head) if h.isdigit()]
    out = {}
    for r in rows[1:]:
        if len(r) < len(head) or r[0].strip().strip('"') != "02000":
            continue
        key = LINES.get(r[head.index("LineCode")].strip())
        if key:
            out[key] = [float(r[i]) if r[i].strip() not in ("", "(NA)", "(D)", "(NM)") else None for i, _ in ycols]
    if set(out) != set(LINES.values()):
        raise SystemExit(f"Alaska rows missing from {name} (found {sorted(out)}); not updating")
    last = max(k for k, (_, y) in enumerate(ycols) if out["outflows"][k] is not None)
    if not (5e4 < out["outflows"][last] < 5e6):
        raise SystemExit("Alaska outflow out of the plausible range; not updating")
    d = {
        "_about": "BEA table SAINC91, gross flow of earnings, Alaska. Thousands of current dollars. Refreshed by scripts/fetch_bea_flows.py from BEA's SAINC.zip bulk download; BEA updates it each September.",
        "source": "U.S. Bureau of Economic Analysis, SAINC91 Gross flow of earnings",
        "url": "https://apps.bea.gov/itable/?ReqID=70&step=1",
        "file": name,
        "years": [y for _, y in ycols][: last + 1],
        **{k: v[: last + 1] for k, v in out.items()},
        "checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
    }
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    if all(old.get(k) == d[k] for k in ("years", "inflows", "outflows", "adjustment")):
        d["checked"] = old.get("checked", d["checked"])  # unchanged: don't create a commit
    OUT.write_text(json.dumps(d, indent=1) + "\n")
    log(f"BEA gross flows: {d['years'][-1]}, outflows ${d['outflows'][-1] / 1e6:.2f}B, inflows ${d['inflows'][-1] / 1e6:.2f}B")


if __name__ == "__main__":
    main()
