"""Don Young Port of Alaska tonnage, found and read automatically.

Three sources, all PDFs, all public:
  1. Ten-year dock tonnage report (annual), linked from the port's Tonnage Summary page.
     Gives full-year tonnage by commodity.
  2. Anchorage Port Commission meeting packets/agendas, linked from the commission
     meetings page (every couple of months). Each has "TONNAGE REPORT - Annual
     Comparison @ m/d/yyyy": year-to-date tonnage by commodity for five years.
  3. The Municipality's quarterly Performance. Value. Results. (PVR) report for the
     port, at a predictable muni.org address. Same five-year year-to-date table.

The newest year-to-date table from (2) or (3) and the newest annual report from (1)
are written to site/data/port.json. build_pages.py prefers them over the hand-kept
figures in manual/port-tonnage.json.

Usage:  python3 scripts/fetch_port.py
        PORT_LOCAL=dir python3 scripts/fetch_port.py   # parse *.txt files in dir (testing)
"""
import io
import json
import os
import re
import sys
import time
import urllib.parse
import urllib.request
from datetime import date, timedelta
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "site" / "data" / "port.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; twocentsforalaska.org data refresh; +https://twocentsforalaska.org)",
      "Accept": "text/html,application/pdf,*/*;q=0.8", "Accept-Language": "en-US,en;q=0.9"}
SUMMARY = "https://www.portofalaska.com/business/ten-year-tonnage-summary/"
MEETINGS = "https://www.portofalaska.com/about-us/port-commission/commission-meeting-minutes/"
PVR = "https://www.muni.org/Departments/Mayor/Documents/PVRs/{y}%20PVRs/{y}%20Q{q}%20PVRs/{y}%20{q}Q%20PVR%20Port%20for%20Web.pdf"
MONTHS = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october", "november", "december"]
LABELS = {  # key -> how the page names it
    "dock": "Fuel, dockside", "shore": "Fuel, shoreside", "vessel": "Fuel, vessel fueling",
    "containers": "Containers & trailers", "bulk": "Cement / dry bulk", "freight": "Other freight", "vehicles": "Vehicles"}
NUM = r"(?:\(?[\d,]+\)?|-|–|—)"


def get(url, tries=3):
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=90) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code in (403, 404, 410):
                raise
            if attempt == tries - 1:
                raise
        except Exception:
            if attempt == tries - 1:
                raise
        time.sleep(6 * (attempt + 1))


def pdf_text(raw):
    try:
        import pdfplumber
        with pdfplumber.open(io.BytesIO(raw)) as pdf:
            return "\n".join((p.extract_text() or "") for p in pdf.pages)
    except ImportError:
        from pypdf import PdfReader
        return "\n".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(raw)).pages)


def links(page_url, pattern):
    html = get(page_url).decode("utf-8", "replace")
    out = []
    for href in re.findall(r'href="([^"]+)"', html):
        u = urllib.parse.urljoin(page_url, href)
        if re.search(pattern, u, re.I) and u not in out:
            out.append(u)
    return out


def key_of(label):
    l = label.lower()
    if re.search(r"barge|ship\b|ships|tanker|arrival|call", l):
        return None
    if re.search(r"^total", l):
        return "total"
    if re.search(r"van|container", l):
        return "containers"
    if "petroleum" in l or "fuel" in l:
        if "dock" in l or "bulk" in l:
            return "dock"
        if "shore" in l:
            return "shore"
        if "nos" in l or "vessel" in l:
            return "vessel"
        return None
    if re.search(r"dry bulk|cement", l):
        return "bulk"
    if "freight" in l:
        return "freight"
    if "vehicle" in l:
        return "vehicles"
    return None


def nums(s):
    out = []
    for t in s.split():
        t = t.strip("()")
        out.append(0.0 if t in ("-", "–", "—", "") else float(t.replace(",", "")))
    return out


GOOD = re.compile(r"^(?:\d{1,3}(?:,\d{3})*|[-–—])$")


def split_n(tokens, n):
    """PDF text sometimes breaks a number with a stray space ("1 ,856,481", "1 99,526").
    Rejoin adjacent pieces so the row has exactly n well-formed numbers, if possible."""
    if len(tokens) < n:
        return None
    memo = {}

    def go(i, k):
        if (i, k) in memo:
            return memo[(i, k)]
        if k == 0:
            return [] if i == len(tokens) else None
        for j in range(i + 1, min(len(tokens), i + 4) + 1):
            piece = "".join(tokens[i:j])
            if GOOD.match(piece):
                rest = go(j, k - 1)
                if rest is not None:
                    memo[(i, k)] = [piece] + rest
                    return memo[(i, k)]
        memo[(i, k)] = None
        return None
    return go(0, n)


