"""Draft "The read" for each indicator page from that page's own numbers.

Two ways to write the paragraphs, same material and same number check:

  A. Scheduled task (no API key, uses the Claude plan). A scheduled Claude session
     runs every morning, after the daily data refresh:
         python3 scripts/write_summaries.py --todo /tmp/reads
     writes INSTRUCTIONS.md plus one <slug>.txt of material per page that needs a
     new paragraph. Claude writes each paragraph to /tmp/reads/<slug>.draft, then
         python3 scripts/write_summaries.py --save <slug> /tmp/reads/<slug>.draft
     checks every number against the material and saves it (exit 1, with the
     offending numbers listed, if any are not in the material). Then it commits
     site/data/summaries.json and pushes.

  B. Claude API. If the ANTHROPIC_API_KEY repository secret is set, the refresh
     workflow drafts them itself (python3 scripts/write_summaries.py). Without
     the key this mode does nothing and exits cleanly.

The material for a page is what a reader sees on it: the built page's text with
the live headline numbers filled in exactly as site/js/ind.js fills them in the
browser, plus a digest of every live series the page draws on (latest value,
the one before, a year earlier, with changes worked out here so nothing needs
arithmetic), plus the page's hand-kept file in site/data/manual/ when small.

A page gets a new paragraph when its material changed since the last one and
that one is at least SUMMARY_MIN_DAYS old (default 1), so a busy day of pushes
redrafts a page at most once a day. Pages still "in development" are skipped.

Usage:
    python3 scripts/write_summaries.py                  # mode B, every page that needs it
    python3 scripts/write_summaries.py --todo DIR       # mode A, step 1
    python3 scripts/write_summaries.py --save SLUG FILE # mode A, step 2
    python3 scripts/write_summaries.py --dry-run gdp    # print a page's material
    add --force to ignore the change and age checks; name slugs to limit to those pages
"""
import hashlib
import html
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from datetime import date, datetime, timedelta
from html.parser import HTMLParser
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DATA = SITE / "data"
OUT = DATA / "summaries.json"

MODEL = os.environ.get("SUMMARY_MODEL") or "claude-opus-5-5"
API = "https://api.anthropic.com/v1/messages"
PROMPT_VERSION = "2"  # bump to force every page to redraft after changing the prompt or material
MIN_DAYS = int(os.environ.get("SUMMARY_MIN_DAYS") or 1)
MAX_SERIES = 14        # live series digested per page
MAX_MANUAL = 6000      # characters of a hand-kept file to include
NOT_PAGES = {"data", "js", "sources", "calendar", "about", "questions"}

MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]

SYSTEM = """You write "The read", the short summary at the top of each indicator page on Two Cents for Alaska, a monthly, information-first site about Alaska's economy modeled on Jason Furman's Econvitals.

Write one short paragraph of 2 or 3 sentences, under 50 words, from the material provided. Keep it to the point: the headline figure and one or two figures of context. Leave out background the page already explains.

Voice and content:
- Plain, neutral and factual, for a general Alaska reader. No policy advice, opinions, predictions or loaded words such as "alarming" or "impressive".
- Lead with the most important or most recent development, then give one piece of context: change from a year earlier, comparison with the U.S., or the longer history the page shows.
- Name the period for each figure ("in September", "in 2025", "in fiscal 2025", "the week of Nov 28").
- Use only facts in the material. Do not add background knowledge.

Numbers:
- Use only numbers that appear in the material, either exactly or rounded (54.3% may become 54%). Never compute new ones: no differences, ratios, averages or percentages that are not already given.
- The "Live data" section is the newest. Where it covers the same measure as a figure in the page text for an earlier period, use the live figure and its period.
- Write numbers the way the material does: thousands with commas, percents with %, dollars with $.

Return only the paragraph, with no heading, quotation marks or notes."""


# ---------- data files ----------

_cache = {}


def load(name):
    if name not in _cache:
        p = DATA / f"{name}.json"
        try:
            _cache[name] = json.loads(p.read_text())
        except (OSError, ValueError):
            _cache[name] = None
    return _cache[name]


