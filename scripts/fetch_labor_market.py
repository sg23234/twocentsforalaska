"""Data for the labor market page (/labor-market/) -> site/data/labor-market.json.
Runs every morning (refresh-daily.yml) and picks up whatever has been published since.

Levels, monthly and seasonally adjusted
  BLS API  Alaska employed, unemployed, labor force, employment rate and participation
           rate (Local Area Unemployment Statistics). FRED carries the counts a month late.
  FRED     Alaska nonfarm payroll jobs, seasonally adjusted (AKNA).

Movement between work, unemployment and out of the labor force
  No agency publishes this for Alaska. This script estimates it the way BLS makes the
  national figures (bls.gov/web/empsit/cps_flows_recent.htm): follow the same people from one
  month's Current Population Survey to the next, using the Census Bureau's public files.
    1. Link people 16 and older interviewed in both months (household IDs, line number,
       consecutive month in sample, same sex, plausible age) and count who moved where,
       using the survey's composited weights.
    2. Add up the latest 12 months. Alaska has only about 600 linked adults a month, so one
       month alone is noise, and a full year also cancels the seasons.
    3. Rake the 3x3 table to the state's average employed / unemployed / not-in-labor-force
       levels before and after, which corrects for people who move away and can't be linked.
    4. The margin of error comes from how much each flow varies across the 12 months.
  Checked in Dec 2026 on the whole country for Oct-Nov 2026: steps 1 and 3 came within
  1% of all nine of BLS's published, not seasonally adjusted flows.

  Only monthly totals are saved, never survey records. A month already in the file isn't
  downloaded again (each file is about 9 MB).

Usage: python3 scripts/fetch_labor_market.py [--rebuild]     (--rebuild re-reads every month)
"""
import gzip
import io
import json
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import fetch_data as fd

DATA = Path(__file__).resolve().parent.parent / "site" / "data"
OUT = DATA / "labor-market.json"
CPS = "https://www2.census.gov/programs-surveys/cps/datasets/{y}/basic/{m}{yy}pub.dat.gz"
MON = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
WINDOW = 12            # months averaged
MIN_PAIRS = 10         # fewer linked months than this and the flows aren't published
LAUS = {
    "LASST020000000000003": ("Unemployment rate, Alaska", "percent", "rate"),
    "LASST020000000000004": ("Unemployed, Alaska", "people", "level"),
    "LASST020000000000005": ("Employed, Alaska", "people", "level"),
    "LASST020000000000006": ("Labor force, Alaska", "people", "level"),
    "LASST020000000000007": ("Employed share of the population 16 and older, Alaska", "percent", "rate"),
    "LASST020000000000008": ("Labor force participation rate, Alaska", "percent", "rate"),
}
UNEMP, EMP, LF, LFPR = (f"LASST02000000000000{k}" for k in (4, 5, 6, 8))
# Columns (1-based, inclusive) in the public-use file; read_month() checks them on every file.
COLS = {"hh": (1, 15), "month": (16, 17), "year": (18, 21), "mis": (63, 64), "hh2": (71, 75), "state": (93, 94),
        "age": (122, 123), "sex": (129, 130), "line": (147, 148), "ptype": (161, 162), "status": (180, 181),
        "reason": (412, 413), "weight": (846, 855)}
REASONS = {1: "layoff", 2: "lost", 3: "temp", 4: "left", 5: "reentrant", 6: "new"}


def shift(ym, k):
    n = int(ym[:4]) * 12 + int(ym[5:7]) - 1 + k
    return f"{n // 12}-{n % 12 + 1:02d}"


def state_of(code):
    """0 employed, 1 unemployed, 2 not in the labor force."""
    return 0 if code <= 2 else 1 if code <= 4 else 2


# ---------------------------------------------------------------- survey files

def read_month(stream, ym):
    """Alaska civilians 16+ in one monthly file: [(id, month in sample, age, sex, status, reason, weight)]."""
    cut = {k: slice(a - 1, b) for k, (a, b) in COLS.items()}
    out, seen = [], False
    for ln in io.TextIOWrapper(stream, encoding="latin-1"):
        if len(ln) < 855:
            continue
        if not seen:
            if (ln[cut["year"]].strip(), ln[cut["month"]].strip().zfill(2)) != (ym[:4], ym[5:7]):
                raise ValueError(f"CPS {ym}: file layout or month isn't what was expected")
            seen = True
        if ln[cut["state"]] != "02" or ln[cut["ptype"]].strip() != "2":
            continue
        age, status = int(ln[cut["age"]]), int(ln[cut["status"]])
        if age < 16 or not 1 <= status <= 7:
            continue
        out.append(("|".join(ln[cut[k]].strip() for k in ("hh", "hh2", "line")), int(ln[cut["mis"]]), age,
                    int(ln[cut["sex"]]), status, int(ln[cut["reason"]]), int(ln[cut["weight"]]) / 1e4))
    pop = sum(r[6] for r in out)
    if not (400 <= len(out) <= 3000 and 450_000 <= pop <= 700_000):
        raise ValueError(f"CPS {ym}: {len(out)} Alaska adults weighted to {pop:,.0f}; the file layout may have changed")
    return out


