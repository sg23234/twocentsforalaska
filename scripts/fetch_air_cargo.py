"""ANC air cargo: the parts of the page that used to be typed in by hand.

Four parts, each runs on its own (a failure in one leaves the others' data alone):

  monthly  AIAS Monthly Air Service Dashboard (dot.alaska.gov/aias/dashboard/). The state
           embeds its data in data.js: cargo landings and landed weight by month for ANC
           and FAI from January 2024, and by operator. Updated monthly, about two to three
           months behind. Written to site/data/aias-cargo.json (series format).
  faa      FAA all-cargo landed weight, calendar years. Preliminary data each June, final
           in late August or September. Updates landed_weight and us_top in
           data/manual/air-cargo.json.
  aci      ACI World cargo rankings (tonnage incl. transit), as compiled on Wikipedia's list
           of busiest cargo airports. Preliminary figures each April, final in summer.
           Updates tonnage and world_top.
  halfyear AIAS Biannual / Development Report (twice a year). ANC and FAI cargo tonnage,
           January–June and July–December. Updates half_year.

Usage:  python3 scripts/fetch_air_cargo.py [monthly] [faa] [aci] [halfyear]   (default: all)
"""
import json
import re
import sys
from datetime import datetime, timezone

import pubcheck as pc
from pubcheck import DATA

DASH = "https://dot.alaska.gov/aias/dashboard/"
AIAS_HOME = "https://dot.alaska.gov/aias/"
FAA_LIST = "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger"
WIKI_API = ("https://en.wikipedia.org/w/api.php?action=parse&page=List_of_busiest_airports_by_cargo_traffic"
            "&prop=text&format=json&formatversion=2")
OUT_MONTHLY = DATA / "aias-cargo.json"
PAGE = "air-cargo"

FAA_NAMES = {"ANC": "Anchorage", "SDF": "Louisville", "MEM": "Memphis", "MIA": "Miami", "CVG": "Cincinnati",
             "ORD": "Chicago", "LAX": "Los Angeles", "IND": "Indianapolis", "ONT": "Ontario", "JFK": "New York JFK",
             "DFW": "Dallas–Fort Worth", "HNL": "Honolulu", "OAK": "Oakland", "EWR": "Newark", "ATL": "Atlanta",
             "RFD": "Rockford", "AFW": "Fort Worth Alliance", "PHL": "Philadelphia", "SEA": "Seattle", "BFI": "Seattle Boeing Field",
             "SBD": "San Bernardino", "ILN": "Wilmington, Ohio", "LCK": "Columbus Rickenbacker", "PHX": "Phoenix", "SAN": "San Diego"}
ACI_NAMES = {"HKG": "Hong Kong", "PVG": "Shanghai Pudong", "ANC": "Anchorage", "SDF": "Louisville", "MIA": "Miami",
             "MEM": "Memphis", "ICN": "Seoul Incheon", "DOH": "Doha", "TPE": "Taipei Taoyuan", "CAN": "Guangzhou",
             "DXB": "Dubai", "NRT": "Tokyo Narita", "ORD": "Chicago", "LAX": "Los Angeles", "FRA": "Frankfurt",
             "SZX": "Shenzhen", "SIN": "Singapore", "CDG": "Paris CDG", "IND": "Indianapolis", "LEJ": "Leipzig",
             "PEK": "Beijing Capital", "DWC": "Dubai World Central", "CVG": "Cincinnati", "IST": "Istanbul",
             "BKK": "Bangkok", "AMS": "Amsterdam", "JFK": "New York JFK", "EZE": "Buenos Aires", "LHR": "London Heathrow"}
now = lambda: datetime.now(timezone.utc).strftime("%Y-%m-%d")


# ------------------------------------------------------------------ monthly (AIAS dashboard)

def aias_data():
    page = pc.text(DASH)
    m = re.search(r'src="([^"]*data\.js[^"]*)"', page)
    raw = pc.text(DASH + (m.group(1).lstrip("./") if m else "data.js"))
    start = raw.index("{")
    data, _ = json.JSONDecoder().raw_decode(raw[start:])
    return data