def series(name, sid):
    d = load(name)
    s = d and isinstance(d.get("series"), dict) and d["series"].get(sid)
    return s if s and s.get("dates") else None


# ---------- live numbers, as site/js/ind.js works them out ----------

def fdate(d, freq):
    y, m = d[:4], int(d[5:7])
    if freq == "annual":
        return y
    if freq == "quarterly":
        return f"Q{(m - 1) // 3 + 1} {y}"
    if freq in ("weekly", "daily"):
        return f"{MON[m - 1]} {int(d[8:10])}, {y}"
    return f"{MON[m - 1]} {y}"


def year_ago(d):
    return f"{int(d[:4]) - 1}{d[4:]}"


def year_before(by, d, freq):
    """Value a year before d; weekly and daily series take the nearest date within 3 days."""
    v = by.get(year_ago(d))
    if v is not None or freq not in ("weekly", "daily"):
        return v
    try:
        t = datetime.strptime(year_ago(d), "%Y-%m-%d")
    except ValueError:
        return None
    for k in (-1, 1, -2, 2, -3, 3):
        w = by.get((t + timedelta(days=k)).strftime("%Y-%m-%d"))
        if w is not None:
            return w
    return None


def year_before_date(by, d, freq):
    if year_ago(d) in by or freq not in ("weekly", "daily"):
        return year_ago(d) if year_ago(d) in by else None
    t = datetime.strptime(year_ago(d), "%Y-%m-%d")
    for k in (-1, 1, -2, 2, -3, 3):
        x = (t + timedelta(days=k)).strftime("%Y-%m-%d")
        if x in by:
            return x
    return None


def fmt(v, o):
    if v is None:
        return "—"
    x = v * (o.get("scale") or 1)
    dec = o.get("dec") or 0
    sign = ("+" if x > 0 else "−" if x < 0 else "") if o.get("sign") else ("−" if x < 0 else "")
    return f"{sign}{o.get('prefix', '')}{abs(x):,.{dec}f}{o.get('suffix', '')}"


def annual(s, agg):
    by = {}
    for d, v in zip(s["dates"], s["values"]):
        by.setdefault(d[:4], []).append(v)
    per = {"monthly": 12, "bimonthly": 6, "quarterly": 4, "annual": 1, "weekly": 52}.get(s.get("freq"), 12)
    out = []
    for y in sorted(by):
        v = by[y]
        full = len(v) >= 50 if s.get("freq") == "weekly" else len(v) >= per
        out.append({"year": y, "value": sum(v) if agg == "sum" else sum(v) / len(v), "full": full})
    return out


def divide(s, o, scale):
    by = dict(zip(o["dates"], o["values"]))
    ds, vs = [], []
    for d, v in zip(s["dates"], s["values"]):
        q = by.get(d)
        if q:
            ds.append(d)
            vs.append(v / q * (scale or 1))
    return {**s, "dates": ds, "values": vs} if ds else None


def with_div(s, div):
    if not s or not div:
        return s
    o = series(div["file"], div.get("series") or div.get("id"))
    return divide(s, o, div.get("scale")) if o else None