def rows_in(section, n):
    rows = {}
    rx = re.compile(r"^\s*([A-Za-z][A-Za-z ,/&\-\.\(\)]*?)\s*:?\s+([\d,\-–—()][\d,\-–—() ]*)$")
    for line in section.splitlines():
        m = rx.match(line.strip())
        if not m:
            continue
        k = key_of(m.group(1))
        if not k or k in rows:
            continue
        toks = [t.strip("()") for t in m.group(2).split() if t.strip("()")]
        parts = split_n(toks, n)
        if parts:
            rows[k] = nums(" ".join(parts))
    return rows


def parse_ytd(text):
    """Five-year year-to-date table from a commission packet or a PVR. Returns dict or None."""
    t = text.replace(" ", " ")
    m = re.search(r"Annual Comparison\s*@\s*(\d{1,2})/(\d{1,2})/(\d{4}|\d{2})\b", t, re.I)
    if m:
        yy = int(m.group(3))
        as_of = date(yy + 2000 if yy < 100 else yy, int(m.group(1)), int(m.group(2)))
        start, order = m.start(), "desc"
    else:
        m = re.search(r"Tonnage[^\n]{0,80}\n?[^\n]{0,40}?(" + "|".join(MONTHS) + r")\s+(\d{4})\s*[-–]\s*(\d{4})", t, re.I)
        if not m:
            return None
        mo, y = MONTHS.index(m.group(1).lower()) + 1, int(m.group(3))
        as_of = (date(y + (mo == 12), mo % 12 + 1, 1) - timedelta(days=1))
        start, order = max(0, m.start() - 1500), "asc"
    end = len(t)
    for stop in ("Budget to YTD", "Vessel Arrival", "Port Call", "Performance Measure #2", "Performance Measures #2", "Net Operating"):
        i = t.find(stop, m.end())
        if i != -1:
            end = min(end, i)
    sec = t[start:min(end, m.end() + 4000)]
    rows = rows_in(sec, 5)
    if "containers" not in rows or max(rows["containers"]) < 1000:
        return None
    ym = re.search(r"\b((?:19|20)\d{2})\s+((?:19|20)\d{2})\s+((?:19|20)\d{2})\s+((?:19|20)\d{2})\s+((?:19|20)\d{2})\b", sec)
    if ym:
        years = [int(x) for x in ym.groups()]
    else:
        y = as_of.year
        years = [y - i for i in range(5)] if order == "desc" else [y - 4 + i for i in range(5)]
    if years[0] > years[-1]:  # oldest first
        years = years[::-1]
        rows = {k: v[::-1] for k, v in rows.items()}
    if years[-1] != as_of.year:
        return None
    total = rows.pop("total", None) or [sum(v[j] for v in rows.values()) for j in range(5)]
    return {"as_of": as_of.isoformat(), "years": [str(y) for y in years], "rows": rows, "total": total}


def parse_annual(text):
    t = text.replace(" ", " ")
    m = re.search(r"COMMODITIES ACROSS FACILITY\s+((?:(?:19|20)\d{2}\s+){9}(?:19|20)\d{2})", t, re.I)
    if not m:
        return None
    years = [int(x) for x in m.group(1).split()]
    sec = t[m.end(): m.end() + 5000]
    rows = rows_in(sec, 10)
    tm = re.search(r"TOTAL TONS\s+([\d,\- ]+)", sec)
    tp = split_n(tm.group(1).split(), 10) if tm else None
    total = nums(" ".join(tp)) if tp else rows.pop("total", None)
    rows.pop("total", None)
    if not total or "containers" not in rows:
        return None
    if years[0] > years[-1]:
        years, total = years[::-1], total[::-1]
        rows = {k: v[::-1] for k, v in rows.items()}
    return {"years": [str(y) for y in years], "rows": rows, "total": total}


