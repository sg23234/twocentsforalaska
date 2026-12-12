"""Alaska Railroad annual freight: tons by type, railcars and freight revenue.

Two publications, each once a year:

  Freight fact sheet ("<year> Business Fact Sheet: Freight Services"), usually spring.
    Its "Freight Volume by Type (in thousands of tons)" chart has text labels: five
    years of Bulk Petroleum, Coal, Gravel, Interline and Other. The 2026 sheet covers
    2021–2025. Also "In 2025, the railroad moved 30,759 railcars".
  Corporate annual report, dated about March 31. The Financial Highlights line
    "Freight $118,787 $117,129" gives freight revenue ($ thousands) for the year and
    the year before.

ARRC changes the file names every year, so the fetcher tries the names it has used and
scans the reports and freight pages for links. Numbers are written only when the years
that overlap with data/manual/railroad.json agree; otherwise the edition is flagged.

Usage:  python3 scripts/fetch_railroad_annual.py
"""
import re
import sys

import pubcheck as pc

BASE = "https://alaskarailroad.com/sites/default/files/Communications/"
PAGES = ["https://alaskarailroad.com/corporate/leadership/reports", "https://www.alaskarailroad.com/freight"]
PAGE = "railroad"
TYPES = ["Petroleum", "Coal", "Gravel", "Interline", "Other"]


def scan_links():
    out = []
    for p in PAGES:
        try:
            out += pc.links(pc.text(p), p)
        except Exception as e:
            print(f"  could not read {p}: {e}", file=sys.stderr)
    return out


def find_fact_sheet(sheet_year, found):
    names = [f"{sheet_year}_Business_Fact_Sheet_Freight_Services.pdf", f"Business_Fact_Sheet_Freight_{sheet_year}.pdf",
             f"FACT-SHEET_{sheet_year}_ARRC_Freight_Business.pdf", f"{sheet_year}_Business_Fact_Sheet_Freight.pdf"]
    for label, url in found:
        s = (label + " " + url).lower()
        if "fact" in s and "freight" in s and str(sheet_year) in s and url.lower().endswith(".pdf"):
            return url
    for n in names:
        if pc.exists(BASE + n):
            return BASE + n
    return None


def find_annual_report(year, found):
    for label, url in found:
        s = (label + " " + url).lower()
        if url.lower().endswith(".pdf") and "annual" in s and "report" in s and str(year) in s:
            return url
    for n in [f"Alaska_Railroad_Annual_Report_{year}_Final.pdf", f"{year}_Annual_Report_Final.pdf",
              f"Alaska_Railroad_Annual_Report_{year}.pdf"]:
        if pc.exists(BASE + n):
            return BASE + n
    return None


def chart_values(txt, years, by_type):
    """{type: [values for years]} from the tonnage chart, checked against the years on file."""
    m = re.search(r"in\s+thousands\s+of\s+tons", txt, re.I)
    if not m:
        return None
    win = txt[m.end():m.end() + 1500]
    nums = [int(x.replace(",", "")) for x in re.findall(r"(?<![\d.,])(?:\d{1,3},\d{3}|\d{1,4})(?![\d.,%])", win)]
    nums = [n for n in nums if not 2000 <= n <= 2100]   # drop the year labels
    old = {t: dict(zip(by_type["years"], by_type.get(t, []))) for t in TYPES}
    # legend order as it appears in the text, falling back to the 2026 sheet's order
    pos = {t: (re.search(t, win, re.I).start() if re.search(t, win, re.I) else 99999 + i) for i, t in enumerate(TYPES)}
    legend = sorted(TYPES, key=lambda t: pos[t])
    for start in range(0, max(1, len(nums) - 24)):
        grid = nums[start:start + 25]
        if len(grid) < 25:
            break
        for order in (legend, TYPES):
            for layout in ("by_type", "by_year"):
                vals = {}
                for i, t in enumerate(order):
                    vals[t] = grid[i * 5:(i + 1) * 5] if layout == "by_type" else grid[i::5]
                for rev in (False, True):
                    v = {t: (list(reversed(x)) if rev else x) for t, x in vals.items()}
                    shared = [(t, y, v[t][k]) for t in TYPES for k, y in enumerate(years) if old[t].get(y) is not None]
                    if len(shared) >= 10 and all(abs(old[t][y] - x) <= max(2, 0.01 * x) for t, y, x in shared):
                        return v
    return None


