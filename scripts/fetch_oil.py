"""North Slope oil: ANS price, benchmark spreads and production.

Sources:
  Alaska DNR Division of Oil and Gas newsroom, "Current Numbers": the day's Alaska
      North Slope (ANS) West Coast delivered price and ANS production (bbl/day),
      as reported by the Department of Revenue. Only the latest day is posted, so
      each run adds it to a running log kept in site/data/oil.json.
  FRED: daily WTI (DCOILWTICO) and Brent (DCOILBRENTEU) spot prices, from EIA.
  EIA API v2 (EIA_API_KEY): weekly Alaska crude production (Weekly Petroleum
      Status Report), monthly Alaska field production, and the monthly ANS
      first purchase price (Petroleum Marketing Monthly), back to the 1970s.

Writes site/data/oil.json with chartable series for site/js/ind.js:
  ANS-WC     ANS West Coast price, daily, $/bbl (log, from first run on)
  ANS-PROD   ANS production, daily, barrels per day (log)
  WTI, BRENT daily spot, $/bbl
  ANS-WTI, ANS-BRENT  daily spread, $/bbl (days with both prices)
  ANS-FPP    ANS first purchase price, monthly, $/bbl
  AK-PROD-W  Alaska crude production, weekly, thousand bbl/day
  AK-PROD-M  Alaska crude production, monthly, thousand bbl/day

Each source runs on its own; if one fails the others still update and the last
good values are kept. Exits non-zero if any part failed.

Usage:  python3 scripts/fetch_oil.py
        OIL_DNR_HTML=file python3 scripts/fetch_oil.py   # parse a saved DNR page (testing)
"""
import csv
import html as htmllib
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, datetime
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "oil.json"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
DNR = "https://dog.dnr.alaska.gov/Newsroom/Index"
FRED_CSV = "https://fred.stlouisfed.org/graph/fredgraph.csv?id={}"
EIA_SERIESID = "https://api.eia.gov/v2/seriesid/{}"
EIA_DFP1 = "https://api.eia.gov/v2/petroleum/pri/dfp1/data/"


def get(url, tries=3, timeout=90):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(8 * (attempt + 1))


def ser(label, units, freq, dates, values):
    return {"label": label, "units": units, "freq": freq, "kind": "level", "dates": dates, "values": values}


# ---------- DNR current numbers ----------

def dnr_today(text):
    """(price_date, price, prod_date, prod) from the DNR newsroom page."""
    t = re.sub(r"<script.*?</script>|<style.*?</style>", " ", text, flags=re.S | re.I)
    t = htmllib.unescape(re.sub(r"<[^>]+>", " ", t))
    t = re.sub(r"\s+", " ", t)
    md = lambda s: datetime.strptime(s, "%m/%d/%Y").date().isoformat()
    p = re.search(r"Alaska Crude West Coast Delivery\s*\$\s*([\d,]+\.\d+).*?(\d{1,2}/\d{1,2}/\d{4})", t)
    q = re.search(r"Oil Production ANS\s*\(bbl/day\)\s*([\d,]+)\s.*?(\d{1,2}/\d{1,2}/\d{4})", t)
    if not p and not q:
        raise RuntimeError("couldn't find the Current Numbers on the DNR page")
    out = {}
    if p:
        out["price"] = (md(p.group(2)), float(p.group(1).replace(",", "")))
    if q:
        out["prod"] = (md(q.group(2)), float(q.group(1).replace(",", "")))
    return out


def merge_log(old, d, v):
    obs = dict(zip(old.get("dates", []), old.get("values", []))) if old else {}
    obs[d] = v
    ds = sorted(obs)
    return ds, [obs[x] for x in ds]


# ---------- FRED ----------

def fred(sid, start="2015-01-01"):
    rows = list(csv.reader(io.StringIO(get(FRED_CSV.format(sid)).decode("utf-8"))))
    dates, vals = [], []
    for r in rows[1:]:
        if len(r) < 2 or r[0] < start:
            continue
        try:
            vals.append(float(r[1]))
            dates.append(r[0])
        except ValueError:
            continue
    if not dates:
        raise RuntimeError(f"FRED {sid}: no data")
    return dates, vals


# ---------- EIA ----------

def eia_key():
    k = os.environ.get("EIA_API_KEY", "").strip()
    if not k:
        raise RuntimeError("EIA_API_KEY secret not set")
    return k


def eia_json(url):
    try:
        return json.loads(get(url, timeout=120).decode("utf-8"))
    except Exception as e:
        raise RuntimeError(f"EIA request failed: {type(e).__name__}") from None  # no URL: it carries the key


def period_date(p):
    p = str(p)
    return p + "-01" if re.match(r"^\d{4}-\d{2}$", p) else p[:10]


