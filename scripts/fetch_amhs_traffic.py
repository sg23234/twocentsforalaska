"""AMHS annual traffic (passengers, vehicles and port departures), from the Annual Traffic Volume Report.

AMHS posts one report a year for the calendar year before, usually in the spring, at
dot.alaska.gov/amhs/reports.shtml (atvr_<year>.pdf). Its Historical Traffic table has a
line per year: YEAR SOUTHEAST SOUTHWEST TOTAL for passengers, then the same for vehicles.
This reads that table, checks that the years already on file still match, and updates
years / passengers / vehicles / regions / departures in data/manual/amhs.json.

Port departures are the sum of the report's Southeast and Southwest Port Departures tables:
a row per port, a column per year, and a total row. They are written only if every port row
is complete, the ports add up to the printed total in every year, and the years already on
file match. Otherwise departures stay as they are and the report is flagged for a hand update.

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


def parse_departures(txt, region):
    """{year: departures} for one region ("Southeast" or "Southwest"), from the page holding its
    Port Departures table. Raises ValueError if the table isn't found or doesn't add up."""
    title = re.compile(rf"{region}\s+Port\s+Departures", re.I)
    why = "table not found"
    for page in txt.split("\f"):
        if not title.search(page):
            continue
        years, ports, total = None, {}, None
        for line in page[title.search(page).start():].splitlines()[1:]:
            found = re.findall(r"\b20\d\d\b", line)
            if years is None:
                if len(found) >= 5 and [int(y) for y in found] == list(range(int(found[0]), int(found[0]) + len(found))):
                    years = found
                continue
            m = re.match(rf"\s*(\D+?)\s+((?:(?:{pc.NUM}|[-–—])\s*)+)$", line)
            if not m:
                continue
            cells = m.group(2).split()
            if len(cells) != len(years):
                why = f"row '{m.group(1)}' has {len(cells)} values for {len(years)} years"
                break
            vals = [0 if c in "-–—" else int(pc.num(c)) for c in cells]
            if re.search(r"\btotal\b", m.group(1), re.I):
                total = vals
                break
            ports[m.group(1)] = vals
        if total is None:
            continue
        sums = [sum(v) for v in zip(*ports.values())]
        if sums != total:
            why = "ports don't add up to the printed total"
            continue
        return dict(zip(years, total))
    raise ValueError(f"{region} port departures: {why}")


def update_departures(am, txt, year):
    """Add the report's port departures to am["departures"], or raise ValueError and leave it alone."""
    se, sw = parse_departures(txt, "Southeast"), parse_departures(txt, "Southwest")
    if str(year) not in se or str(year) not in sw:
        raise ValueError(f"port departures tables have no {year} column")
    dep = am["departures"]
    on_file = dict(zip(dep["years"], zip(dep["southeast"], dep["southwest"])))
    overlap = [y for y in se if y in sw and y in on_file and y != str(year)]
    if not overlap or not all(pc.agree(on_file[y], (se[y], sw[y]), tol=0.01) for y in overlap):
        raise ValueError("earlier years' port departures don't match the figures on file")
    for y in sorted(set(se) & set(sw)):
        pc.upsert_year(dep["years"], {"southeast": dep["southeast"], "southwest": dep["southwest"]}, y,
                       {"southeast": se[y], "southwest": sw[y]})


def main():
    am = pc.load_manual(PAGE)
    year, url = newest_report()
    have = int(am["years"][-1])
    if year <= have:
        print(f"AMHS traffic: newest report is {year}; already have {have}.")
        return
    key = f"atvr-{year}"
    txt = pc.pdf_text(url)
    rows = parse(txt)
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
    try:
        update_departures(am, txt, year)
        dep_problem = None
    except ValueError as e:
        dep_problem = str(e)
    pc.checked(PAGE, am, "atvr", str(year))
    pc.save_manual(PAGE, am)
    pc.resolve_review(key)
    if dep_problem:
        pc.needs_review(f"atvr-{year}-detail", PAGE, f"AMHS {year} port departures", url,
                        f"passenger and vehicle totals for {year} were updated automatically, but port departures "
                        f"need a hand update from this report ({dep_problem})")
    dep = am["departures"]
    print(f"AMHS traffic: {year}: {r1[2]:,} passengers, {r1[5]:,} vehicles; "
          f"port departures through {dep['years'][-1]}: {dep['southeast'][-1] + dep['southwest'][-1]:,}.")


if __name__ == "__main__":
    try:
        main()
    except Exception as e:
        sys.exit(f"AMHS traffic: {e}")