def fetch_month(ym, tries=3):
    """One month's Alaska records, or None if the file isn't posted (or was never collected)."""
    url = CPS.format(y=ym[:4], m=MON[int(ym[5:7]) - 1], yy=ym[2:4])
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=fd.UA), timeout=180) as r:
                return read_month(gzip.GzipFile(fileobj=r), ym)
        except urllib.error.HTTPError as e:
            if e.code == 404:
                return None
            if attempt == tries - 1:
                raise
        except (OSError, EOFError):
            if attempt == tries - 1:
                raise
        time.sleep(5 * (attempt + 1))


def link(prev, cur):
    """Weighted (w) and unweighted (n) 3x3 counts of last month's status by this month's."""
    before = {r[0]: r for r in prev}
    w, n = [[0.0] * 3 for _ in range(3)], [[0] * 3 for _ in range(3)]
    for pid, mis, age, sex, status, _, wt in cur:
        p = before.get(pid)
        if mis in (1, 5) or not p or p[1] != mis - 1 or p[3] != sex or not -1 <= age - p[2] <= 2:
            continue
        i, j = state_of(p[4]), state_of(status)
        w[i][j] += wt
        n[i][j] += 1
    return {"w": [[round(x) for x in r] for r in w], "n": n}


def tally(recs):
    """What the page needs from one month alone: why people are unemployed, and prime-age employment."""
    un = {k: 0.0 for k in REASONS.values()}
    un_n = pe = pp = 0
    for _, _, age, _, status, reason, wt in recs:
        if state_of(status) == 1 and reason in REASONS:
            un[REASONS[reason]] += wt
            un_n += 1
        if 25 <= age <= 54:
            pp += wt
            pe += wt if status <= 2 else 0
    return {"reasons": {k: round(v) for k, v in un.items()}, "reasons_n": un_n, "prime_emp": round(pe), "prime_pop": round(pp)}


def update_months(months, today, rebuild=False):
    """Add every survey month posted since the last run (or the whole window on a rebuild)."""
    have = {} if rebuild else dict(months)
    this = f"{today:%Y-%m}"
    start = shift(max(have), 1) if have else shift(this, -WINDOW - 2)
    recs = {}

    def get(ym):
        if ym not in recs:
            recs[ym] = fetch_month(ym)
        return recs[ym]

    ym = start
    while ym < this:
        cur = get(ym)
        if cur:
            prev = get(shift(ym, -1))
            have[ym] = {**tally(cur), "pair": link(prev, cur) if prev else None}
            print(f"  CPS {ym}: {len(cur)} adults, {sum(map(sum, have[ym]['pair']['n'])) if prev else 0} linked")
        ym = shift(ym, 1)
    return dict(sorted(have.items()))


# ---------------------------------------------------------------- the 12-month estimate

def rake(m, rows, cols):
    """Scale a 3x3 table until its row and column totals match (iterative proportional fitting)."""
    m = [list(r) for r in m]
    k = sum(rows) / sum(cols)
    cols = [c * k for c in cols]
    for _ in range(500):
        for i in range(3):
            s = sum(m[i])
            m[i] = [x * rows[i] / s for x in m[i]]
        for j in range(3):
            s = sum(m[i][j] for i in range(3))
            for i in range(3):
                m[i][j] *= cols[j] / s
    return m


def flows(months, series):
    """Average monthly movement over the latest 12 months, or None without enough data."""
    if not months:
        return None
    end = max(months)
    span = [shift(end, -k) for k in range(WINDOW - 1, -1, -1)]
    used = [m for m in span if (months.get(m) or {}).get("pair")]
    if len(used) < MIN_PAIRS:
        return None
    by = [dict(zip(series[s]["dates"], series[s]["values"])) for s in (EMP, UNEMP, "AK_NILF")]
    lev = [m for m in used if all(f"{x}-01" in b for b in by for x in (m, shift(m, -1)))]
    if len(lev) < MIN_PAIRS:
        return None
    rows = [sum(b[f"{shift(m, -1)}-01"] for m in lev) / len(lev) for b in by]
    cols = [sum(b[f"{m}-01"] for m in lev) / len(lev) for b in by]
    W = [months[m]["pair"]["w"] for m in used]
    tot = [[sum(w[i][j] for w in W) for j in range(3)] for i in range(3)]
    if min(map(min, tot)) <= 0:
        return None
    est, k = rake(tot, rows, cols), len(used)
    moe = [[0.0] * 3 for _ in range(3)]
    for i in range(3):
        for j in range(3):
            mean = tot[i][j] / k
            sd = (sum((w[i][j] - mean) ** 2 for w in W) / (k - 1)) ** 0.5
            moe[i][j] = est[i][j] * 1.8 * sd / k ** 0.5 / mean      # 90%, t with about 11 degrees of freedom
    rs = [months[m] for m in used]
    un = {r: sum(x["reasons"][r] for x in rs) for r in REASONS.values()}
    return {"from": f"{used[0]}-01", "to": f"{end}-01", "months": k,
            "people": [[round(x) for x in r] for r in est],
            "moe": [[round(x) for x in r] for r in moe],
            "rates": [[round(100 * x / sum(r), 2) for x in r] for r in est],
            "n": [[sum(months[m]["pair"]["n"][i][j] for m in used) for j in range(3)] for i in range(3)],
            "reasons": {r: round(100 * v / sum(un.values()), 1) for r, v in un.items()},
            "reasons_n": sum(x["reasons_n"] for x in rs),
            "prime_rate": round(100 * sum(x["prime_emp"] for x in rs) / sum(x["prime_pop"] for x in rs), 1)}