def build_monthly(d):
    tot = d.get("cargoTotals") or {}
    months = sorted(tot)
    if len(months) < 12:
        raise RuntimeError(f"dashboard has only {len(months)} months of cargo totals")
    series = {}
    for ap in ("ANC", "FAI"):
        for key, sid, label, units, scale in [
                ("cargoLandings", f"{ap}_landings", f"All-cargo landings at {ap}", "landings", 1),
                ("cargoLbs", f"{ap}_landed_weight", f"All-cargo landed weight at {ap}", "million pounds", 1e6)]:
            dates, vals = [], []
            for mo in months:
                v = (tot[mo].get(ap) or {}).get(key)
                dates.append(mo + "-01")
                vals.append(round(v / scale, 1) if v is not None and scale != 1 else v)
            series[sid] = {"label": label, "units": units, "freq": "monthly", "kind": "flow", "dates": dates, "values": vals}
    # Operators' share of ANC all-cargo landed weight over the latest 12 months
    last12 = set(months[-12:])
    by = {}
    for r in d.get("cargo") or []:
        if r.get("airport") == "ANC" and r.get("month") in last12 and r.get("landedWeightLbs"):
            by[r["operator"]] = by.get(r["operator"], 0) + r["landedWeightLbs"]
    total = sum(by.values()) or 1
    ops = sorted(by.items(), key=lambda x: -x[1])
    rows = [[k, round(100 * v / total, 1)] for k, v in ops if not k.lower().startswith("other")][:12]
    return {"dashboard": "aias-cargo", "source": "Alaska International Airport System, Monthly Air Service Dashboard",
            "url": DASH, "fetched": now(), "published": d.get("published", ""), "latest": months[-1],
            "operators_12m": {"through": months[-1], "from": months[-12], "rows": rows,
                              "label": "Share of all-cargo landed weight at ANC by operator, latest 12 months"},
            "series": series}


def run_monthly():
    out = build_monthly(aias_data())
    old = json.loads(OUT_MONTHLY.read_text()) if OUT_MONTHLY.exists() else {}
    a = out["series"]["ANC_landings"]
    if not any(v for v in a["values"][-3:]):
        raise RuntimeError("latest ANC cargo landings are empty; leaving the file alone")
    OUT_MONTHLY.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    print(f"AIAS monthly: through {out['latest']} (was {old.get('latest', 'none')}); "
          f"ANC {a['values'][-1]} cargo landings, {out['series']['ANC_landed_weight']['values'][-1]}M lbs.")


# ------------------------------------------------------------------ faa (landed weight)

def faa_latest():
    """(year, url, preliminary) of the newest all-cargo file on the FAA page; xlsx preferred."""
    best = None
    for label, url in pc.links(pc.text(FAA_LIST), FAA_LIST):
        u = url.lower()
        m = re.search(r"cy[-_ ]?(20\d\d)", u)
        if not m or "cargo" not in u or not u.endswith((".xlsx", ".pdf")):
            continue
        key = (int(m.group(1)), u.endswith(".xlsx"))
        if best is None or key > best[0]:
            best = (key, url, "prelim" in (u + label.lower()))
    if not best:
        raise RuntimeError("no all-cargo file linked on the FAA page")
    return best[0][0], best[1], best[2]


def faa_rows_xlsx(url, year):
    import io
    import openpyxl
    wb = openpyxl.load_workbook(io.BytesIO(pc.get(url)), read_only=True, data_only=True)
    ws = wb.worksheets[0]
    head, rows = None, []
    for r in ws.iter_rows(values_only=True):
        cells = ["" if c is None else str(c).strip() for c in r]
        if head is None:
            low = [c.lower() for c in cells]
            if "locid" in low and any("landed" in c for c in low):
                head = low
            continue
        rows.append(r)
    if head is None:
        raise RuntimeError("no header row with Locid and landed weight")
    col = lambda pred: next(i for i, h in enumerate(head) if pred(h))
    i_loc, i_rank = head.index("locid"), col(lambda h: h.startswith("rank"))
    i_city = col(lambda h: h == "city")
    i_cur = col(lambda h: str(year) in h and "landed" in h)
    i_prev = col(lambda h: str(year - 1) in h and "landed" in h)
    out = []
    for r in rows:
        try:
            out.append((int(r[i_rank]), str(r[i_loc]).strip(), str(r[i_city] or "").strip(), float(r[i_cur]), float(r[i_prev] or 0) or None))
        except (TypeError, ValueError):
            continue
    return out