def eia_seriesid(sid):
    res = eia_json(EIA_SERIESID.format(sid) + "?" + urllib.parse.urlencode({"api_key": eia_key()}))
    rows = (res.get("response") or {}).get("data") or []
    obs = {}
    for r in rows:
        try:
            obs[period_date(r["period"])] = float(r["value"])
        except (TypeError, ValueError, KeyError):
            continue
    if not obs:
        raise RuntimeError(f"EIA {sid}: no rows ({str(res.get('error') or '')[:120]})")
    ds = sorted(obs)
    return ds, [obs[d] for d in ds]


def eia_ans_fpp():
    """Monthly ANS first purchase price: page through dfp1 and keep the North Slope rows."""
    key, obs, off = eia_key(), {}, 0
    while True:
        q = [("api_key", key), ("frequency", "monthly"), ("data[0]", "value"), ("start", "1977-01"),
             ("sort[0][column]", "period"), ("sort[0][direction]", "asc"), ("offset", str(off)), ("length", "5000")]
        res = eia_json(EIA_DFP1 + "?" + urllib.parse.urlencode(q))
        rows = (res.get("response") or {}).get("data") or []
        for r in rows:
            name = " ".join(str(r.get(k, "")) for k in ("area-name", "series-description", "duoarea")).lower()
            if "north slope" in name and "less" not in name:
                try:
                    obs[period_date(r["period"])] = float(r["value"])
                except (TypeError, ValueError, KeyError):
                    pass
        if len(rows) < 5000 or off > 60000:
            break
        off += 5000
    if not obs:
        raise RuntimeError("EIA: no Alaska North Slope rows in first purchase prices")
    ds = sorted(obs)
    return ds, [obs[d] for d in ds]


def main():
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    os_ = old.get("series", {})
    S, problems = dict(os_), []

    try:
        p = os.environ.get("OIL_DNR_HTML")
        today = dnr_today(Path(p).read_text() if p else get(DNR).decode("utf-8", "replace"))
        if "price" in today:
            ds, vs = merge_log(os_.get("ANS-WC"), *today["price"])
            S["ANS-WC"] = ser("Alaska North Slope crude, West Coast delivered price", "dollars per barrel", "daily", ds, vs)
            print(f"  ANS West Coast {today['price'][0]}: ${today['price'][1]:.2f}")
        if "prod" in today:
            ds, vs = merge_log(os_.get("ANS-PROD"), *today["prod"])
            S["ANS-PROD"] = ser("Alaska North Slope oil production", "barrels per day", "daily", ds, vs)
            print(f"  ANS production {today['prod'][0]}: {today['prod'][1]:,.0f} bbl/d")
    except Exception as e:
        problems.append(f"DNR current numbers: {type(e).__name__}: {e}")

    for sid, key, label in (("DCOILWTICO", "WTI", "WTI crude, Cushing, spot price"), ("DCOILBRENTEU", "BRENT", "Brent crude, Europe, spot price")):
        try:
            ds, vs = fred(sid)
            S[key] = ser(label, "dollars per barrel", "daily", ds, vs)
        except Exception as e:
            problems.append(f"FRED {sid}: {type(e).__name__}: {e}")

    ans = S.get("ANS-WC")
    if ans:
        A = dict(zip(ans["dates"], ans["values"]))
        for key, lab in (("WTI", "ANS minus WTI"), ("BRENT", "ANS minus Brent")):
            b = S.get(key)
            if b:
                B = dict(zip(b["dates"], b["values"]))
                both = sorted(set(A) & set(B))  # same-day prices only; FRED runs a few days behind
                if not both:
                    S.pop(f"ANS-{key}", None)
                    continue
                S[f"ANS-{key}"] = ser(f"{lab}, spot price spread", "dollars per barrel", "daily", both, [round(A[d] - B[d], 2) for d in both])

    for key, sid, label, freq in (("AK-PROD-W", "PET.W_EPC0_FPF_SAK_MBBLD.W", "Alaska crude oil production, weekly estimate", "weekly"),
                                  ("AK-PROD-M", "PET.MCRFPAK2.M", "Alaska crude oil field production, monthly", "monthly")):
        try:
            ds, vs = eia_seriesid(sid)
            S[key] = ser(label, "thousand barrels per day", freq, ds, vs)
        except Exception as e:
            problems.append(f"EIA {sid}: {e}")
    try:
        ds, vs = eia_ans_fpp()
        S["ANS-FPP"] = ser("Alaska North Slope crude, first purchase price", "dollars per barrel", "monthly", ds, vs)
    except Exception as e:
        problems.append(f"EIA ANS first purchase price: {e}")

    data = {"fetched": date.today().isoformat(),
            "source": "Alaska DNR Division of Oil and Gas (from the Department of Revenue); EIA; FRED",
            "series": S}
    for p in problems:
        print(f"::warning::oil {p}")
    if S != os_:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        print(f"  wrote {OUT.name}: {', '.join(sorted(S))}")
    else:
        print("  oil: no new data")
    if problems:
        sys.exit(1)


if __name__ == "__main__":
    main()