def main():
    r = pc.load_manual(PAGE)
    bt = r["by_type"]
    have_t = int(bt["years"][-1])
    new_year = have_t + 1
    found = scan_links()
    changed = False

    # --- fact sheet: tons by type and railcars
    sheet = find_fact_sheet(new_year + 1, found)
    if sheet:
        key = f"arrc-factsheet-{new_year + 1}"
        txt = pc.pdf_text(sheet, 10)
        years = [str(y) for y in range(new_year - 4, new_year + 1)]
        vals = chart_values(txt, years, bt)
        if not vals:
            pc.needs_review(key, PAGE, f"Alaska Railroad {new_year + 1} freight fact sheet", sheet,
                            "the tonnage-by-type chart couldn't be matched to the years on file")
        else:
            series = {t: bt[t] for t in TYPES}
            for k, y in enumerate(years):
                pc.upsert_year(bt["years"], series, y, {t: vals[t][k] for t in TYPES})
            total = sum(vals[t][-1] for t in TYPES)
            cars = re.search(r"moved\s+([\d,]+)\s+railcars", txt, re.I)
            cars = int(pc.num(cars.group(1))) if cars and 10_000 < pc.num(cars.group(1)) < 80_000 else None
            pc.upsert_year(r["years"], {"tons": r["tons"], "bulk_railcars": r["bulk_railcars"], "freight_revenue": r["freight_revenue"]},
                           new_year, {"tons": total, **({"bulk_railcars": cars} if cars else {})})
            bt["_note"] = f"Thousands of tons, {years[0]} on, from the freight-volume chart in ARRC's {new_year + 1} freight fact sheet. Earlier years are not broken out."
            r["sources"].insert(0, [f"Alaska Railroad, {new_year + 1} business fact sheet: freight ({years[0]}–{new_year} tons by type, {new_year} railcars)", sheet])
            pc.checked(PAGE, r, "factsheet", str(new_year + 1))
            pc.resolve_review(key)
            changed = True
            print(f"Railroad: {new_year} tons {total:,}k from the {new_year + 1} fact sheet; railcars {cars}.")
    else:
        print(f"Railroad: no {new_year + 1} freight fact sheet yet.")

    # --- annual report: freight revenue
    rev = dict(zip(r["years"], r["freight_revenue"]))
    rev.update((r.get("_pending") or {}).get("freight_revenue") or {})
    ry = max((int(y) for y, v in rev.items() if v is not None), default=None)
    ry = ry + 1 if ry else None
    report = find_annual_report(ry, found) if ry else None
    if report:
        key = f"arrc-annual-{ry}"
        txt = pc.pdf_text(report, 40)
        m = re.search(r"Freight\s+\$\s*([\d,]{5,})\s+\$?\s*([\d,]{5,})", txt)
        cur, prev = (pc.num(m.group(1)) / 1000, pc.num(m.group(2)) / 1000) if m else (None, None)
        if not m or not pc.agree([rev.get(str(ry - 1))], [prev], tol=0.01):
            pc.needs_review(key, PAGE, f"Alaska Railroad {ry} annual report", report,
                            "the freight revenue line couldn't be read or its prior year doesn't match")
        else:
            # The page needs tons for its latest year, so revenue for a year the fact sheet hasn't
            # covered yet waits in _pending until it does.
            r.setdefault("_pending", {})["freight_revenue"] = {str(ry): round(cur, 1)}
            r["sources"].insert(0, [f"Alaska Railroad, {ry} annual report (freight revenue)", report])
            pc.checked(PAGE, r, "annual_report", str(ry))
            pc.resolve_review(key)
            changed = True
            print(f"Railroad: {ry} freight revenue ${cur:.1f}M from the annual report.")
    elif ry:
        print(f"Railroad: no {ry} annual report yet.")
    pend = (r.get("_pending") or {}).get("freight_revenue") or {}
    for y, v in list(pend.items()):
        if y in r["years"] and r["tons"][r["years"].index(y)] is not None:
            r["freight_revenue"][r["years"].index(y)] = v
            del pend[y]
            changed = True
    if r.get("_pending") is not None and not pend:
        r.pop("_pending")
    if changed:
        r["_about"] = ("Alaska Railroad annual freight. Updated automatically by scripts/fetch_railroad_annual.py when ARRC "
                       "posts its annual report (about April) and freight fact sheet (spring); edit by hand only if it flags an edition. "
                       "Tons are thousands of short tons; revenue is $ millions.")
        pc.save_manual(PAGE, r)


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.exit(f"Railroad annual: {e}")
