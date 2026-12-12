"""Shared helpers for the fetchers that keep the hand-kept files in site/data/manual/ current.

Those files hold figures from annual reports, PDFs and web pages that have no API. Each
fetcher looks for a new edition, reads the numbers it can, checks them against what is
already on file (overlapping years must agree), and only then writes the manual file.

When a fetcher finds a new edition but can't read it with confidence, it calls
needs_review(): that adds an entry to site/data/needs-review.json, and the workflow opens
(or updates) a GitHub issue so the figures can be entered by hand. Nothing is guessed.

Every fetcher accepts PUB_LOCAL=<dir>: files are read from that folder instead of the web
(named by the last part of the URL), for testing parsers against saved copies.
"""
import io
import json
import os
import re
import time
import urllib.parse
import urllib.request
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data"
MANUAL = DATA / "manual"
REVIEW = DATA / "needs-review.json"
UA = {"User-Agent": "Mozilla/5.0 (compatible; twocentsforalaska.org data refresh; github.com/sg23234/twocentsforalaska)"}
NUM = r"\d{1,3}(?:,\d{3})+|\d+"


def get(url, tries=3, timeout=90):
    """Bytes at url (or from PUB_LOCAL)."""
    local = os.environ.get("PUB_LOCAL")
    if local:
        name = urllib.parse.unquote(urllib.parse.urlparse(url).path.rstrip("/").split("/")[-1] or "index.html")
        p = Path(local) / name
        if not p.exists():
            raise RuntimeError(f"no local copy {p}")
        return p.read_bytes()
    err = None
    for i in range(tries):
        try:
            with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=timeout) as r:
                return r.read()
        except Exception as e:
            err = e
            if getattr(e, "code", None) == 404:
                break
            time.sleep(6 * (i + 1))
    raise RuntimeError(f"{url}: {type(err).__name__} {getattr(err, 'code', '')}".strip())


def exists(url):
    """True if url answers 200 (HEAD, falling back to GET)."""
    if os.environ.get("PUB_LOCAL"):
        try:
            get(url)
            return True
        except RuntimeError:
            return False
    for method in ("HEAD", "GET"):
        try:
            req = urllib.request.Request(url, headers=UA, method=method)
            with urllib.request.urlopen(req, timeout=60) as r:
                return r.status == 200
        except Exception as e:
            if getattr(e, "code", None) == 404:
                return False
    return False


def text(url):
    return get(url).decode("utf-8", errors="replace")


def links(page_html, base):
    """[(link text, absolute url)] for every <a href> on a page."""
    out = []
    for m in re.finditer(r'<a\b[^>]*href\s*=\s*["\']([^"\']+)["\'][^>]*>(.*?)</a>', page_html, re.I | re.S):
        label = re.sub(r"\s+", " ", re.sub(r"<[^>]+>", " ", m.group(2))).strip()
        out.append((label, urllib.parse.urljoin(base, m.group(1).strip())))
    return out


def pdf_text(url, max_pages=80):
    """Text of a PDF, pages joined with form feeds."""
    import pdfplumber  # installed by the workflow step
    with pdfplumber.open(io.BytesIO(get(url))) as pdf:
        return "\f".join((p.extract_text() or "") for p in pdf.pages[:max_pages])


def num(s):
    return float(s.replace(",", "").replace("$", "").strip())


def load_manual(name):
    return json.loads((MANUAL / f"{name}.json").read_text())


def save_manual(name, data):
    """Write a manual file back with the indent it already uses."""
    p = MANUAL / f"{name}.json"
    if json.loads(p.read_text()) == data:
        return   # unchanged: leave the file (and its hand formatting) alone
    first = p.read_text().split("\n", 2)
    indent = len(first[1]) - len(first[1].lstrip(" ")) if len(first) > 1 and first[1].strip() else 1
    out = json.dumps(data, indent=indent or 1, ensure_ascii=False)
    # keep lists of plain numbers/strings on one line, as the hand-kept files do
    out = re.sub(r"\[\s*\n((?:\s*(?:-?[\d.eE+-]+|null|true|false|\"(?:[^\"\\\\]|\\\\.)*\"),?\s*\n)+)\s*\]",
                 lambda m: "[" + ", ".join(x.strip().rstrip(",") for x in m.group(1).strip().split("\n")) + "]", out)
    p.write_text(out + "\n")


def checked(name, data, source, found=None):
    """Record in the manual file which edition a fetcher last read, and when. Without
    found (nothing new) it changes nothing, so a quiet check makes no commit."""
    if found:
        data.setdefault("_auto", {})[source] = {"updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"), "edition": found}


def needs_review(key, page, title, url, why):
    """Flag a new edition that has to be read by hand. key keeps one entry per edition."""
    items = json.loads(REVIEW.read_text()) if REVIEW.exists() else {}
    if key in items and items[key].get("resolved"):
        return
    items[key] = {"page": page, "title": title, "url": url, "why": why,
                  "flagged": items.get(key, {}).get("flagged") or datetime.now(timezone.utc).strftime("%Y-%m-%d")}
    REVIEW.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n")
    print(f"NEEDS REVIEW [{page}] {title}: {why} ({url})")


def resolve_review(key):
    """Mark an entry done once the fetcher has read that edition itself."""
    if not REVIEW.exists():
        return
    items = json.loads(REVIEW.read_text())
    if key in items and not items[key].get("resolved"):
        items[key]["resolved"] = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        REVIEW.write_text(json.dumps(items, indent=1, ensure_ascii=False) + "\n")


def agree(old, new, tol=0.005):
    """Overlapping values agree within tol (relative). None on either side is skipped."""
    pairs = [(a, b) for a, b in zip(old, new) if a is not None and b is not None]
    return bool(pairs) and all(abs(a - b) <= tol * max(abs(a), abs(b), 1) for a, b in pairs)


def upsert_year(years, series, year, values):
    """Set series[k][year] = values[k] for parallel lists keyed by years; add the year if new.
    years is a list of str; series is a dict of name -> list."""
    year = str(year)
    if year not in years:
        years.append(year)
        order = sorted(range(len(years)), key=lambda i: years[i])
        years[:] = [years[i] for i in order]
        for k in series:
            series[k].append(None)
            series[k][:] = [series[k][i] for i in order]
    i = years.index(year)
    for k, v in values.items():
        series[k][i] = v