def faa_rows_pdf(url, year):
    out = []
    pat = re.compile(r"^(\d+) [A-Z]{2} [A-Z]{3} [A-Z]{2} ([A-Z0-9]{3}) (.+?) ([\d,]{7,}) ([\d,]{7,})\s+-?[\d.]+%", re.M)
    for m in pat.finditer(pc.pdf_text(url, 10)):
        out.append((int(m.group(1)), m.group(2), "", pc.num(m.group(4)), pc.num(m.group(5))))
    return out


def run_faa():
    ac = pc.load_manual(PAGE)
    lw, ust = ac["landed_weight"], ac["us_top"]
    year, url, prelim = faa_latest()
    have = int(lw["years"][-1])
    have_prelim = "prelim" in (ust.get("source", "") + ust.get("as_of", "")).lower()
    if year < have or (year == have and (prelim or not have_prelim)):
        print(f"FAA: newest file is CY{year}{' preliminary' if prelim else ''}; already have CY{have}{' preliminary' if have_prelim else ''}.")
        pc.checked(PAGE, ac, "faa")
        pc.save_manual(PAGE, ac)
        return
    rows = []
    if url.lower().endswith(".xlsx"):
        try:
            rows = faa_rows_xlsx(url, year)
        except Exception as e:
            print(f"  FAA xlsx unreadable ({e}); trying the PDF", file=sys.stderr)
        url = url if rows else url[:-5] + ".pdf"
    if not rows:
        try:
            rows = faa_rows_pdf(url, year)
        except Exception as e:
            print(f"  FAA PDF unreadable ({e})", file=sys.stderr)
    rows.sort()
    anc = next((r for r in rows if r[1] == "ANC"), None)
    if not anc or len(rows) < 10 or not 10e9 < anc[3] < 60e9:
        pc.needs_review(f"faa-{year}-{'p' if prelim else 'f'}", PAGE, f"FAA CY{year} all-cargo landed weight", url,
                        "the file was found but ANC's landed weight couldn't be read")
        return
    prev = dict(zip(lw["years"], lw["values"])).get(str(year - 1))
    if prev and anc[4] and not pc.agree([prev], [round(anc[4] / 1e9, 3)], tol=0.02):
        pc.needs_review(f"faa-{year}-{'p' if prelim else 'f'}", PAGE, f"FAA CY{year} all-cargo landed weight", url,
                        f"its CY{year - 1} column ({anc[4] / 1e9:.3f}B lb) doesn't match the {prev}B on file")
        return
    pc.upsert_year(lw["years"], {"values": lw["values"], "us_rank": lw["us_rank"]}, year,
                   {"values": round(anc[3] / 1e9, 3), "us_rank": anc[0]})
    if prev and anc[4]:   # FAA revises the year before in the new file: keep the latest figure
        pc.upsert_year(lw["years"], {"values": lw["values"]}, year - 1, {"values": round(anc[4] / 1e9, 3)})
    kind = "preliminary" if prelim else "final"
    ust.update({"label": f"Top U.S. all-cargo airports by landed weight, {year}, billions of pounds",
                "source": f"FAA CY{year} all-cargo airports, {kind} (checked {now()})", "as_of": f"{year}{', preliminary' if prelim else ''}",
                "next_update": f"FAA CY{year} final, about late August {year + 1}" if prelim else f"FAA CY{year + 1} preliminary, about June {year + 2}",
                "url": url,
                "rows": [[FAA_NAMES.get(r[1], r[2].title() or r[1]), round(r[3] / 1e9, 2)] for r in rows[:5]]})
    pc.checked(PAGE, ac, "faa", f"CY{year} {kind}")
    pc.save_manual(PAGE, ac)
    print(f"FAA: CY{year} {kind}: ANC {anc[3] / 1e9:.2f}B lb, #{anc[0]} in the U.S.")


# ------------------------------------------------------------------ aci (via Wikipedia)

def cells(row_html):
    return [re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", c)).replace("&#160;", " ").strip()
            for c in re.findall(r"<t[hd][^>]*>(.*?)</t[hd]>", row_html, re.S)]