def calc(spec, s, other):
    """(value, date, freq) — a port of calc() in site/js/ind.js."""
    ds, vs, f = s["dates"], s["values"], s.get("freq")
    n, d, v = len(ds) - 1, ds[-1], vs[-1]
    by = dict(zip(ds, vs))
    c = spec.get("calc") or "latest"
    if c in ("yoy_pct", "yoy_diff"):
        for i in range(n, max(-1, n - 7), -1):
            p = year_before(by, ds[i], f)
            if p not in (None, 0):
                return ((vs[i] / p - 1) * 100 if c == "yoy_pct" else vs[i] - p), ds[i], f
        return None, d, f
    if c == "prev_pct":
        p = vs[n - 1] if n else None
        return ((v / p - 1) * 100 if p else None), d, f
    if c == "qgrowth":
        p = vs[n - 1] if n else None
        return ((v / p) ** 4 - 1) * 100 if p else None, d, f
    if c == "ytd_sum":
        return sum(x for dd, x in zip(ds, vs) if dd[:4] == d[:4]), d, f
    if c == "ytd_yoy_pct":
        y, py, mm = d[:4], str(int(d[:4]) - 1), d[5:]
        a = sum(x for dd, x in zip(ds, vs) if dd[:4] == y)
        b = sum(x for dd, x in zip(ds, vs) if dd[:4] == py and dd[5:] <= mm)
        return ((a / b - 1) * 100 if b else None), d, f
    if c in ("annual_last", "annual_yoy_pct"):
        a = [r for r in annual(s, spec.get("agg")) if r["full"]]
        if not a:
            return None, d, "annual"
        L, P = a[-1], (a[-2] if len(a) > 1 else None)
        val = L["value"] if c == "annual_last" else ((L["value"] / P["value"] - 1) * 100 if P else None)
        return val, L["year"] + "-01-01", "annual"
    if c in ("ratio", "diff_vs"):
        if not other:
            return None, d, f
        o = dict(zip(other["dates"], other["values"])).get(d, other["values"][-1])
        return (v / o if c == "ratio" else v - o), d, f
    return v, d, f


def evaluate(spec):
    s = with_div(series(spec["file"], spec["series"]), spec.get("div"))
    if not s:
        return None
    other = series(spec["over"]["file"], spec["over"]["series"]) if spec.get("over") else None
    return calc(spec, s, other)


def fill(txt, r):
    return txt.replace("{date}", fdate(r[1], r[2]) if r else "").replace("{year}", r[1][:4] if r else "")


def fill_t(block, r):
    """Replace the text of every element carrying data-t="..." with its filled template."""
    return re.sub(r'(<(\w+)[^>]*?\bdata-t="([^"]*)"[^>]*)>[^<]*(</\2>)',
                  lambda m: f'{m.group(1)}>{html.escape(fill(html.unescape(m.group(3)), r), quote=False)}{m.group(4)}', block)


def render_live(doc):
    """The built page with its live headline numbers filled in, as a reader sees it."""
    def stat(m):
        try:
            spec = json.loads(html.unescape(m.group(1)))
        except ValueError:
            return m.group(0)
        r = evaluate(spec)
        if not r or r[0] is None:
            # No figure (the browser shows a dash): say so, without template braces.
            body = re.sub(r"\s*\{(date|year)\}", "", m.group(2))
            return f'<div class="stat"><b>no figure available</b>{body}</div>'
        return f'<div class="stat"><b>{html.escape(fmt(r[0], spec))}</b>{fill_t(m.group(2), r)}</div>'
    doc = re.sub(r'<div class="stat" data-spec="([^"]*)"><b>[^<]*</b>(.*?)</div>', stat, doc, flags=re.S)

    def fig(m):
        r = None
        try:
            for s0 in json.loads(html.unescape(m.group(1))).get("series", []):
                s = series(s0.get("file"), s0.get("id"))
                if s:
                    r = (None, s["dates"][-1], s.get("freq"))
                    break
        except (ValueError, AttributeError):
            pass
        return fill_t(m.group(0), r) if r else re.sub(r"\s*\{(date|year)\}", "", m.group(0))
    return re.sub(r'<figure class="chart" data-chart="([^"]*)">.*?</figure>', fig, doc, flags=re.S)


# ---------- page text ----------

