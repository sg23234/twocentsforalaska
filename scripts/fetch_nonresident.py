"""Nonresident worker share: Alaska DOLWD's worker residency data page.

DOLWD's annual report Nonresidents Working in Alaska (new edition each late January or
February, covering the year before last) comes with a data page,
live.laborstats.alaska.gov/data-pages/alaska-worker-residency-information (node 9177).
The page draws its chart from arrays written into the HTML, one page per choice:

  ?i=0..11   statewide (0) or one of 11 industry groups
  ?w=1|2     workers (1) or wages in dollars (2)

Each page has `const year = [...]`, `const res = [...]` and `const nres = [...]`, 2006 on.
From these this script refreshes, in site/data/nonresident-workers.json:

  history          years, pct_workers, pct_wages, nonres_wages and wages in dollars
                   (statewide, 2006 on, latest edition)
  totals           workers, residents, nonresidents, nonres_wages and pct_wages for the
                   two latest years
  industry_groups  workers, nonresidents and percent nonresident by industry group, latest
                   year, plus each group's series
  record           raised only if a new year beats it (the 1992 record predates the page)

The rest of the file (the detailed industry and area tables, the harvesting estimate and
the working-age population) comes from the PDF report and stays hand-kept. When the page
moves to a new year, the script marks those tables stale and prints a GitHub warning.

Usage:  python3 scripts/fetch_nonresident.py
        NONRES_LOCAL_JSON=file.json   use saved arrays instead of the web (testing):
                                      {"<i>_<w>": {"name", "y": [...], "r": [...], "n": [...]}}
"""
import json
import os
import re
import sys
import time
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "nonresident-workers.json"
PAGE = "https://live.laborstats.alaska.gov/node/9177"
PUBLIC = "https://live.laborstats.alaska.gov/data-pages/alaska-worker-residency-information"
PDF = "https://live.laborstats.alaska.gov/reshire/nonres.pdf"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
GROUPS = range(1, 12)


def log(*a):
    print(*a, file=sys.stderr, flush=True)


def get(url, tries=3, timeout=60, method="GET"):
    for attempt in range(tries):
        try:
            req = urllib.request.Request(url, headers=UA, method=method)
            with urllib.request.urlopen(req, timeout=timeout) as r:
                return r.read(), dict(r.headers)
        except Exception as e:
            if attempt == tries - 1:
                raise
            log(f"  retry {url}: {e}")
            time.sleep(5 * (attempt + 1))


def arr(page, name):
    m = re.search(r"const\s+" + name + r"\s*=\s*\[([^\]]*)\]", page)
    if not m:
        raise ValueError(f"no `{name}` array on the page")
    return [float(x.strip().strip("'\"")) for x in m.group(1).split(",") if x.strip().strip("'\"")]


def fetch(i, w, local):
    """(name, years, residents, nonresidents) for group i, measure w."""
    if local is not None:
        d = local[f"{i}_{w}"]
        return d["name"], [int(y) for y in d["y"]], d["r"], d["n"]
    page = get(f"{PAGE}?i={i}&w={w}")[0].decode("utf-8", "replace")
    m = re.search(r'<option value="%d"[^>]*>([^<]*)<' % i, page)
    name = m.group(1).strip() if m else ("Statewide" if i == 0 else f"Group {i}")
    ys, r, n = [int(y) for y in arr(page, "year")], arr(page, "res"), arr(page, "nres")
    if not (len(ys) == len(r) == len(n)) or not ys:
        raise ValueError(f"group {i}, w={w}: arrays of different lengths")
    return name, ys, r, n


def dump(o, ind=0):
    """JSON with one key per line but short lists (numbers, strings, table rows) kept on one line."""
    sp = " " * (ind + 1)
    if isinstance(o, dict):
        if not o:
            return "{}"
        return "{\n" + ",\n".join(f"{sp}{json.dumps(k)}: {dump(v, ind + 1)}" for k, v in o.items()) + "\n" + " " * ind + "}"
    if isinstance(o, list) and any(isinstance(x, dict) or (isinstance(x, list) and any(isinstance(y, (list, dict)) for y in x)) for x in o):
        return "[\n" + ",\n".join(sp + dump(x, ind + 1) for x in o) + "\n" + " " * ind + "]"
    if isinstance(o, list) and o and all(isinstance(x, list) for x in o):
        return "[\n" + ",\n".join(sp + json.dumps(x, ensure_ascii=False) for x in o) + "\n" + " " * ind + "]"
    return json.dumps(o, ensure_ascii=False)