def aci_tables(page):
    """[(year, preliminary, rows)] for each yearly table, newest first. The year comes from the
    section heading just above the table ("2025 statistics", "2024 final statistics"); a
    heading without "final" is ACI's preliminary release."""
    out = []
    heads = [(h.start(), h.group(1), h.group(2)) for h in re.finditer(r'<h[23][^>]*id="((?:19|20)\d\d)_([^"]*)"', page)]
    for m in re.finditer(r"<table[^>]*wikitable[^>]*>(.*?)</table>", page, re.S):
        above = [h for h in heads if h[0] < m.start()]
        if not above:
            continue
        _, year, rest = above[-1]
        rows = [cells(r) for r in re.findall(r"<tr[^>]*>(.*?)</tr>", m.group(1), re.S)]
        out.append((int(year), "final" not in rest.lower(), [r for r in rows if r]))
    return out


def aci_row(r):
    """(rank, iata, name, tonnes, pct) from a table row, or None."""
    try:
        rank = int(re.match(r"\d+", r[0]).group())
    except (AttributeError, IndexError):
        return None
    code = next((c for c in r if re.fullmatch(r"[A-Z]{3}\s*/\s*[A-Z]{4}", c)), "")
    tonnes = next((pc.num(c) for c in r if re.fullmatch(r"\d{1,3}(?:,\d{3}){2,}", c)), None)
    pct = next((float(c.replace("%", "").replace("+", "").replace("−", "-")) for c in r if re.fullmatch(r"[+\-−]?\d+(?:\.\d+)?%", c)), None)
    name = next((c for c in r[1:] if re.search(r"[a-z]", c)), "")
    return (rank, code[:3], name, tonnes, pct) if tonnes else None


def run_aci():
    ac = pc.load_manual(PAGE)
    ton, wt = ac["tonnage"], ac["world_top"]
    page = json.loads(pc.text(WIKI_API))["parse"]["text"]
    tabs = aci_tables(page)
    if not tabs:
        raise RuntimeError("no yearly tables found on the Wikipedia list")
    year, prelim, rows = max(tabs, key=lambda t: t[0])
    parsed = sorted(filter(None, map(aci_row, rows)))
    have = int(ton["years"][-1])
    have_prelim = "prelim" in ton.get("as_of", "").lower()
    if year < have or (year == have and (prelim or not have_prelim)):
        print(f"ACI: newest table is {year}{' preliminary' if prelim else ''}; already have {have}{' preliminary' if have_prelim else ''}.")
        pc.checked(PAGE, ac, "aci")
        pc.save_manual(PAGE, ac)
        return
    anc = next((p for p in parsed if p[1] == "ANC" or "Anchorage" in p[2]), None)
    key, src = f"aci-{year}-{'p' if prelim else 'f'}", "https://en.wikipedia.org/wiki/List_of_busiest_airports_by_cargo_traffic"
    if not anc or len(parsed) < 10 or not 2e6 < anc[3] < 8e6:
        pc.needs_review(key, PAGE, f"ACI {year} cargo rankings", src, "the table was found but ANC's row couldn't be read")
        return
    prev = dict(zip(ton["years"], ton["values"])).get(str(year - 1))
    if prev and anc[4] is not None and year > have:
        implied = anc[3] / 1e6 / (1 + anc[4] / 100)
        if not pc.agree([prev], [implied], tol=0.05):
            pc.needs_review(key, PAGE, f"ACI {year} cargo rankings", src,
                            f"ANC {anc[3]:,.0f} t at {anc[4]:+.1f}% implies {implied:.3f}M t the year before, not the {prev} on file")
            return
    pc.upsert_year(ton["years"], {"values": ton["values"], "world_rank": ton["world_rank"]}, year,
                   {"values": round(anc[3] / 1e6, 6), "world_rank": anc[0]})
    ton["as_of"] = f"{year}{', preliminary' if prelim else ''}"
    ton["next_update"] = f"ACI {year} final rankings, about mid-{year + 1}" if prelim else f"ACI {year + 1} rankings, about April {year + 2}"
    wt.update({"label": f"World's busiest cargo airports, {year}, millions of metric tons",
               "source": f"ACI World {year} {'preliminary ' if prelim else ''}rankings (via Wikipedia, checked {now()})",
               "rows": [[ACI_NAMES.get(p[1], re.sub(r"\s+International Airport$|\s+Airport$", "", p[2])), round(p[3] / 1e6, 3)] for p in parsed[:10]]})
    pc.checked(PAGE, ac, "aci", f"{year}{' preliminary' if prelim else ''}")
    pc.resolve_review(key)
    pc.save_manual(PAGE, ac)
    print(f"ACI: {year}{' preliminary' if prelim else ''}: ANC {anc[3]:,.0f} t, #{anc[0]} in the world.")


