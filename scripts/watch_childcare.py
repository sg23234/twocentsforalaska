"""Watch for a new Alaska Child Care Market Price Survey (Rent and childcare for young workers page).

The state's Child Care Program Office runs the survey every two to three years (2017,
2019, 2021, 2023, ...); UAA's Institute of Social and Economic Research writes the report.
The page uses the toddler 75th-percentile prices from one table of the report, which
has no machine-readable version and whose table numbers change between editions, so
this script doesn't read the numbers. It looks for a report newer than the one in
data/manual/young-worker.json and, when it finds one, flags it for a hand update
(the workflow turns that into a GitHub issue with the link).

Rent, wages and fares on the page are already refreshed by their own fetchers.

Usage:  python3 scripts/watch_childcare.py
"""
import re
import sys

import pubcheck as pc

PAGES = [
    "https://health.alaska.gov/en/topics/child-care/forms-guidance-publications/child-care-reports-updates/",
    "https://www.threadalaska.org/learn-and-grow/blog",
    "https://content.govdelivery.com/accounts/AKDHSS/bulletins",
]
PAGE = "young-worker"


def main():
    yw = pc.load_manual(PAGE)
    have = int(yw["childcare"]["year"])
    hits, errors = [], 0
    for p in PAGES:
        try:
            page = pc.text(p)
        except Exception as e:
            errors += 1
            print(f"  could not read {p}: {e}", file=sys.stderr)
            continue
        for label, url in pc.links(page, p):
            s = f"{label} {url}"
            if re.search(r"market[\s_-]*(price|rate)[\s_-]*survey|\bMPS\b", s, re.I):
                ys = [int(y) for y in re.findall(r"(?<!\d)(20[2-9]\d)(?!\d)", s)]
                # report titles carry the survey year; a later year in the URL is usually the upload date
                if ys and min(ys) > have:
                    hits.append((min(ys), label or url, url))
    if errors == len(PAGES):
        sys.exit("Child care survey watch: none of the pages could be read")
    if not hits:
        print(f"Child care survey watch: nothing newer than the {have} survey.")
        return
    year, label, url = max(hits)
    pc.needs_review(f"childcare-mps-{year}", PAGE, f"Alaska Child Care Market Price Survey {year}", url,
                    f"a survey newer than {have} appears to be out ('{label[:120]}'); replace 'childcare' in "
                    "data/manual/young-worker.json with its toddler 75th-percentile prices by area")


if __name__ == "__main__":
    main()