class PageText(HTMLParser):
    """Visible text of a page, minus scripts, charts, navigation and the summary box."""
    BLOCK = {"h1", "h2", "h3", "p", "li", "tr", "figcaption", "header", "section", "table", "ul", "footer"}
    SKIP = {"script", "style", "svg", "head", "title", "nav", "footer"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.out, self.skip, self.read_depth, self.depth = [], 0, None, 0

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if tag in self.SKIP:
            self.skip += 1
        if tag == "div":
            self.depth += 1
            cls = (a.get("class") or "").split()
            if "read" in cls and self.read_depth is None:
                self.read_depth = self.depth
            if "stat" in cls or "tile" in cls:
                self.out.append("\n- Figure:")
        if tag in self.BLOCK:
            self.out.append("\n")
        if tag in ("h2", "h3"):
            self.out.append("## " if tag == "h2" else "### ")
        if tag in ("td", "th"):
            self.out.append(" | ")
        if tag in ("span", "em", "b"):
            self.out.append(" | " if self.out and self.out[-1].strip() and not self.out[-1].endswith(":") else " ")

    def handle_endtag(self, tag):
        if tag in self.SKIP:
            self.skip = max(0, self.skip - 1)
        if tag == "div":
            if self.read_depth == self.depth:
                self.read_depth = -1  # done with the summary box
            self.depth -= 1
        if tag in self.BLOCK:
            self.out.append("\n")

    def handle_data(self, data):
        if self.skip or (self.read_depth is not None and self.read_depth > 0 and self.depth >= self.read_depth):
            return
        self.out.append(data)

    def text(self):
        t = "".join(self.out)
        t = re.sub(r"[ \t]+", " ", t)
        t = re.sub(r" *\n *", "\n", t)
        t = re.sub(r"(\| )+\|", "|", t)
        t = re.sub(r"\n{3,}", "\n\n", t)
        return t.strip()


def page_doc(slug):
    return (SITE / slug / "index.html").read_text(encoding="utf-8")


def page_text(doc):
    doc = re.sub(r'<section class="sec sources">.*?</section>', "", doc, flags=re.S)  # names, not figures
    p = PageText()
    p.feed(render_live(doc))
    return p.text()


# ---------- live data digest ----------

def fnum(v, d=None):
    if d is None:
        d = 0 if abs(v) >= 100 or float(v).is_integer() else (1 if abs(v) >= 10 else 2)
    return f"{v:,.{d}f}"


def pct(a, b):
    return (a / b - 1) * 100


def signed(v, d=1):
    return ("+" if v > 0 else "−" if v < 0 else "") + f"{abs(v):,.{d}f}"


def as_count(v, units):
    """Thousands of jobs/people -> a plain count, which is how readers say it."""
    if units.startswith("thousands of"):
        return f"{v * 1000:,.0f} {units.split('thousands of', 1)[1].strip()}"
    if units.startswith("millions of") and abs(v) >= 1000:
        return f"${v / 1000:,.1f} billion ({units.replace('millions of', '').strip()})"
    return None


def series_facts(ref, s):
    dates, vals = s["dates"], s["values"]
    freq, kind, units = s.get("freq", ""), s.get("kind", "level"), s.get("units", "")
    by = dict(zip(dates, vals))
    last_d, last_v = dates[-1], vals[-1]
    ints = all(float(v).is_integer() for v in vals)
    lines = [f"* {s.get('label', ref)} [{ref}; {units}; {freq}]"]

    def show(d, v):
        c = as_count(v, units)
        return f"{fdate(d, freq)} = {fnum(v)}" + (f" ({c})" if c else "")

    lines.append(f"  Latest: {show(last_d, last_v)}")
    if len(dates) > 1 and freq != "annual":  # for annual series, "a year earlier" below is the same period
        lines.append(f"  Previous: {show(dates[-2], vals[-2])}")

    ago_d = dates[-2] if freq == "annual" and len(dates) > 1 else (year_before_date(by, last_d, freq) if freq != "annual" else None)
    if ago_d in by:
        a = by[ago_d]
        if kind in ("rate", "pct"):
            lines.append(f"  A year earlier: {fdate(ago_d, freq)} = {fnum(a, 2)}; change {signed(last_v - a, 2)} points")
        elif a:
            ch = last_v - a
            c = as_count(ch, units) if units.startswith("thousands of") else None
            lines.append(f"  A year earlier: {show(ago_d, a)}; change {signed(ch, 0 if ints or abs(ch) >= 100 else 1)}"
                         + (f" ({'+' if ch > 0 else ''}{c})" if c else "") + f", {signed(pct(last_v, a))}%")

    if kind == "index" and freq in ("monthly", "bimonthly"):
        rel = [(d, pct(v, by[year_ago(d)])) for d, v in zip(dates, vals) if by.get(year_ago(d))][-4:]
        if rel:
            lines.append("  12-month change: " + "; ".join(f"{fdate(d, freq)} {signed(c)}%" for d, c in rel))

    if kind == "flow" and freq == "monthly":
        y, m = last_d[:4], last_d[5:7]
        ytd = sum(v for d, v in zip(dates, vals) if d[:4] == y and d[5:7] <= m)
        py = str(int(y) - 1)
        pytd = sum(v for d, v in zip(dates, vals) if d[:4] == py and d[5:7] <= m)
        if pytd:
            lines.append(f"  Year to date: Jan–{MON[int(m) - 1]} {y} = {fnum(ytd)}; Jan–{MON[int(m) - 1]} {py} = {fnum(pytd)}; change {signed(pct(ytd, pytd))}%")
        hi = max(range(len(vals)), key=lambda i: vals[i])
        lines.append(f"  Highest month in the data (since {fdate(dates[0], freq)}): {fdate(dates[hi], freq)} = {fnum(vals[hi])}")

    if freq == "quarterly" and len(vals) > 1 and kind == "level" and vals[-2]:
        lines.append(f"  Growth at an annual rate, latest quarter: {signed(((vals[-1] / vals[-2]) ** 4 - 1) * 100)}%")

    if freq == "annual" and len(vals) > 5:
        hi = max(range(len(vals)), key=lambda i: vals[i])
        lines.append(f"  Record high: {fdate(dates[hi], freq)} = {fnum(vals[hi])}")
        lines.append("  Recent years: " + "; ".join(f"{d[:4]} {fnum(v)}" for d, v in list(zip(dates, vals))[-8:]))
    return "\n".join(lines)


def page_refs(doc):
    """(file, series id) pairs the page draws on: headline numbers first, then charts."""
    refs = []

    def add(f, sid):
        if f and sid and (f, sid) not in refs:
            refs.append((f, sid))
    for m in re.finditer(r'data-spec="([^"]*)"', doc):
        try:
            sp = json.loads(html.unescape(m.group(1)))
        except ValueError:
            continue
        add(sp.get("file"), sp.get("series"))
        for k in ("over", "div"):
            if isinstance(sp.get(k), dict):
                add(sp[k].get("file"), sp[k].get("series") or sp[k].get("id"))
    for m in re.finditer(r'data-chart="([^"]*)"', doc):
        try:
            c = json.loads(html.unescape(m.group(1)))
        except ValueError:
            continue
        for s in c.get("series", []):
            add(s.get("file"), s.get("id"))
    if not refs:
        # Hand-built pages (Electricity, Natural gas) load whole files in their own script.
        for name in dict.fromkeys(re.findall(r"data/([a-z0-9-]+)\.json", doc)):
            d = load(name)
            if d and isinstance(d.get("series"), dict):
                for sid in d["series"]:
                    add(name, sid)
    return refs


def live_facts(doc):
    blocks, latest = [], None
    for f, sid in page_refs(doc):
        s = series(f, sid)
        if not s:
            continue
        blocks.append(series_facts(f"{f}/{sid}", s))
        latest = max(latest or "", s["dates"][-1])
        if len(blocks) >= MAX_SERIES:
            break
    return "\n".join(blocks), latest


def manual_facts(slug):
    path = DATA / "manual" / f"{slug}.json"
    if not path.exists():
        return ""
    d = json.loads(path.read_text())
    if isinstance(d, dict):
        d.pop("_about", None)
    s = json.dumps(d, ensure_ascii=False, separators=(",", ":"))
    return s if len(s) <= MAX_MANUAL else ""


def material(slug):
    doc = page_doc(slug)
    live, latest = live_facts(doc)
    parts = [f"PAGE: twocentsforalaska.org/{slug}/", "", "=== What the page shows ===", page_text(doc)]
    if live:
        parts += ["", "=== Live data (refreshed automatically; newest figures) ===", live]
    man = manual_facts(slug)
    if man:
        parts += ["", "=== Hand-kept figures behind the page (JSON) ===", man]
    return "\n".join(parts), latest


def fingerprint(mat):
    return hashlib.sha256(f"{PROMPT_VERSION}|{mat}".encode()).hexdigest()[:16]


# ---------- number check ----------

NUM = re.compile(r"(?<![\w.])\d[\d,]*(?:\.\d+)?")


def numbers(text):
    out = []
    for m in NUM.finditer(text):
        s = m.group(0).rstrip(",")
        try:
            out.append((s, float(s.replace(",", ""))))
        except ValueError:
            pass
    return out


def check(draft, source):
    """Numbers in the draft that don't appear in the source (exactly or rounded)."""
    have = [v for _, v in numbers(source)]
    bad = []
    for s, x in numbers(draft):
        if x <= 12 and x.is_integer():
            continue  # counts, months, quarters, "2-bedroom"
        dec = len(s.split(".")[1]) if "." in s else 0
        ok = any(abs(round(y, dec) - x) < 1e-9 for y in have)
        # a whole number rounded from a value given with decimals ("54.3%" -> "54%")
        if not ok and dec == 0:
            ok = any(abs(y - x) < 0.5 + 1e-9 and not float(y).is_integer() for y in have)
        # a figure the material gives in thousands, written out ("21.4 thousand" -> "21,400")
        if not ok and dec == 0 and x >= 1000:
            ok = any(abs(y * 1000 - x) < 50 for y in have if y < 1e6)
        if not ok:
            bad.append(s)
    return bad


# ---------- which pages ----------

def pages():
    out = []
    for p in sorted(SITE.glob("*/index.html")):
        slug = p.parent.name
        if slug in NOT_PAGES:
            continue
        if "Draft · data in development" in p.read_text(encoding="utf-8"):
            continue  # nothing to summarise yet
        out.append(slug)
    return out


def due(slug, fp, old, force):
    """Why a page needs a new paragraph, or None."""
    prev = old.get(slug)
    if not prev:
        return "no summary yet"
    if force:
        return "forced"
    if prev.get("fingerprint") == fp:
        return None
    try:
        age = (date.today() - date.fromisoformat(prev.get("generated", "1970-01-01"))).days
    except ValueError:
        age = 999
    return f"page changed; last summary {age} days old" if age >= MIN_DAYS else None


def save_entry(store, slug, text, latest, fp, model):
    store[slug] = {"text": text.strip(), "generated": date.today().isoformat(), "model": model,
                   "data_through": latest, "fingerprint": fp}


def write_store(store):
    OUT.write_text(json.dumps(dict(sorted(store.items())), indent=1, ensure_ascii=False) + "\n")


def read_store():
    return json.loads(OUT.read_text()) if OUT.exists() else {}


# ---------- Claude API (mode B) ----------

def ask(messages, key, tries=4):
    body = json.dumps({"model": MODEL, "max_tokens": 600, "system": SYSTEM, "messages": messages}).encode()
    req = urllib.request.Request(API, data=body, headers={
        "x-api-key": key, "anthropic-version": "2023-06-01", "content-type": "application/json"})
    for attempt in range(tries):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                res = json.loads(r.read().decode())
            return "".join(b.get("text", "") for b in res.get("content", []) if b.get("type") == "text").strip()
        except urllib.error.HTTPError as e:
            detail = e.read().decode(errors="replace")[:300]
            if e.code in (429, 500, 502, 503, 529) and attempt < tries - 1:
                time.sleep(15 * (attempt + 1))
                continue
            raise RuntimeError(f"Claude API {e.code}: {detail}") from e
        except urllib.error.URLError as e:
            if attempt < tries - 1:
                time.sleep(15 * (attempt + 1))
                continue
            raise RuntimeError(f"Claude API unreachable: {e}") from e


def draft(mat, key):
    msgs = [{"role": "user", "content": f"Write The read for this page.\n\n{mat}"}]
    text = ask(msgs, key)
    bad = check(text, mat)
    if bad:
        msgs += [{"role": "assistant", "content": text},
                 {"role": "user", "content": "These numbers in your paragraph are not in the material: "
                  + ", ".join(bad) + ". Rewrite the paragraph using only numbers that appear in the material."}]
        text = ask(msgs, key)
        bad = check(text, mat)
    return text, bad


def run_api(wanted, force):
    key = os.environ.get("ANTHROPIC_API_KEY", "").strip()
    if not key:
        print("::notice::No ANTHROPIC_API_KEY secret set; summaries are left to the scheduled task.")
        return
    old = read_store()
    new, errors = dict(old), []
    for slug in wanted:
        mat, latest = material(slug)
        fp = fingerprint(mat)
        why = due(slug, fp, old, force)
        if not why:
            print(f"{slug}: up to date, kept")
            continue
        try:
            text, bad = draft(mat, key)
        except Exception as e:
            print(f"::error::{slug}: {e}")
            errors.append(slug)
            continue
        if bad or not text:
            print(f"::warning::{slug}: draft used numbers not on the page ({', '.join(bad)}); kept the previous summary")
            continue
        save_entry(new, slug, text, latest, fp, MODEL)
        print(f"{slug}: new summary ({why})\n  {text}")
    if new != old:
        write_store(new)
    if errors:
        sys.exit(f"Summaries failed: {', '.join(errors)}")


# ---------- scheduled task (mode A) ----------

TODO_README = """# Writing "The read"

For each <slug>.txt in this folder, write the paragraph for that page to <slug>.draft
in this folder, following the rules below. Then save it with

    python3 scripts/write_summaries.py --save <slug> {dir}/<slug>.draft

If --save lists numbers that are not in the material, rewrite the paragraph without
them and save again. If it fails a second time, skip that page; its old paragraph
stays up.

## Rules

{system}
"""


def run_todo(outdir, wanted, force):
    out = Path(outdir)
    out.mkdir(parents=True, exist_ok=True)
    old, todo = read_store(), []
    for slug in wanted:
        mat, _ = material(slug)
        why = due(slug, fingerprint(mat), old, force)
        if why:
            (out / f"{slug}.txt").write_text(mat + "\n", encoding="utf-8")
            todo.append(slug)
            print(f"{slug}: {why}")
    (out / "INSTRUCTIONS.md").write_text(TODO_README.format(dir=out, system=SYSTEM), encoding="utf-8")
    print(f"{len(todo)} of {len(wanted)} pages need a new paragraph. Material and instructions are in {out}/")


def run_save(slug, path):
    if slug not in pages():
        sys.exit(f"{slug}: not a page that takes a summary")
    text = Path(path).read_text(encoding="utf-8").strip()
    if not text:
        sys.exit(f"{slug}: the draft is empty")
    words = len(text.split())
    mat, latest = material(slug)
    bad = check(text, mat)
    if bad:
        print(f"{slug}: NOT saved. These numbers are not in the material: {', '.join(bad)}")
        sys.exit(1)
    if words > 60:
        print(f"{slug}: NOT saved. {words} words; keep it under 50.")
        sys.exit(1)
    store = read_store()
    save_entry(store, slug, text, latest, fingerprint(mat), os.environ.get("SUMMARY_MODEL") or "Claude (scheduled task)")
    write_store(store)
    print(f"{slug}: saved ({words} words, every number found in the material)")


def main(argv):
    force = "--force" in argv
    args = [a for a in argv if a != "--force"]
    if "--save" in args:
        i = args.index("--save")
        if len(args) < i + 3:
            sys.exit("usage: --save SLUG FILE")
        return run_save(args[i + 1], args[i + 2])
    if "--todo" in args:
        i = args.index("--todo")
        if len(args) < i + 2:
            sys.exit("usage: --todo DIR [slugs]")
        outdir = args[i + 1]
        wanted = [a for a in args[i + 2:] if not a.startswith("--")] or pages()
        return run_todo(outdir, wanted, force)
    if "--dry-run" in args:
        for slug in [a for a in args if not a.startswith("--")] or pages():
            mat, _ = material(slug)
            print(f"===== {slug} ({len(mat):,} chars)\n{mat}\n")
        return
    run_api([a for a in args if not a.startswith("--")] or pages(), force)


if __name__ == "__main__":
    main(sys.argv[1:])
