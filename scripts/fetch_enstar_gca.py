"""Enstar's Gas Cost Adjustment (its average cost of gas), for the Railbelt natural gas page.

Enstar files its GCA with the Regulatory Commission of Alaska each spring and the new
rate takes effect July 1 (the RCA can approve a mid-year change). Enstar's Rates &
Regulatory page shows the rate in force, e.g. "Current Rates: Effective July 1, 2026"
and, in each rate table, "GCA | $1.08659 per CCF". The page shows dollars per CCF;
the site keeps dollars per Mcf (x10). A new effective date adds a row to gca.rows in
data/manual/natural-gas.json; a changed rate for the same date replaces it.

Usage:  python3 scripts/fetch_enstar_gca.py
"""
import html as htmllib
import re
import sys
from datetime import datetime

import pubcheck as pc

URL = "https://www.enstarnaturalgas.com/rates-regulatory/"
PAGE = "natural-gas"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]


def parse(page):
    t = re.sub(r"\s+", " ", htmllib.unescape(re.sub(r"<[^>]+>", " ", page)))
    eff = re.search(r"Effective\s+(" + "|".join(MONTHS) + r")\s+(\d{1,2}),?\s+(20\d\d)", t, re.I)
    rates = [float(x) for x in re.findall(r"\bGCA\b[^$]{0,40}\$\s*(\d+\.\d{3,6})\s*(?:per|/)\s*CCF", t, re.I)]
    if not eff or not rates:
        return None
    if len(set(rates)) > 1:   # the classes share one GCA today; if they ever differ, use the residential (first) one
        print(f"  GCA differs by rate class: {sorted(set(rates))}; using {rates[0]}", file=sys.stderr)
    month = MONTHS.index(eff.group(1).lower()) + 1
    return f"{eff.group(3)}-{month:02d}", int(eff.group(3)), month, round(rates[0] * 10, 4)


def period(year, month):
    """GCA years run July to June: '2026–27'. A mid-year change is labeled by its start month."""
    if month == 7:
        return f"{year}–{str(year + 1)[-2:]}"
    return f"From {datetime(year, month, 1):%b %Y}"


def main():
    ng = pc.load_manual(PAGE)
    rows = ng["gca"]["rows"]
    got = parse(pc.text(URL))
    if not got:
        pc.needs_review("enstar-gca-parse", PAGE, "Enstar Gas Cost Adjustment", URL,
                        "the Rates & Regulatory page no longer shows 'Effective <date>' and 'GCA ... per CCF' in a form the fetcher reads")
        sys.exit("Enstar GCA: page format not recognized")
    start, year, month, mcf = got
    if not 3 < mcf < 40:
        sys.exit(f"Enstar GCA: ${mcf}/Mcf is outside the plausible range; leaving the file alone")
    cur = next((r for r in rows if r["start"] == start), None)
    if cur and abs(cur["value"] - mcf) < 1e-4:
        print(f"Enstar GCA: ${mcf}/Mcf effective {start}, already on file.")
        return
    if rows and start < rows[-1]["start"]:
        print(f"Enstar GCA: page shows {start}, older than the {rows[-1]['start']} on file; leaving it.")
        return
    if cur:
        cur["value"] = mcf
    else:
        rows.append({"period": period(year, month), "start": start, "value": mcf})
    rows.sort(key=lambda r: r["start"])
    ng["as_of"] = datetime.now().strftime("%b %-d, %Y")
    ng["gca"]["source"] = ("Enstar's Rates & Regulatory page (current GCA, read automatically) and tariff filings "
                           "with the Regulatory Commission of Alaska (TA345-4, TA355-4)")
    pc.checked(PAGE, ng, "enstar_gca", start)
    pc.save_manual(PAGE, ng)
    pc.resolve_review("enstar-gca-parse")
    print(f"Enstar GCA: ${mcf}/Mcf effective {start} ({'updated' if cur else 'new row'}).")


if __name__ == "__main__":
    try:
        main()
    except SystemExit:
        raise
    except Exception as e:
        sys.exit(f"Enstar GCA: {e}")
