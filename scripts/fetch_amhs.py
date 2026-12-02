"""Alaska Marine Highway System fleet status and service notices, checked daily.

Reads two AMHS pages:
  * the Fleet Status page, one heading per vessel in the form "MV Name | Status"
    followed by a line on where it is or what it serves
  * the AMHS home page, whose "Service Notice: ..." items announce cancellations,
    repairs and schedule changes

A vessel the fleet page lists as in service counts as disrupted when a service notice
names it and talks about cancellations, repairs or being out of service, unless the
notice gives a resume date that has already passed.

Writes site/data/amhs-fleet.json:
  checked        when this ran (UTC)
  fleet_updated  the fleet page's own "Last Update" date
  vessels        [{name, status, kind, note, disrupted}]  kind: service|shipyard|layup|out|other
  notices        [{title, text, vessels}]
  series         operating, in_service, active_fleet (not laid up), fleet: one value per day

If the fleet page can't be read or parsed, the file is left as it was and the script
exits with an error. If only the notices fail, last run's notices are kept.

Usage:  python3 scripts/fetch_amhs.py
        AMHS_LOCAL=dir python3 scripts/fetch_amhs.py   # read fleet.html, home.html (testing)
"""
import html
import json
import os
import re
import sys
import time
import urllib.request
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "site" / "data" / "amhs-fleet.json"
FLEET_URL = "https://dot.alaska.gov/amhs/fleet/fleet_status.shtml"
HOME_URL = "https://dot.alaska.gov/amhs/index.shtml"
UA = {"User-Agent": "twocentsforalaska.org data refresh (github.com/sg23234/twocentsforalaska)"}
AKT = timezone(timedelta(hours=-9))
MONTHS = {m: i + 1 for i, m in enumerate(["january", "february", "march", "april", "may", "june", "july",
                                          "august", "september", "october", "november", "december"])}
WHY = re.compile(r"out of service|lay ?up|laid up|overhaul|shipyard|dockside|dry ?dock|repair|crew quarters", re.I)
MON3 = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
DATE = re.compile(r"\b(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:\s*[\u2013\u2014-]\s*(\d{1,2}))?(?:,?\s+(\d{4}))?", re.I)
BAD = re.compile(r"cancel|repair|out of service|mechanical|delay|unavailable|not sail", re.I)


def get(url, local_name, tries=3):
    local = os.environ.get("AMHS_LOCAL")
    if local:
        return (Path(local) / local_name).read_text(encoding="utf-8", errors="replace")
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=60) as r:
                return r.read().decode("utf-8", errors="replace")
        except Exception:
            if attempt == tries - 1:
                raise
            time.sleep(8 * (attempt + 1))


def clean(s):
    s = re.sub(r"<(script|style)\b.*?</\1>", " ", s, flags=re.S | re.I)
    s = re.sub(r"<[^>]+>", " ", s)
    s = html.unescape(s).replace("\xa0", " ")
    return re.sub(r"\s+", " ", s).strip()


def kind_of(status):
    s = status.lower()
    if "out of service" in s:
        return "out"
    if "service" in s:
        return "service"
    if "overhaul" in s or "shipyard" in s or "dry" in s:
        return "shipyard"
    if "layup" in s or "lay-up" in s or "lay up" in s:
        return "layup"
    return "other"


def tidy_note(note, kind):
    """The fleet page leaves old text in place (e.g. last year's overhaul under a ship now in service).
    For a ship in service, keep the route description and stop at the first sentence about a shipyard
    period or a dated event."""
    if kind != "service":
        return note[:240]
    keep = []
    for sent in re.split(r"(?<=\.)\s+", note):
        if keep and (WHY.search(sent) or re.search(r"\b20\d\d\b", sent)):
            break
        keep.append(sent)
    return " ".join(keep)


def parse_fleet(page):
    m = re.search(r"Last Update\s*:?\s*-?\s*(\d{1,2})[-/](\d{1,2})[-/](\d{2,4})", clean(page), re.I)
    updated = None
    if m:
        y = int(m.group(3)) + (2000 if len(m.group(3)) == 2 else 0)
        updated = f"{y:04d}-{int(m.group(1)):02d}-{int(m.group(2)):02d}"
    vessels = []
    for head, chunk in re.findall(r"<h2\b[^>]*>(.*?)</h2>(.*?)(?=<h2\b|\Z)", page, flags=re.S | re.I):
        t = clean(head)
        if "|" not in t:
            continue
        name, status = (x.strip() for x in t.split("|", 1))
        name = re.sub(r"^(M\s*/\s*V|MV|F\s*/\s*V)\s+", "", name, flags=re.I).strip()
        status = re.sub(r"^currently\s+", "", status, flags=re.I).strip()
        status = status[:1].upper() + status[1:]
        lis = [re.sub(r"^[–—\-\s]+", "", clean(x)) for x in re.findall(r"<li\b[^>]*>(.*?)</li>", chunk, flags=re.S | re.I)]
        lis = [x for x in lis if x]
        kind = kind_of(status)
        # for a ship that isn't sailing, prefer the line that says why (the page keeps old route lines too)
        why = [x for x in lis if WHY.search(x)] if kind != "service" else []
        note = (why or lis or [""])[0]
        note = re.sub(r"^currently providing services? to (the communities of )?", "Serves ", note, flags=re.I)
        note = re.sub(r"^currently providing services? from ", "Runs from ", note, flags=re.I)
        vessels.append({"name": name, "status": status, "kind": kind, "note": tidy_note(note, kind)})
    return updated, vessels