def pct(a, b):
    return round(a / (a + b) * 100, 1) if a + b else None


def main():
    local = json.loads(Path(os.environ["NONRES_LOCAL_JSON"]).read_text()) if os.environ.get("NONRES_LOCAL_JSON") else None
    if OUT.exists():
        d = json.loads(OUT.read_text())
    else:
        d = json.loads((ROOT / "site" / "data" / "manual" / "nonresident-workers.json").read_text())

    _, ys, res, nres = fetch(0, 1, local)
    _, ys_w, res_w, nres_w = fetch(0, 2, local)
    if ys_w != ys:
        raise SystemExit("workers and wages pages cover different years; not updating")
    ly = ys[-1]
    old_ly = int((d.get("history") or {}).get("years", [0])[-1] or 0)
    if ly < old_ly:
        raise SystemExit(f"page's latest year {ly} is older than the stored {old_ly}; not updating")
    if not (300_000 < res[-1] + nres[-1] < 600_000) or not (5e9 < res_w[-1] + nres_w[-1] < 1e11):
        raise SystemExit("statewide totals out of the plausible range; not updating")

    groups, rows = {}, []
    for i in GROUPS:
        name, gy, gr, gn = fetch(i, 1, local)
        if gy[-1] != ly:
            raise SystemExit(f"group {name} ends in {gy[-1]}, statewide in {ly}; not updating")
        groups[name] = {"years": gy, "residents": [int(x) for x in gr], "nonresidents": [int(x) for x in gn]}
        rows.append([name, int(gr[-1] + gn[-1]), int(gn[-1]), pct(gn[-1], gr[-1])])
    rows.sort(key=lambda r: -r[3])

    d["history"] = {
        "years": ys,
        "pct_workers": [pct(n, r) for r, n in zip(res, nres)],
        "pct_wages": [pct(n, r) for r, n in zip(res_w, nres_w)],
        "nonres_wages": [int(round(n)) for n in nres_w],
        "wages": [int(round(r + n)) for r, n in zip(res_w, nres_w)],
        "note": "From DOLWD's worker residency data page, which carries the latest edition's figures back to 2006. "
                "Each edition can revise earlier years slightly as late dividend applications move workers from nonresident to resident.",
    }
    tot = {}
    for k in (-1, -2):
        y = str(ys[k])
        tot[y] = {"workers": int(res[k] + nres[k]), "residents": int(res[k]), "nonresidents": int(nres[k]),
                  "nonres_wages": int(round(nres_w[k])), "wages": int(round(res_w[k] + nres_w[k])), "pct_wages": pct(nres_w[k], res_w[k])}
    d["totals"] = tot
    d["industry_groups"] = {
        "year": ly,
        "cols": ["Industry group", "Workers", "Nonresidents", "Percent nonresident"],
        "rows": rows,
        "series": groups,
        "note": "Broad industry groups from DOLWD's data page. Oil Industry combines oil and gas extraction, oilfield services and pipelines.",
    }
    rec = d.get("record") or {}
    p_last = d["history"]["pct_workers"][-1]
    if p_last and p_last > rec.get("pct", 100):
        d["record"] = {"year": ly, "pct": p_last}

    stale = int((d.get("industries") or {}).get("year") or 0) < ly
    d["pdf_tables_stale"] = stale
    if stale or ly > old_ly:
        d["source"] = f"Alaska Department of Labor and Workforce Development, Nonresidents Working in Alaska {ly}"
    d["as_of"] = str(ly)
    d["url"] = PDF
    d["data_page"] = PUBLIC

    if local is None:
        try:
            lm = get(PDF, method="HEAD")[1].get("Last-Modified")
            if lm:
                if d.get("report_modified") and d["report_modified"] != lm:
                    print(f"::warning title=Nonresident report::The PDF report changed ({lm}). Check it for a new edition and update the hand-kept tables in site/data/nonresident-workers.json (industries, areas, harvesting, working_age).")
                d["report_modified"] = lm
        except Exception as e:
            log(f"  report check failed: {e}")
    if stale:
        print(f"::warning title=Nonresident report::Data page now runs to {ly}, but the detailed industry and area tables are from {(d.get('industries') or {}).get('year')}. Update them from the new report.")

    d["checked"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    OUT.write_text(dump(d) + "\n")
    log(f"nonresident workers: {ly}, {d['history']['pct_workers'][-1]}% of workers, {tot[str(ly)]['pct_wages']}% of wages")


if __name__ == "__main__":
    main()