# ---------------------------------------------------------------- levels

def add_nilf(series):
    """Alaskans 16+ outside the labor force = labor force / participation rate - labor force.
    The rate is published to a tenth of a point, so this is good to about 500 people."""
    rate = dict(zip(series[LFPR]["dates"], series[LFPR]["values"]))
    got = [(d, round(v / rate[d] * 100 - v)) for d, v in zip(series[LF]["dates"], series[LF]["values"]) if rate.get(d)]
    series["AK_NILF"] = {"label": "Not in the labor force, Alaska (worked out from the labor force and participation rate)",
                         "units": "people", "freq": "monthly", "kind": "level", "derived": True,
                         "dates": [d for d, _ in got], "values": [v for _, v in got]}


def fetch_levels(series, problems):
    try:
        got = fd.fetch_bls(list(LAUS))
        missing = [s for s in LAUS if s not in got]
        if missing:
            raise RuntimeError(f"BLS returned nothing for {', '.join(missing)}")
        for sid, (label, units, kind) in LAUS.items():
            series[sid] = {"label": label + ", seasonally adjusted", "units": units, "freq": "monthly", "kind": kind,
                           "dates": got[sid]["dates"], "values": got[sid]["values"]}
        add_nilf(series)
    except Exception as e:
        problems.append(f"BLS: {e}")
    try:
        got = fd.fetch_fred("AKNA")
        keep = [i for i, d in enumerate(got["dates"]) if d >= "2017"]
        dates, vals = [got["dates"][i] for i in keep], [got["values"][i] for i in keep]
        base = {"freq": "monthly"}
        series["AKNA"] = {"label": "Nonfarm payroll jobs, Alaska, seasonally adjusted", "units": "thousands of jobs", "kind": "level",
                          **base, "dates": dates, "values": vals}
        series["AKNA_CHG"] = {"label": "Nonfarm payroll jobs, Alaska, change from the month before, seasonally adjusted", "units": "jobs",
                              "kind": "flow", "derived": True, **base, "dates": dates[1:],
                              "values": [round((b - a) * 1000) for a, b in zip(vals, vals[1:])]}
    except Exception as e:
        problems.append(f"FRED AKNA: {e}")


def main(argv):
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    today = datetime.now(ZoneInfo("America/Anchorage")).date()
    series, months, problems = dict(old.get("series", {})), old.get("months", {}), []
    fetch_levels(series, problems)
    try:
        months = update_months(months, today, "--rebuild" in argv)
    except Exception as e:
        problems.append(f"CPS: {e}")
    est = old.get("flows")
    if all(s in series for s in (EMP, UNEMP, "AK_NILF")):
        est = flows(months, series) or est
    data = {"dashboard": "labor-market",
            "source": "BLS Local Area Unemployment Statistics and Current Employment Statistics; flows estimated from Census Bureau CPS public-use files",
            "fetched": old.get("fetched"), "checked": today.isoformat() if not problems else old.get("checked"),
            "series": series, "flows": est, "months": months}
    if any(old.get(k) != data[k] for k in ("series", "flows", "months")):
        data["fetched"] = date.today().isoformat()
    OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")

    sp = DATA / "status.json"
    st = json.loads(sp.read_text()) if sp.exists() else {}
    st["labor-market"] = {"source": "BLS, FRED, Census CPS files", "latest": {
        **{k: v["dates"][-1] for k, v in series.items() if v.get("dates")}, **({"CPS": max(months)} if months else {})}}
    if problems:
        st["labor-market"]["problems"] = problems
    sp.write_text(json.dumps(dict(sorted(st.items())), indent=1) + "\n")
    for p in problems:
        print(f"::error::labor-market {p}")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