def parse_notices(page):
    out = []
    for head, chunk in re.findall(r"<h[2-4]\b[^>]*>(.*?)</h[2-4]>(.*?)(?=<h[1-4]\b|\Z)", page, flags=re.S | re.I):
        t = clean(head)
        if not re.match(r"service (notice|advisory|alert)", t, re.I):
            continue
        paras = [clean(p) for p in re.findall(r"<p\b[^>]*>(.*?)</p>", chunk, flags=re.S | re.I)]
        text = " ".join(p for p in paras if p) or clean(chunk)
        out.append({"title": re.sub(r"^service (notice|advisory|alert)\s*:\s*", "", t, flags=re.I), "text": text[:600]})
    return out


def resume_date(text):
    """The date a notice says service resumes, if it names one."""
    m = re.search(r"resum\w*[^.]{0,80}?(january|february|march|april|may|june|july|august|september|october|november|december)\s+(\d{1,2}),?\s+(\d{4})", text, re.I)
    return date(int(m.group(3)), MONTHS[m.group(1).lower()], int(m.group(2))) if m else None


def dates_in(text, today):
    """Every calendar date a notice mentions (a range counts by its last day); a missing year is the nearest one."""
    out = []
    for m in DATE.finditer(text):
        mo, d = MON3[m.group(1).lower()[:3]], int(m.group(3) or m.group(2))
        y = int(m.group(4)) if m.group(4) else today.year
        try:
            x = date(y, mo, d)
        except ValueError:
            continue
        if not m.group(4) and (x - today).days < -180:
            x = date(y + 1, mo, d)
        out.append(x)
    return out


def main():
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    today = datetime.now(AKT).date()
    try:
        updated, vessels = parse_fleet(get(FLEET_URL, "fleet.html"))
    except Exception as e:
        sys.exit(f"Fleet status page could not be read: {e}")
    if len(vessels) < 4:
        sys.exit(f"Fleet status page parsed to {len(vessels)} vessels; leaving {OUT.name} unchanged.")
    try:
        notices = parse_notices(get(HOME_URL, "home.html"))
        notice_note = ""
    except Exception as e:
        print(f"Service notices could not be read ({e}); keeping last run's.", file=sys.stderr)
        notices, notice_note = old.get("notices", []), "kept from last run"
    names = [v["name"] for v in vessels]
    for n in notices:
        blob = n["title"] + " " + n["text"]
        n["vessels"] = [x for x in names if re.search(r"\b" + re.escape(x) + r"\b", blob, re.I)]
        r = resume_date(blob)
        ds = dates_in(blob, today)
        n["resumes"] = r.isoformat() if r else None
        n["through"] = max(ds).isoformat() if ds else None
        # a disruption notice counts while it names a vessel and hasn't run out: past its resume
        # date, or (with no resume date) past the last date it mentions
        expired = (r <= today) if r else bool(ds) and max(ds) < today
        n["active"] = bool(n["vessels"]) and bool(BAD.search(blob)) and not expired
    for v in vessels:
        v["disrupted"] = v["kind"] == "service" and any(v["name"] in n["vessels"] and n["active"] for n in notices)
    counts = {"operating": sum(v["kind"] == "service" and not v["disrupted"] for v in vessels),
              "in_service": sum(v["kind"] == "service" for v in vessels),
              "active_fleet": sum(v["kind"] != "layup" for v in vessels),
              "fleet": len(vessels)}
    labels = {"operating": "Vessels operating (in service, no active disruption notice)",
              "in_service": "Vessels listed in service on the AMHS fleet page",
              "active_fleet": "Vessels not laid up (in service, in the shipyard or out of service)", "fleet": "Vessels on the AMHS fleet page"}
    series = old.get("series", {})
    day = today.isoformat()
    for k, val in counts.items():
        s = series.get(k) or {"label": labels[k], "units": "vessels", "freq": "daily", "kind": "level", "dates": [], "values": []}
        if s["dates"] and s["dates"][-1] == day:
            s["values"][-1] = val
        else:
            s["dates"].append(day)
            s["values"].append(val)
        s["dates"], s["values"] = s["dates"][-730:], s["values"][-730:]
        series[k] = s
    out = {"checked": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%MZ"), "source": FLEET_URL,
           "fleet_updated": updated, "notices_note": notice_note, "vessels": vessels, "notices": notices, "series": series}
    OUT.write_text(json.dumps(out, indent=1, ensure_ascii=False) + "\n")
    for v in vessels:
        print(f"  {v['name']}: {v['status']} ({v['kind']}){' DISRUPTED' if v['disrupted'] else ''} | {v['note'][:90]}")
    for n in notices:
        print(f"  notice: {n['title'][:80]} | vessels={n['vessels']} resumes={n['resumes']} through={n['through']} active={n['active']}")
    print(f"AMHS: {counts['operating']} operating, {counts['in_service']} in service of {counts['fleet']}; "
          f"{sum(n['active'] for n in notices)} active notices; fleet page updated {updated}.")


if __name__ == "__main__":
    main()