# ------------------------------------------------------------------ halfyear (AIAS reports)

def report_links():
    """[(year, half, label, url)] for AIAS biannual/development reports, newest first. half: 1 = Jan–Jun, 2 = Jul–Dec."""
    out = []
    for label, url in pc.links(pc.text(AIAS_HOME), AIAS_HOME):
        s = f"{label} {url}"
        if not re.search(r"biannual|development[\s-]*report", s, re.I) or not url.lower().endswith(".pdf"):
            continue
        y = re.search(r"\b(20\d\d)\b", label) or re.search(r"(20\d\d)", url)
        h = re.search(r"Q\s*-?\s*([13])\s*(?:&|-|and)?\s*Q?\s*-?\s*([24])", s, re.I)
        if y and h:
            out.append((int(y.group(1)), 1 if h.group(1) == "1" else 2, label, url))
    return sorted(set(out), reverse=True)


def tonnage_triples(txt):
    """The first two (anc, fai, total) triples after 'Cargo Tonnage' where anc + fai == total."""
    for m in re.finditer(r"cargo\s+tonnage", txt, re.I):
        ns = [int(pc.num(x)) for x in re.findall(r"\d{1,3}(?:,\d{3})+", txt[m.start():m.start() + 2500])]
        trip = [(ns[i], ns[i + 1], ns[i + 2]) for i in range(len(ns) - 2) if ns[i] + ns[i + 1] == ns[i + 2] and ns[i] > 500_000]
        if len(trip) >= 2:
            return trip[0], trip[1]
    return None


def run_halfyear():
    ac = pc.load_manual(PAGE)
    hy = ac["half_year"]
    h2 = hy.setdefault("second_half", {"periods": [], "anc": []})
    label = lambda half, y: f"{'Jan–Jun' if half == 1 else 'Jul–Dec'} {y}"
    for year, half, title, url in report_links()[:2]:
        blk = hy if half == 1 else h2
        cur = blk.get("periods", [""])[-1] if blk.get("periods") else ""
        have = int(cur[-4:]) if cur[-4:].isdigit() else 0
        if year <= have:
            continue
        key = f"aias-{year}-h{half}"
        try:
            got = tonnage_triples(pc.pdf_text(url, 40))
        except Exception as e:
            got, err = None, str(e)
        else:
            err = "no ANC/FAI cargo tonnage table could be read"
        if not got:
            pc.needs_review(key, PAGE, f"AIAS report, {label(half, year)}", url, err)
            continue
        (pa, pf, _), (ca, cf, _) = got
        if have == year - 1 and blk.get("anc") and not pc.agree([blk["anc"][-1]], [pa], tol=0.02):
            pc.needs_review(key, PAGE, f"AIAS report, {label(half, year)}", url,
                            f"its {label(half, year - 1)} ANC figure ({pa:,}) doesn't match the {blk['anc'][-1]:,} on file")
            continue
        blk.update({"periods": [label(half, year - 1), label(half, year)], "anc": [pa, ca], "fai": [pf, cf],
                    "source": f"Alaska International Airport System, {title}", "url": url})
        if half == 1:
            hy["label"] = "Cargo handled at ANC, January to June, metric tons"
        pc.resolve_review(key)
        print(f"AIAS half-year: {label(half, year)}: ANC {ca:,} t (a year earlier {pa:,}), FAI {cf:,} t.")
    pc.checked(PAGE, ac, "aias-halfyear")
    pc.save_manual(PAGE, ac)


PARTS = {"monthly": run_monthly, "faa": run_faa, "aci": run_aci, "halfyear": run_halfyear}

if __name__ == "__main__":
    want = sys.argv[1:] or list(PARTS)
    failed = []
    for p in want:
        try:
            PARTS[p]()
        except Exception as e:
            failed.append(p)
            print(f"{p}: failed: {e}", file=sys.stderr)
    if failed:
        sys.exit(f"Air cargo parts failed: {', '.join(failed)}")
