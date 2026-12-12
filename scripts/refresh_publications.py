"""Run the fetchers for hand-kept pages on a schedule that follows each source.

The workflow (refresh-publications.yml) calls this every Tuesday. Each source below is
checked weekly while a new edition is likely and on the first Tuesday of the month the
rest of the year, so a release is picked up within a week in season and within a
month otherwise:

  source                         publishes                                  checked
  AIAS cargo dashboard (ANC/FAI)  monthly, ~2-3 months behind                every week
  AIAS half-year cargo report     twice a year                               every week
  FAA all-cargo landed weight     prelim. June, final late Aug-Sep           weekly Jun-Oct
  ACI cargo rankings (Wikipedia)  prelim. April, final mid-year              weekly Apr-Aug
  AMHS Annual Traffic Volume Rpt  once a year, spring                        weekly Mar-Aug
  Alaska Railroad annual report   about Mar 31; freight fact sheet spring    weekly Mar-Jun
  Enstar Gas Cost Adjustment      filed in May, effective July 1             weekly Apr-Aug
  Child Care Market Price Survey  every 2-3 years                            monthly
  Urban Alaska food CPI (BLS)     monthly, mid-month                         Tuesdays between the 9th and 22nd

Usage:  python3 scripts/refresh_publications.py            (what's due today)
        python3 scripts/refresh_publications.py --all      (everything)
        python3 scripts/refresh_publications.py faa enstar (just these)
"""
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
AK = timezone(timedelta(hours=-9))

# name: (command, months checked weekly (None = every week), page)
JOBS = {
    "aias-monthly":  (["fetch_air_cargo.py", "monthly"], None, "air-cargo"),
    "aias-halfyear": (["fetch_air_cargo.py", "halfyear"], None, "air-cargo"),
    "faa":           (["fetch_air_cargo.py", "faa"], {6, 7, 8, 9, 10}, "air-cargo"),
    "aci":           (["fetch_air_cargo.py", "aci"], {4, 5, 6, 7, 8}, "air-cargo"),
    "amhs":          (["fetch_amhs_traffic.py"], {3, 4, 5, 6, 7, 8}, "amhs"),
    "railroad":      (["fetch_railroad_annual.py"], {3, 4, 5, 6}, "railroad-freight"),
    "enstar":        (["fetch_enstar_gca.py"], {4, 5, 6, 7, 8}, "natural-gas"),
    "childcare":     (["watch_childcare.py"], set(), "young-worker-costs"),
    "grocery-cpi":   (["fetch_data.py", "cost-of-living"], "mid-month", "grocery-basket"),
}


def due(name, today):
    weekly = JOBS[name][1]
    if weekly == "mid-month":
        return 9 <= today.day <= 22
    return weekly is None or today.month in weekly or today.day <= 7


def main(argv):
    today = datetime.now(AK).date()
    if "--all" in argv:
        names = list(JOBS)
    elif argv:
        names = [a for a in argv if a in JOBS]
    else:
        names = [n for n in JOBS if due(n, today)]
    print(f"{today}: running {', '.join(names) or 'nothing'}")
    failed = []
    for n in names:
        cmd, _, page = JOBS[n]
        print(f"\n== {n} ({page})", flush=True)
        r = subprocess.run([sys.executable, str(HERE / cmd[0]), *cmd[1:]], cwd=HERE.parent)
        if r.returncode:
            failed.append(n)
    if failed:
        print(f"::error::Failed: {', '.join(failed)}. Each failure leaves that page's last data in place.")
        sys.exit(1)


if __name__ == "__main__":
    main(sys.argv[1:])
