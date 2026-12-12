"""AMHS annual traffic (passengers and vehicles), from the Annual Traffic Volume Report.

AMHS posts one report a year for the calendar year before, usually in the spring, at
dot.alaska.gov/amhs/reports.shtml (atvr_<year>.pdf). Its Historical Traffic table has a
line per year: YEAR SOUTHEAST SOUTHWEST TOTAL for passengers, then the same for vehicles.
This reads that table, checks that the years already on file still match, and updates
years / passengers / vehicles / regions in data/manual/amhs.json.

Port departures and the corridor table come from the report's vessel and port tables,
which don't parse reliably; when a new report is read, those are flagged for a hand update.

Usage:  python3 scripts/fetch_amhs_traffic.py
"""
import re
import sys

import pubcheck as pc

REPORTS = "https://dot.alaska.gov/amhs/reports.shtml"
PAGE = "amhs"
ROW = re.compile(r"^\s*(20\d\d|19\d\d)\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s+\1\s+([\d,]+)\s+([\d,]+)\s+([\d,]+)\s*$", re.M)


def newest_report():
    best = None
    for label, url in pc.links(pc.text(REPORTS), REPORTS):
        m = re.search(r"/ATVR/atvr_(\d{2,4})\.pdf$", url, re.I)
        if m:
            y = int(m.group(1)) + (2000 if len(m.group(1)) == 2 else 0)
            best = max(best or (0, ""), (y, url))
    if not best:
        raise RuntimeError("no Annual Traffic Volume Report linked on the AMHS reports page")
    return best


def parse(txt):
    """{year: (se_pax, sw_pax, pax, se_veh, sw_veh, veh)} from the Historical Traffic table."""
    out = {}
    for m in ROW.finditer(txt):
        v = [int(pc.num(x)) for x in m.groups()[1:]]
        if v[0] + v[1] == v[2] and v[3] + v[4] == v[5]:
            out[m.group(1)] = tuple(v)
    return out


def main():
    am = pc.load_manual(PAGE)
    year, url = newest_report()
    have = int(am["years"][-1])
    if year <= have:
        print(f"AMHS traffic: newest report is {year}; already have {have}.")
        return
    key = f"atvr-{year}"
    rows = parse(pc.pdf_text(url))
    if str(year) not in rows:
        pc.needs_review(key, PAGE, f"AMHS Annual Traffic Volume Report {year}", url,
                        "the report is posted but its Historical Traffic table couldn't be read")
        return
    on_file = dict(zip(am["years"], zip(am["passengers"], am["vehicles"])))
    overlap = [y for y in rows if y in on_file and y != str(year)]
    if not overlap or not all(pc.agree(on_file[y], (rows[y][2], rows[y][5]), tol=0.01) for y in overlap):
        pc.needs_review(key, PAGE, f"AMHS Annual Traffic Volume Report {year}", url,
                        "earlier years in the new report don't match the figures on file")
        return
    for y in sorted(rows):
        r = rows[y]
        pc.upsert_year(am["years"], {"passengers": am["passengers"], "vehicles": am["vehicles"]}, y,
                       {"passengers": r[2], "vehicles": r[5]})
    reg = am.setdefault("regions", {})
    r0, r1 = rows.get(str(year - 1)), rows[str(year)]
    reg["years"] = [str(year - 1), str(year)]
    reg["southeast"] = {"passengers": [r0[0] if r0 else None, r1[0]], "vehicles": [r0[3] if r0 else None, r1[3]]}
    reg["southwest"] = {"passengers": [r0[1] if r0 else None, r1[1]], "vehicles": [r0[4] if r0 else None, r1[4]]}
    am["source"] = f"Alaska Marine Highway System, Annual Traffic Volume Report {year}"
    am["url"] = url
    pc.checked(PAGE, am, "atvr", str(year))
    pc.save_manual(PAGE, am)
    pc.resolve_review(key)
    pc.needs_review(f"atvr-{year}-detail", PAGE, f"AMHS {year} port departures and corridors", url,
                    f"passenger and vehicle totals for {year} were updated automatically; port departures, "
                    "ports with traffic and the corridor table still need a hand update from this report")
    print(f"AMHS traffic: {year}: {r1[2]:,} passengers, {r1[5]:,} vehicles.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.exit(f"AMHS traffic: {e}")