def main():
    old = json.loads(OUT.read_text()) if OUT.exists() else {}
    data = {k: v for k, v in old.items()}
    problems, ytds, debug = [], [], []

    def note(u, text):
        """Keep a short look at a document whose table couldn't be read, for the log."""
        i = max(text.find("TONNAGE"), text.find("Tonnage"))
        snip = text[max(0, i - 80): i + 700] if i >= 0 else text[:300]
        debug.append(f"{u.rsplit('/', 1)[-1]} ({len(text)} chars, tonnage at {i}): " + snip.replace("\n", " ⏎ "))
    loc = os.environ.get("PORT_LOCAL")

    def read(url):
        if loc:
            return Path(url).read_text()
        return pdf_text(get(url))

    # ---- 1. annual ten-year report: the newest year in the file name
    try:
        if loc:
            cands = sorted(str(p) for p in Path(loc).glob("annual*.txt"))
        else:
            cands = links(SUMMARY, r"Tonnage.*\.pdf$")
        yr = lambda u: max([int(y) for y in re.findall(r"(20\d{2})", u.rsplit("/", 1)[-1])] or [0])
        cands.sort(key=yr, reverse=True)
        got = None
        for u in cands[:3]:
            a = parse_annual(read(u))
            if a:
                got = dict(a, url=u if not loc else "", source="Port of Alaska, ten-year dock tonnage report")
                break
        if got:
            data["annual"] = got
            print(f"  port annual: {got['years'][0]}-{got['years'][-1]}, {got['years'][-1]} total {got['total'][-1]:,.0f}")
        else:
            problems.append("annual: no ten-year report could be read" + (f" (tried {', '.join(c.rsplit('/', 1)[-1] for c in cands[:3])})" if cands else ""))
    except Exception as e:
        problems.append(f"annual: {type(e).__name__}: {e}")

    # ---- 2. commission packets / agendas (newest few)
    try:
        if loc:
            pk = sorted(str(p) for p in Path(loc).glob("packet*.txt"))
        else:
            pk = [u for u in links(MEETINGS, r"\.pdf$") if re.search(r"packet|agenda", u, re.I) and not re.search(r"minutes", u, re.I)]
        for u in pk[:6]:  # the page lists newest first
            try:
                txt = read(u)
                y = parse_ytd(txt)
                if y:
                    ytds.append(dict(y, url=u if not loc else "", source="Anchorage Port Commission meeting packet"))
                elif "onnage" in txt or "ONNAGE" in txt:
                    note(u, txt)
            except Exception as e:
                print(f"  port: skipped {u.rsplit('/', 1)[-1]}: {type(e).__name__}")
    except Exception as e:
        problems.append(f"commission packets: {type(e).__name__}: {e}")

    # ---- 3. muni quarterly PVRs: this year and last
    pvr_err = []
    if not loc:
        today = date.today()
        for y in (today.year, today.year - 1):
            for q in (4, 3, 2, 1):
                if date(y, 3 * q, 1) > today:
                    continue
                u = PVR.format(y=y, q=q)
                try:
                    txt = read(u)
                    p = parse_ytd(txt)
                    if p:
                        ytds.append(dict(p, url=u, source=f"Municipality of Anchorage, port PVR report, Q{q} {y}"))
                        break
                    note(u, txt)
                except Exception as e:
                    pvr_err.append(f"Q{q} {y} {getattr(e, 'code', type(e).__name__)}")
                    continue
            if any(x["source"].startswith("Municipality") for x in ytds):
                break
    else:
        for p in sorted(Path(loc).glob("pvr*.txt")):
            v = parse_ytd(p.read_text())
            if v:
                ytds.append(dict(v, url="", source="Municipality of Anchorage, port PVR report"))

    if ytds:
        best = max(ytds, key=lambda x: x["as_of"])
        if not old.get("ytd") or best["as_of"] >= old["ytd"].get("as_of", ""):
            data["ytd"] = best
        hist = {h["as_of"]: h for h in old.get("ytd_history", [])}
        for x in ytds:
            hist[x["as_of"]] = {"as_of": x["as_of"], "years": x["years"], "total": x["total"], "source": x["source"]}
        data["ytd_history"] = [hist[k] for k in sorted(hist)]
        print(f"  port YTD: through {best['as_of']} ({best['source']}), total {best['total'][-1]:,.0f} vs {best['total'][-2]:,.0f} a year earlier")
    else:
        problems.append("year-to-date: no commission packet or PVR table could be read")
    if pvr_err and not any(x["source"].startswith("Municipality") for x in ytds):
        print(f"::notice::port: the city's quarterly PVR reports were not reachable from here ({', '.join(pvr_err[:4])}); using the port's own reports")
    for d in debug[:4]:
        print(f"::notice::port couldn't read: {d[:900]}")

    data["labels"] = LABELS
    data["checked"] = date.today().isoformat()
    for p in problems:
        print(f"::warning::port {p}")
    if {k: v for k, v in data.items() if k != "checked"} != {k: v for k, v in old.items() if k != "checked"}:
        OUT.write_text(json.dumps(data, separators=(",", ":")) + "\n")
        print(f"  wrote {OUT.name}")
    else:
        print("  port: no new data")
    if problems and not ytds and "annual" not in data:
        sys.exit(1)


if __name__ == "__main__":
    main()
