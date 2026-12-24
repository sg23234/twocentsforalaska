"""Federal awards to every state for the newest settled federal fiscal year -> site/data/federal-awards.json.

Source: USAspending.gov, /api/v2/recipient/state/awards/<fips>/ (the numbers behind its state
profile pages; awards are counted where the recipient is). Used on /visuals/ to compare Alaska
with the U.S. per resident. The U.S. figure is the 50 states and D.C. added up, so both sides
of the comparison are counted the same way.

A federal fiscal year ends September 30, but defense contracts reach USAspending 90 days late
and other awards keep being corrected, so a year is used from the following April 1. Loans are
their cost to the government, not the amount lent. A run that can't read every state leaves
the old file alone and fails.
"""
import json
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "federal-awards.json"
TYPES = {"contracts": "contracts", "grants": "grants", "direct_payments": "direct_payments",
         "other_financial_assistance": "other", "loans": "loans"}
FIPS = dict(AL="01", AK="02", AZ="04", AR="05", CA="06", CO="08", CT="09", DE="10", DC="11", FL="12", GA="13", HI="15",
            ID="16", IL="17", IN="18", IA="19", KS="20", KY="21", LA="22", ME="23", MD="24", MA="25", MI="26", MN="27",
            MS="28", MO="29", MT="30", NE="31", NV="32", NH="33", NJ="34", NM="35", NY="36", NC="37", ND="38", OH="39",
            OK="40", OR="41", PA="42", RI="44", SC="45", SD="46", TN="47", TX="48", UT="49", VT="50", VA="51", WA="53",
            WV="54", WI="55", WY="56")


def settled_year(today):
    """The newest federal fiscal year that ended at least six months ago."""
    return today.year - 1 if today.month >= 4 else today.year - 2


def fetch(fips, fy):
    url = f"https://api.usaspending.gov/api/v2/recipient/state/awards/{fips}/?year={fy}"
    for attempt in range(4):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers={"User-Agent": "data refresh script"}), timeout=60) as r:
                rows = {x["type"]: x.get("amount") or 0 for x in json.load(r)}
            if not rows.get("grants") or not rows.get("contracts"):
                raise ValueError("no grants or contracts in the answer")
            return {name: round(rows.get(t, 0) / 1e6, 1) for t, name in TYPES.items()}
        except Exception as e:
            err = e
            time.sleep(5 * (attempt + 1))
    raise RuntimeError(f"FIPS {fips}: {err}")


def main():
    fy = settled_year(date.today())
    try:
        states = {st: fetch(f, fy) for st, f in FIPS.items()}
    except RuntimeError as e:
        print(f"::error::federal-awards {e}")
        sys.exit(1)
    OUT.write_text(json.dumps({"source": "USAspending.gov state profiles", "units": "millions of dollars",
                               "fiscal_year": fy, "states": states}, indent=1) + "\n")
    print(f"federal-awards: FY{fy}, {len(states)} states")


if __name__ == "__main__":
    main()
