"""Build every indicator page (site/<slug>/index.html) and the front page.

Each page is described in PAGES below: its headline numbers, charts, tables,
notes and sources. Anything that comes from a live data file is written as a
small spec that site/js/ind.js fills in the browser, so those numbers stay
current between builds. Tables and bar charts that come from hand-kept files
(site/data/manual/*.json) or that need sums across many series are worked out
here, at build time; the refresh workflow reruns this script after each fetch.

Pages with their own hand-written HTML (Electricity) are not overwritten: they
appear in PAGES only so the front page can link to them and show their tile.

Usage:  python3 scripts/build_pages.py
"""
import calendar
import html
import json
import re
import sys
from datetime import date as Date, datetime, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))
import whats_new  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent
SITE = ROOT / "site"
DATA = SITE / "data"

INK, BODY, MUTED, RULE, TILE, ACC, BLUE, ORANGE = "#14213D", "#33405C", "#5A6580", "#C9D2DE", "#FFFFFF", "#B42318", "#1F5FA8", "#C2610C"
E = html.escape


def load(name):
    p = DATA / f"{name}.json"
    return json.loads(p.read_text()) if p.exists() else {}


def manual(name):
    return load(f"manual/{name}")


def last(d, sid):
    s = (d.get("series") or {}).get(sid)
    return (s["dates"][-1], s["values"][-1]) if s and s.get("dates") else (None, None)


def at(d, sid, date):
    s = (d.get("series") or {}).get(sid)
    if not s:
        return None
    try:
        return s["values"][s["dates"].index(date)]
    except ValueError:
        return None


def year_ago(date):
    return str(int(date[:4]) - 1) + date[4:]


MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
MONTHS_FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]


def month(date):
    return f"{MON[int(date[5:7]) - 1]} {date[:4]}"


def fnum(v, dec=0, prefix="", suffix="", sign=False):
    if v is None:
        return "—"
    s = ("+" if v > 0 else "−" if v < 0 else "") if sign else ("−" if v < 0 else "")
    return f"{s}{prefix}{abs(v):,.{dec}f}{suffix}"


# ---------------------------------------------------------------- period tags
# Front-page tiles say exactly what period their number covers. For live tiles the
# period is a template ({date}, {year}, {prev_year}) filled from the tile's main series,
# here at build time and again in the browser by site/js/ind.js (same rules as there).

def fdate(d, freq):
    """A series date as the site writes it: 2023, Q2 2026, Oct 2026 or Nov 28, 2026."""
    if not d:
        return ""
    if freq == "annual":
        return d[:4]
    if freq == "quarterly":
        return f"Q{(int(d[5:7]) - 1) // 3 + 1} {d[:4]}"
    if freq in ("weekly", "daily"):
        return f"{MON[int(d[5:7]) - 1]} {int(d[8:10])}, {d[:4]}"
    return f"{MON[int(d[5:7]) - 1]} {d[:4]}"


def year_before(by, d, freq):
    """Value a year before d; weekly and daily series take the nearest date within 3 days."""
    y = year_ago(d)
    v = by.get(y)
    if v is not None or freq not in ("weekly", "daily"):
        return v
    try:
        t = datetime.strptime(y, "%Y-%m-%d")
    except ValueError:
        return None
    for k in (-1, 1, -2, 2, -3, 3):
        w = by.get((t + timedelta(days=k)).strftime("%Y-%m-%d"))
        if w is not None:
            return w
    return None


def spec_date(spec):
    """(date, freq) of the figure a live spec shows, as site/js/ind.js works it out:
    the latest period, or for a 12-month change the latest period that has a value a
    year earlier (a gap such as October 2025 falls back to the period before)."""
    s = (load(spec["file"]).get("series") or {}).get(spec["series"])
    if not s or not s.get("dates"):
        return None, None
    ds, vs, f = s["dates"], s["values"], s.get("freq")
    if spec.get("calc") in ("yoy_pct", "yoy_diff"):
        by = dict(zip(ds, vs))
        n = len(ds) - 1
        for i in range(n, max(-1, n - 7), -1):
            if year_before(by, ds[i], f) not in (None, 0):
                return ds[i], f
    return ds[-1], f


def fill_period(tpl, d, freq):
    if not d:
        return ""
    return tpl.replace("{date}", fdate(d, freq)).replace("{prev_year}", str(int(d[:4]) - 1)).replace("{year}", d[:4])


def quarter_span(per):
    """'Q2 2026' -> 'Q2 2026 (Apr–Jun)'."""
    try:
        q, y = per.split()
        k = int(q.lstrip("Q"))
        return f"Q{k} {y} ({MON[3 * k - 3]}–\u2060{MON[3 * k - 1]})"  # word joiner: no break inside
    except (ValueError, AttributeError, IndexError):
        return per or ""


def postings_period():
    """Indeed's postings index is daily; the site keeps monthly averages, and the newest
    month is often only part of a month. Exact span, e.g. 'Nov 1–13, 2026 average'."""
    s = (load("job-postings").get("series") or {}).get("AK")
    if not s or not s.get("dates"):
        return "No data yet"
    d, last_day = s["dates"][-1], s.get("last_day") or ""
    y, m = int(d[:4]), int(d[5:7])
    if last_day[:7] == d[:7] and int(last_day[8:10]) < calendar.monthrange(y, m)[1]:
        return f"{MON[m - 1]} 1–{int(last_day[8:10])}, {y} average"
    return f"{MON[m - 1]} {y} average"


# ---------------------------------------------------------------- components

def spec_attr(d):
    return E(json.dumps(d, separators=(",", ":")), quote=True)


def stat(label, sub="", spec=None, value=None):
    """A headline number: live (spec) or fixed (value)."""
    if spec:
        return (f'<div class="stat" data-spec="{spec_attr(spec)}"><b>—</b>'
                f'<span data-t="{E(label)}">{E(label)}</span>' + (f'<em data-t="{E(sub)}">{E(sub)}</em>' if sub else "") + "</div>")
    return f'<div class="stat"><b>{E(value)}</b><span>{E(label)}</span>' + (f"<em>{E(sub)}</em>" if sub else "") + "</div>"


def stat_group(title, note, stats, cols=None):
    """A labeled row of headline stats, for pages that split the top tiles (e.g. quarterly vs annual)."""
    return (f'<div class="statg"><div class="statg-h"><h2>{E(title)}</h2>' + (f"<p>{E(note)}</p>" if note else "")
            + f'</div><div class="stats{" c" + str(cols) if cols else ""}">{"".join(stats)}</div></div>')


def chart(title, kind, series, caption="", **opts):
    c = {"kind": kind, "series": series, "title": title, **opts}
    return (f'<figure class="chart" data-chart="{spec_attr(c)}"><h3>{E(title)}</h3><div class="plot"></div>'
            f'<figcaption data-t="{E(caption)}">{E(caption)}</figcaption></figure>')


def hbar(title, rows, caption="", dec=0, prefix="", suffix="", highlight=None, lw=210):
    """Static horizontal bars: rows = [(label, value)]. When any value is negative the bars
    diverge from a zero line: positive to the right, negative to the left."""
    rows = [r for r in rows if r[1] is not None]
    if not rows:
        return ""
    W, Lw, Rw, RH = 680, lw, 80, 30
    signed = any(v < 0 for _, v in rows)
    pos = max([v for _, v in rows if v > 0], default=0)
    neg = max([-v for _, v in rows if v < 0], default=0)
    span = W - Lw - Rw - (Rw if signed and neg else 0)  # room for value labels on each side that has bars
    unit = span / ((pos + neg) or 1)
    x0 = Lw + (Rw if signed and neg else 0) + neg * unit  # the zero line
    H = 8 + RH * len(rows)
    s = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(title)}">'
    if signed:
        s += f'<line x1="{x0:.1f}" y1="2" x2="{x0:.1f}" y2="{H - 2}" stroke="{INK}" stroke-width="1"></line>'
    for i, (lab, v) in enumerate(rows):
        y = 6 + i * RH
        w = abs(v) * unit
        col = ACC if highlight and re.search(highlight, lab) else (ORANGE if v < 0 else BLUE)
        txt = E(fnum(v, dec, prefix, suffix, sign=signed))
        if v < 0:
            bar = f'<rect x="{x0 - w:.1f}" y="{y + 5}" width="{w:.1f}" height="16" fill="{col}"></rect>'
            val = f'<text x="{x0 - w - 8:.1f}" y="{y + 17}" text-anchor="end" font-size="13" font-weight="600" fill="{INK}">{txt}</text>'
        else:
            bar = f'<rect x="{x0:.1f}" y="{y + 5}" width="{w:.1f}" height="16" fill="{col}"></rect>'
            val = f'<text x="{x0 + w + 8:.1f}" y="{y + 17}" font-size="13" font-weight="600" fill="{INK}">{txt}</text>'
        s += f'<text x="{Lw - 10}" y="{y + 17}" text-anchor="end" font-size="13" fill="{INK}">{E(lab)}</text>' + bar + val
    s += "</svg>"
    return f'<figure class="chart"><h3>{E(title)}</h3><div class="plot">{s}</div><figcaption>{E(caption)}</figcaption></figure>'


def vbars(title, labels, values, caption="", dec=0, prefix="", suffix="", partial_last=False, colors=None, show_values=None, bar_colors=None, legend_items=None):
    """Static vertical bars (one or two series). values: list or list of (name, list).
    bar_colors: optional per-bar fill (single series); legend_items: [(name, color)] for a custom legend."""
    multi = isinstance(values[0], tuple)
    sers = values if multi else [("", values)]
    allv = [v for _, vs in sers for v in vs if v is not None]
    if not allv:
        return ""
    lo, hi = min(0, min(allv)), max(0, max(allv))
    W, H, L, R, T, B = 680, 240, 56, 12, 20, 30
    span = (hi - lo) or 1
    Y = lambda v: T + (1 - (v - lo) / span) * (H - T - B)
    n, k = len(labels), len(sers)
    slot = (W - L - R) / n
    bw = min(40, slot * 0.7 / k)
    cols = colors or [BLUE, ORANGE]
    s = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(title)}"><line x1="{L}" x2="{W - R}" y1="{Y(0):.1f}" y2="{Y(0):.1f}" stroke="{INK}"></line>'
    for i, lab in enumerate(labels):
        cx = L + slot * i + slot / 2
        for j, (_, vs) in enumerate(sers):
            v = vs[i]
            if v is None:
                continue
            x = cx - bw * k / 2 + j * bw
            top = Y(max(v, 0))
            op = "0.5" if partial_last and i == n - 1 else "1"
            s += f'<rect x="{x:.1f}" y="{top:.1f}" width="{bw - 2:.1f}" height="{max(abs(Y(v) - Y(0)), .5):.1f}" fill="{bar_colors[i] if bar_colors else cols[j % len(cols)]}" opacity="{op}"></rect>'
            if (n * k <= 16) if show_values is None else show_values:
                s += f'<text x="{x + bw / 2 - 1:.1f}" y="{(Y(v) + 13) if v < 0 else top - 5:.1f}" text-anchor="middle" font-size="{11 if n * k <= 16 else 10}" font-weight="600" fill="{INK}">{E(fnum(v, dec, prefix, suffix))}</text>'
        if n > 22:  # crowded: shorten 2005 and FY2005 to '05
            lab = ("’" + lab[-2:]) if (lab.isdigit() and len(lab) == 4) else (("\u2019" + lab[-2:]) if lab.startswith("FY") and lab[2:].isdigit() else lab)
        s += f'<text x="{cx:.1f}" y="{H - 9}" text-anchor="middle" font-size="{10 if n > 22 else 11}" fill="{MUTED}">{E(lab)}{"*" if partial_last and i == n - 1 else ""}</text>'
    s += "</svg>"
    legend = ""
    if legend_items:
        legend = '<div class="legend">' + "".join(f'<span><i style="background:{c}"></i>{E(nm)}</span>' for nm, c in legend_items) + "</div>"
    elif multi:
        legend = '<div class="legend">' + "".join(f'<span><i style="background:{cols[j % len(cols)]}"></i>{E(nm)}</span>' for j, (nm, _) in enumerate(sers)) + "</div>"
    return f'<figure class="chart"><h3>{E(title)}</h3><div class="plot">{s}{legend}</div><figcaption>{E(caption)}</figcaption></figure>'


def lines(title, labels, sers, caption="", dec=0, base=None, end_labels=True, step=None):
    """Static multi-line chart. sers: [(name, values, color)]. base: draw a dashed reference line at this value.
    step: gridline spacing (default 25, or 50 for wide ranges); labels may be "" to skip a tick."""
    allv = [v for _, vs, _ in sers for v in vs if v is not None] + ([base] if base is not None else [])
    if not allv:
        return ""
    lo, hi = min(0, min(allv)), max(allv) * 1.06
    W, H, L, R, T, B = 680, 260, 40, 64, 16, 30
    X = lambda i: L + i * (W - L - R) / max(len(labels) - 1, 1)
    Y = lambda v: T + (1 - (v - lo) / ((hi - lo) or 1)) * (H - T - B)
    s = f'<svg viewBox="0 0 {W} {H}" role="img" aria-label="{E(title)}">'
    step = step or (25 if hi - lo <= 150 else 50)
    g = 0
    while g <= hi:
        s += (f'<line x1="{L}" x2="{W - R}" y1="{Y(g):.1f}" y2="{Y(g):.1f}" stroke="{RULE}" stroke-width="1"></line>'
              f'<text x="{L - 6}" y="{Y(g) + 4:.1f}" text-anchor="end" font-size="11" fill="{MUTED}">{g:g}</text>')
        g += step
    if base is not None:
        s += f'<line x1="{L}" x2="{W - R}" y1="{Y(base):.1f}" y2="{Y(base):.1f}" stroke="{INK}" stroke-dasharray="4 4" stroke-width="1"></line>'
    for i, lab in enumerate(labels):
        s += f'<text x="{X(i):.1f}" y="{H - 9}" text-anchor="middle" font-size="11" fill="{MUTED}">{E(lab)}</text>'
    ends = []
    for name, vs, col in sers:
        pts = " ".join(f"{X(i):.1f},{Y(v):.1f}" for i, v in enumerate(vs) if v is not None)
        s += f'<polyline points="{pts}" fill="none" stroke="{col}" stroke-width="2.5" stroke-linejoin="round"></polyline>'
        k = max(i for i, v in enumerate(vs) if v is not None)
        s += f'<circle cx="{X(k):.1f}" cy="{Y(vs[k]):.1f}" r="3.5" fill="{col}"></circle>'
        ends.append([Y(vs[k]), fnum(vs[k], dec), col])
    if end_labels:  # nudge end labels apart so they don't overlap
        ends.sort()
        for j in range(1, len(ends)):
            ends[j][0] = max(ends[j][0], ends[j - 1][0] + 14)
        for y, txt, col in ends:
            s += f'<text x="{W - R + 8}" y="{y + 4:.1f}" font-size="12" font-weight="600" fill="{col}">{E(txt)}</text>'
    s += "</svg>"
    legend = '<div class="legend">' + "".join(f'<span><i style="background:{c}"></i>{E(n)}</span>' for n, _, c in sers) + "</div>"
    return f'<figure class="chart"><h3>{E(title)}</h3><div class="plot">{s}{legend}</div><figcaption>{E(caption)}</figcaption></figure>'


def table(title, cols, rows, caption="", right=()):
    rc = lambda i: ' class="r"' if i in right else ""
    th = "".join(f'<th scope="col"{rc(i)}>{E(c)}</th>' for i, c in enumerate(cols))
    tr = "".join("<tr>" + "".join(f"<td{rc(i)}>{E(str(c))}</td>" for i, c in enumerate(r)) + "</tr>" for r in rows)
    return (f'<figure class="chart tblfig"><h3>{E(title)}</h3><div class="tbl"><table><thead><tr>{th}</tr></thead>'
            f'<tbody>{tr}</tbody></table></div><figcaption>{E(caption)}</figcaption></figure>')


def plan(items, title="What this page will add"):
    return f'<div class="plan"><h3>{E(title)}</h3><ul>' + "".join(f"<li>{E(i)}</li>" for i in items) + "</ul></div>"


def text(title, paras):
    return f'<div class="textblock"><h3>{E(title)}</h3>' + "".join(f"<p>{E(p)}</p>" for p in paras) + "</div>"


def bullets(title, items):
    return f'<div class="textblock"><h3>{E(title)}</h3><ul>' + "".join(f"<li>{E(i)}</li>" for i in items) + "</ul></div>"


def section(title, intro, *blocks):
    blocks = [b for b in blocks if b]
    if not blocks:
        return ""
    return (f'<section class="sec"><div class="sech"><h2>{E(title)}</h2>' + (f"<p>{E(intro)}</p>" if intro else "") + "</div>"
            + "".join(blocks) + "</section>")


def src(name, url):
    return (name, url)


# ---------------------------------------------------------------- page shell

CSS = """
:root{--bg:#EEF2F5;--ink:#14213D;--body:#33405C;--muted:#5A6580;--rule:#C9D2DE;--tile:#FFFFFF;--accent:#B42318;
--display:"Fraunces",Georgia,"Times New Roman",serif;--sans:"Instrument Sans",system-ui,-apple-system,"Segoe UI",sans-serif;color-scheme:light}
*{box-sizing:border-box}
body{margin:0;background:var(--bg);color:var(--ink);font-family:var(--sans);font-size:16px;line-height:1.55;
padding:env(safe-area-inset-top,0px) max(16px,env(safe-area-inset-right,0px)) calc(64px + env(safe-area-inset-bottom,0px)) max(16px,env(safe-area-inset-left,0px))}
.wrap{max-width:1080px;margin:0 auto;display:flex;flex-direction:column;gap:40px}
a{color:var(--accent)} a:focus-visible{outline:2px solid var(--accent);outline-offset:2px}
h1,h2,h3{font-family:var(--display);font-weight:700;margin:0;text-wrap:balance}
.kick{font-size:12px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}
.mast{display:flex;flex-direction:column;align-items:center;gap:10px;padding-block:28px 18px;border-bottom:4px double var(--ink);text-align:center}
.mast nav{display:flex;flex-wrap:wrap;justify-content:center;gap:6px 22px;font-size:13px;font-weight:500;letter-spacing:.06em;text-transform:uppercase}
.mast nav a{color:var(--ink);text-decoration:none;border-bottom:1px solid transparent} .mast nav a:hover{border-color:var(--accent)}
.name{font-family:var(--display);font-size:clamp(30px,5vw,44px);font-weight:700;line-height:1;letter-spacing:-.02em;color:var(--ink);text-decoration:none}
.head{display:flex;flex-direction:column;gap:12px}
.head h1{font-size:clamp(34px,5vw,50px);line-height:1.05}
.head .lead{margin:0;font-size:18px;color:var(--body);max-width:68ch}
.badge{display:inline-block;width:fit-content;font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase;padding:3px 8px;border:1px solid var(--ink)}
.badge.warn{color:var(--accent);border-color:var(--accent)}
.badge.planned{border-style:dashed;color:var(--muted);border-color:var(--muted)}
.stats{display:grid;grid-template-columns:repeat(auto-fill,minmax(190px,1fr));gap:10px}
.stats.c3{grid-template-columns:repeat(auto-fill,minmax(max(190px,calc((100% - 20px) / 3)),1fr))}
.stats.c2{grid-template-columns:repeat(auto-fill,minmax(max(190px,calc((100% - 10px) / 2)),1fr))}
.stats.c4{grid-template-columns:repeat(auto-fill,minmax(max(190px,calc((100% - 30px) / 4)),1fr))}
.statgs{display:flex;flex-direction:column;gap:22px}
.statg{display:flex;flex-direction:column;gap:10px}
.statg-h{display:flex;align-items:baseline;gap:10px;flex-wrap:wrap;border-bottom:1px solid var(--rule);padding-bottom:6px}
.statg-h h2{font-size:13px;font-weight:700;letter-spacing:.08em;text-transform:uppercase;font-family:inherit}
.statg-h p{margin:0;font-size:12.5px;color:var(--muted)}
.stat{background:var(--tile);border:1px solid var(--rule);border-radius:4px;padding:14px;display:flex;flex-direction:column;gap:2px;min-height:118px}
.stat b{font-family:var(--display);font-size:32px;line-height:1.1;font-variant-numeric:tabular-nums;order:2;margin-top:auto}
.stat b.na{color:var(--rule)}
.stat span{font-size:13px;font-weight:600;color:var(--ink);order:1}
.stat em{font-style:normal;font-size:12.5px;color:var(--muted);order:3}
.sec{display:flex;flex-direction:column;gap:18px}
.sech{display:flex;flex-direction:column;gap:4px;border-bottom:2px solid var(--ink);padding-bottom:8px}
.sech h2{font-size:28px} .sech p{margin:0;font-size:15px;color:var(--body);max-width:72ch}
figure.chart{margin:0;display:flex;flex-direction:column;gap:8px}
figure.chart h3{font-size:19px}
figure.chart svg{width:100%;height:auto;display:block}
figure.chart figcaption{font-size:12.5px;color:var(--muted)}
svg text{font-family:var(--sans)}
.legend{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--muted)}
.legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:6px}
.two{display:grid;grid-template-columns:repeat(auto-fit,minmax(320px,1fr));gap:28px}
.tbl{overflow-x:auto;border-top:2px solid var(--ink)}
table{border-collapse:collapse;width:100%;font-size:15px}
th{text-align:left;padding:9px 12px;font-size:12px;letter-spacing:.08em;text-transform:uppercase;color:var(--muted);font-weight:600;border-bottom:1px solid var(--rule);white-space:nowrap}
td{padding:9px 12px;border-bottom:1px solid var(--rule);color:var(--body)}
th.r,td.r{text-align:right;font-variant-numeric:tabular-nums}
.receipts{display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,380px),1fr));gap:16px}
.receipt{background:var(--tile);border:1px solid var(--rule);border-radius:4px;padding:22px 24px;display:flex;flex-direction:column;gap:4px}
.receipt .rl{display:flex;justify-content:space-between;gap:16px;padding:9px 0;border-bottom:1px dashed var(--rule);font-size:15px;color:var(--body)}
.receipt .rl span:last-child,.receipt .rt span:last-child{font-variant-numeric:tabular-nums;white-space:nowrap}
.receipt .rt{display:flex;justify-content:space-between;padding-top:12px;font-family:var(--display);font-size:28px;font-weight:700}
.receipt p{margin:4px 0 0;font-size:13px;color:var(--muted)}
.plan,.textblock{border:1px dashed var(--muted);border-radius:4px;padding:16px 20px;display:flex;flex-direction:column;gap:8px}
.textblock{border-style:solid;border-color:var(--rule)}
.plan h3,.textblock h3{font-size:18px} .plan ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:4px;color:var(--body)}
.textblock p{margin:0;color:var(--body)} .textblock ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:6px;color:var(--body)}
.notes ul,.sources ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:5px;color:var(--body);font-size:14.5px}
.note{margin:0;font-size:13px;color:var(--muted)}
.hero{background:var(--tile);border:1px solid var(--rule);border-radius:4px;padding:22px 24px;display:flex;flex-direction:column;gap:16px}
.hero .hn{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 18px}
.hero .hn b{font-family:var(--display);font-size:clamp(48px,8vw,72px);line-height:1;font-variant-numeric:tabular-nums}
.hero .hn .u{font-size:18px;font-weight:600}
.hero .hn .chg{font-size:18px;font-weight:600;color:var(--accent)}
.hero .hs{margin:0;font-size:14px;color:var(--muted)}
.mix{display:flex;width:100%;height:34px;border-radius:3px;overflow:hidden}
.mix span{display:flex;align-items:center;justify-content:center;color:#fff;font-size:13px;font-weight:600;white-space:nowrap;overflow:hidden}
.mixkey{display:flex;flex-wrap:wrap;gap:6px 18px;margin:0;padding:0;list-style:none;font-size:13.5px;color:var(--body)}
.mixkey i{display:inline-block;width:11px;height:11px;border-radius:2px;margin-right:6px;vertical-align:-1px}
.track{font-size:12px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:var(--accent)}
.howto{border:1px solid var(--rule);border-left:4px solid var(--accent);border-radius:4px;background:var(--tile);padding:16px 20px;display:flex;flex-direction:column;gap:8px}
.howto h3{font-size:18px} .howto p{margin:0;color:var(--body)} .howto ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:5px;color:var(--body)}
.read{background:var(--tile);border:1px solid var(--rule);border-left:4px solid var(--ink);border-radius:4px;padding:16px 20px;display:flex;flex-direction:column;gap:8px}
.read[hidden]{display:none}
.read-body{display:flex;flex-direction:column;gap:8px} .read-body p{margin:0;font-size:17px;line-height:1.6;color:var(--body);max-width:72ch}
.read-tag{margin:0;font-size:12.5px;color:var(--muted)}
/* Macro pages: the homepage panel, larger (macro_panel(big=True)) */
.panel.big{background:var(--tile);border:1px solid var(--rule);border-top:3px solid var(--ink);border-radius:4px;padding:22px clamp(14px,3vw,28px) 24px;display:grid;grid-template-columns:minmax(0,5fr) minmax(0,7fr);gap:20px 36px;align-items:start}
.big-stats,.big-chart{display:flex;flex-direction:column;gap:14px;min-width:0}
.panel.big .stat{background:none;border:0;border-radius:0;padding:0;min-height:0;gap:2px}
.panel.big .stat b,.panel.big .stat span{order:0;margin:0}
.panel.big .headline{display:flex;flex-direction:column;gap:6px}
.panel.big .headline b{font-family:var(--display);font-size:clamp(48px,6vw,68px);line-height:1;font-variant-numeric:tabular-nums;color:var(--ink)}
.panel.big .headline span{font-size:15px;font-weight:500;color:var(--muted)}
.panel.big .split{display:grid;grid-template-columns:1fr 1fr;gap:14px}
.panel.big .split .stat b{font-family:var(--display);font-size:32px;line-height:1.1;font-variant-numeric:tabular-nums}
.panel.big .split .stat span,.panel.big .sub .stat span{font-size:13px;font-weight:400;color:var(--muted)}
.panel.big b.na{color:var(--rule)}
.panel.big .vint{display:flex;flex-wrap:wrap;gap:2px 18px;font-size:13px;line-height:1.45;padding:7px 0;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.panel.big .vk{font-size:9.5px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#6B7690;margin-right:2px}
.panel.big .vv{color:var(--ink)} .panel.big .vp{font-weight:600}
.panel.big .sub{grid-column:1/-1;display:grid;grid-template-columns:repeat(auto-fit,minmax(150px,1fr));column-gap:16px;border-top:1px solid var(--rule)}
.panel.big .sub .stat{padding:10px 0;border-bottom:1px solid var(--rule)}
.panel.big .sub .stat b{font-family:var(--display);font-size:22px;font-variant-numeric:tabular-nums}
.panel.big figure.chart h3{display:none}
.panel.big .legend{display:flex;flex-wrap:wrap;gap:14px;font-size:13px;color:var(--muted);margin-top:4px}
.panel.big .legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:6px}
@media (max-width:820px){.panel.big{grid-template-columns:1fr}}
/* Every other page: its homepage tile, larger, beside the page's main chart (lead_panel()) */
.panel.big .headline .hchg{font-size:18px;font-weight:600;color:var(--ink)}
.panel.big .headline .hchg:empty{display:none}
.panel.lead figure.chart h3{display:block;font-size:15px}
.panel.lead .sub .stat em{font-style:normal;font-size:12px;color:var(--muted)}
.lead-sec{display:flex;flex-direction:column}
footer{border-top:4px double var(--ink);padding-top:14px;font-size:13px;color:var(--muted);text-align:center}
"""

STATUS = {"live": "Live data", "partial": "Partly live · draft", "static": "Draft · figures updated by hand", "planned": "Draft · data in development"}
HEALTH = {"failing": "last update failed", "stale": "data out of date"}
# How old a series' newest observation can be, in months, before its page is marked out of
# date. Generous, since most agencies publish with a lag; annual series aren't checked.
STALE_MONTHS = {"daily": 2, "weekly": 3, "monthly": 8, "bimonthly": 9, "quarterly": 12}
# status.json entries written by fetch_data.py, where a problem not marked "(optional)"
# means the fetch failed and the old numbers were kept.
FETCH_DATA_SOURCES = {"fred", "bls", "eia", "eia_gas", "census", "bds", "dolwd", "indeed"}


def status_label(p):
    """The page's status, downgraded when one of its live feeds failed on the last run or
    has gone stale (see feed_health)."""
    st = p.get("status", "live")
    h = p.get("health")
    return f"{STATUS[st]} · {HEALTH[h]}" if h and st in ("live", "partial") else STATUS[st]


def page_specs(p):
    """Every live spec (stat, chart, tile) on a page, as parsed JSON."""
    text = p.get("panel", "") + "".join(p.get("stats", [])) + "".join(p.get("stat_groups", [])) + "".join(b for b in p.get("body", []) if b)
    out = [json.loads(html.unescape(m)) for m in re.findall(r'data-(?:spec|chart|pspec)="([^"]*)"', text)]
    t = p.get("tile") or {}
    out += [t[k] for k in ("main",) if isinstance(t.get(k), dict)]
    return out


def feed_refs(obj, acc):
    if isinstance(obj, dict):
        if isinstance(obj.get("file"), str):
            acc.setdefault(obj["file"], set())
            if isinstance(obj.get("series"), str):
                acc[obj["file"]].add(obj["series"])
        for v in obj.values():
            feed_refs(v, acc)
    elif isinstance(obj, list):
        for v in obj:
            feed_refs(v, acc)
    return acc


def months_old(d, today):
    try:
        y, m = int(d[:4]), int(d[5:7]) if len(d) >= 7 else 1
    except ValueError:
        return 0
    return (today.year - y) * 12 + today.month - m


def feed_health(p, status, today):
    """'failing' if a data file the page reads had a required series fail on the last
    fetch (the old numbers are still shown), 'stale' if a series it shows is far older
    than its frequency allows, otherwise None. Returns (health, reason)."""
    refs = feed_refs(page_specs(p), {})
    for f in sorted(refs):
        info = status.get(f) or {}
        if info.get("source") not in FETCH_DATA_SOURCES:
            continue        # freight, railroad: per-source notes; the page still updates
        hard = [x for x in info.get("problems", []) if not x.endswith("(optional)")]
        if hard:
            return "failing", f"{f}: {hard[0][:160]}"
    for f, sids in sorted(refs.items()):
        series = load(f).get("series") or {}
        for sid in sorted(sids):
            s = series.get(sid) or {}
            lim = STALE_MONTHS.get(s.get("freq"))
            if lim and s.get("dates") and months_old(s["dates"][-1], today) > lim:
                return "stale", f"{f} {sid}: latest {s['dates'][-1]}"
    return None, None


def mark_health(P):
    status, today = load("status"), Date.today()
    for p in P:
        if p.get("custom") or p.get("status", "live") not in ("live", "partial"):
            continue
        h, why = feed_health(p, status, today)
        if h:
            p["health"] = h
            print(f"  {p['slug']}: {HEALTH[h]} ({why})")


# "The read": filled from data/summaries.json by site/js/read.js; hidden until a page has one.
READ_BOX = '<div class="read" data-slug="{slug}" hidden><span class="kick">The read</span><div class="read-body"></div><p class="read-tag"></p></div>'


def page_html(p):
    stats = "".join(p.get("stats", []))
    body = "".join(b for b in p.get("body", []) if b)
    notes = "".join(f"<li>{E(n)}</li>" for n in p.get("notes", []) if n)
    srcs = "".join(f'<li><a href="{E(u)}" target="_blank" rel="noopener">{E(n)}</a></li>' for n, u in p.get("sources", []))
    st = p.get("status", "live")
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>{E(p['title'])} · Two Cents for Alaska</title>
<meta name="description" content="{E(p['lead'][:155])}">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Instrument+Sans:wght@400;500;600&display=swap">
<style>{CSS}</style>
</head>
<body>
<!-- Built by scripts/build_pages.py. Edit the PAGES entry there, not this file. -->
<div class="wrap">
<header class="mast">
  {NAV}
  <a class="name" href="/">Two Cents for Alaska</a>
</header>
<div class="head">
  <span class="kick">{E(p['group'])}</span>
  <h1>{E(p['title'])}</h1>
  <span class="badge{' planned' if st in ('planned', 'static') else ' warn' if p.get('health') else ''}">{E(status_label(p))}</span>
  <p class="lead">{E(p['lead'])}</p>
</div>
{p.get("panel", "")}
{'' if st == 'planned' else READ_BOX.format(slug=E(p['slug']))}
{f'<div class="stats{" c" + str(p["stats_cols"]) if p.get("stats_cols") else ""}">{stats}</div>' if stats else ''}
{f'<div class="statgs">{"".join(p["stat_groups"])}</div>' if p.get("stat_groups") else ''}
{body}
{f'<section class="sec notes"><div class="sech"><h2>Data notes</h2></div><ul>{notes}</ul></section>' if notes else ''}
{f'<section class="sec sources"><div class="sech"><h2>Sources</h2></div><ul>{srcs}</ul></section>' if srcs else ''}
<footer>Built from public data. <a href="/sources/">All sources</a> · <a href="/terms/">Terms and privacy</a> · <a href="/">Front page</a></footer>
</div>
<script src="/js/ind.js"></script>
<script src="/js/read.js"></script>
<script>try{{var o=JSON.parse(localStorage.getItem("tc_opened")||"{{}}");o[{json.dumps(p["slug"])}]=Date.now();localStorage.setItem("tc_opened",JSON.stringify(o))}}catch(e){{}}</script>
</body>
</html>
"""


# ---------------------------------------------------------------- page helpers that read data files

def lfp_age_table():
    d = load("lfp-age")
    ser = d.get("series") or {}
    ages = ["16-19", "20-24", "25-29", "30-34", "35-44", "45-54", "55-59", "60-64", "65-74", "75+"]
    if not ser.get("AK:25-29"):
        return '<p class="note">Participation by age loads with the next data refresh after the Census Bureau API key is set.</p>'
    yr = ser["AK:25-29"]["dates"][-1]
    rows = []
    for a in ages:
        ak, us = at(d, f"AK:{a}", yr), at(d, f"US:{a}", yr)
        rows.append([a.replace("-", "–"), fnum(ak, 1, suffix="%"), fnum(us, 1, suffix="%"), fnum(ak - us, 1, sign=True) if ak is not None and us is not None else "—"])
    return table(f"Participation by age, {yr[:4]}", ["Age", "Alaska", "U.S.", "Difference (pts)"], rows,
                 "Percent in the labor force. Source: Census Bureau, ACS 1-year, table S2301.", right=(1, 2, 3))


def qcew_blocks():
    q = load("qcew")
    out = []
    a = q.get("annual")
    if a:
        rows = [(x["name"], x["wage"]) for x in a.get("sectors", [])] + [(x["name"], x["wage"]) for x in a.get("government", [])]
        rows.sort(key=lambda r: -r[1])
        out.append(hbar(f"Average weekly wage by industry, {a['year']}", rows,
                        f"All jobs covered by unemployment insurance, annual average. Statewide: ${a['total']['wage']:,.0f}. Industries BLS withholds to protect employer confidentiality are left out. Source: BLS QCEW.",
                        prefix="$", highlight=r"government$", lw=250))
        if a.get("boroughs"):
            out.append(hbar(f"Average weekly wage by borough or census area, {a['year']}", [(x["name"], x["wage"]) for x in a["boroughs"]],
                            "All covered jobs located in each area (by where people work, not where they live). Source: BLS QCEW.", prefix="$", highlight=r"^(Anchorage|Matanuska-Susitna|Fairbanks North Star|Juneau)$", lw=190))
    h = q.get("history")
    if h and len(h.get("years", [])) > 3:
        out.append(vbars("Average weekly wage, all covered jobs, Alaska", [str(y) for y in h["years"]], h["wages"],
                         "Annual average, current dollars. Source: BLS QCEW.", prefix="$"))
    if not out:
        out.append('<p class="note">QCEW wages load with the next data refresh.</p>')
    return out


def qcew_stats():
    q = load("qcew")
    out = []
    qq = q.get("quarter")
    if qq and qq.get("total"):
        t = qq["total"]
        out.append(stat("Average weekly wage, all jobs", f"Q{qq['qtr']} {qq['year']} · QCEW", value=fnum(t["wage"], prefix="$")))
        if t.get("chg_pct") is not None:
            out.append(stat("Weekly wage vs. a year earlier", f"Q{qq['qtr']} {qq['year']}", value=fnum(t["chg_pct"], 1, suffix="%", sign=True)))
    return out


# ---------------------------------------------------------------- pages

ALERT_CSS = """<style>
.al{display:flex;flex-direction:column;gap:12px}.al-sum{margin:0;font-size:16px;color:var(--body)}.al-sum b{font-family:var(--display);font-size:24px;color:var(--ink)}
.al-grid{display:grid;grid-template-columns:repeat(auto-fill,minmax(250px,1fr));gap:10px}
.al-hub{background:var(--tile);border:1px solid var(--rule);border-radius:4px;padding:12px 14px}.al-hub h4{margin:0 0 6px;font-size:14px;font-family:var(--sans)}
.al-hub ul{margin:0;padding:0;list-style:none;display:flex;flex-direction:column;gap:5px}.al-hub li{font-size:14px;color:var(--body);display:flex;flex-direction:column;border-left:3px solid var(--rule);padding-left:8px}
.al-hub li.warn{border-color:var(--accent)}.al-hub li.warn span{color:var(--ink);font-weight:600}.al-hub li em{font-style:normal;font-size:12.5px;color:var(--muted)}
.al-clear{margin:0;font-size:13px;color:var(--muted)}
</style>"""


def disruption_page(G, tile):
    """Weather and port disruption flags: live NWS alerts (js/alerts.js), daily log (disruptions.json), hand-kept notices."""
    D = "disruptions"
    notices = manual("disruption-notices").get("notices", [])
    live = ('<div id="live-alerts" class="al"><p class="note">Loading alerts from the National Weather Service…</p></div>'
            + ALERT_CSS + '<script src="/js/alerts.js" defer></script>')
    notice_tbl = (table("Logged notices", ["Date", "Place", "What happened", "Source"],
                        [(n.get("date", "") + (f" to {n['end']}" if n.get("end") else ""), n.get("place", ""), n.get("what", ""), n.get("source", "")) for n in notices],
                        "Kept by hand in data/manual/disruption-notices.json.")
                  if notices else text("Nothing logged yet", ["Port closures, sailing delays, highway closures and early ends to river barge season go here as they happen. Weather alerts above are automatic; these are added by hand."]))
    return dict(slug="disruptions", group=G, title="Weather and port disruptions", row="Physical volumes", status="live",
        lead="Storms, sea and river ice, extreme cold and port or terminal bottlenecks cause short, sharp spikes in freight delays, spoilage and inventory costs that monthly and annual numbers smooth away. This page flags them as they happen at the places Alaska's freight moves through.",
        stats=[stat("Disruption alerts in effect", "At the morning check · {date}", {"file": D, "series": "active"}),
               stat("New alerts, past 7 days", "All disruption types · {date}", {"file": D, "series": "issued7:all"}),
               stat("Snow and ice storms", "New alerts, past 7 days", {"file": D, "series": "issued7:winter"}),
               stat("Wind and seas", "Gales, storms, freezing spray · past 7 days", {"file": D, "series": "issued7:wind"})],
        body=[section("In effect now", "Weather alerts that can hold up trucks, barges, ships, trains or planes, sorted by freight hub. Warnings are marked in red.", live),
              section("Port, terminal and road notices", "Disruptions the weather service doesn't cover.", notice_tbl)],
        notes=["Counts include warnings, watches and advisories for the alert types listed in data/manual/disruption-rules.json; small craft advisories are left out because they run most days somewhere in the Gulf.",
               "An alert is placed in a hub when its area description names a place in that hub. Alerts for other areas are grouped as elsewhere in Alaska.",
               "Sea and river ice conditions, highway closures and port operations are not in the weather alerts feed; see the links below."],
        sources=[src("National Weather Service, active alerts for Alaska (api.weather.gov)", "https://api.weather.gov/alerts/active?area=AK"),
                 src("NWS Alaska Sea Ice Program", "https://www.weather.gov/afc/ice"),
                 src("Alaska 511, road conditions and closures", "https://511.alaska.gov/"),
                 src("Port of Alaska", "https://www.portofalaska.com/"),
                 src("Alaska Marine Highway System, service notices", "https://dot.alaska.gov/amhs/")],
        tile=tile({"file": D, "series": "active"}, {"file": D, "series": "issued7:all", "after": " new in 7 days"}, unit="active weather alerts at freight hubs",
                  period="As of {date}", cadence="Daily", source="National Weather Service"))


AMHS_CSS = """<style>
.fleetbox{border:2px solid var(--ink);background:var(--tile);padding:18px 20px;display:flex;flex-direction:column;gap:16px}
.fleetbox .fbh{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:6px 16px}
.fleetbox .fbh h3{font-size:20px}
.fleetbox .fbh span{font-size:13px;color:var(--muted)}
.vlist{display:grid;grid-template-columns:repeat(auto-fill,minmax(230px,1fr));gap:10px}
.vcard{border:1px solid var(--rule);border-left:5px solid var(--muted);padding:10px 12px;display:flex;flex-direction:column;gap:3px;font-size:14px;color:var(--body)}
.vcard b{font-family:var(--display);font-size:17px;color:var(--ink)}
.vcard .st{font-size:12px;font-weight:600;letter-spacing:.06em;text-transform:uppercase}
.vcard.service{border-left-color:#2E7D4F}.vcard.service .st{color:#2E7D4F}
.vcard.disrupted{border-left-color:var(--accent)}.vcard.disrupted .st{color:var(--accent)}
.vcard.shipyard{border-left-color:#C2610C}.vcard.shipyard .st{color:#C2610C}
.vcard.layup .st,.vcard.out .st{color:var(--muted)}
.vcard em{font-style:normal;font-size:12px;color:var(--muted)}
.notices{margin:0;padding-left:18px;font-size:14px;color:var(--body);display:flex;flex-direction:column;gap:6px}
.notices b{color:var(--ink)}
</style>"""


def amhs_page(G, tile):
    """Alaska Marine Highway System: traffic vs. departures, corridors, live fleet status."""
    am = manual("amhs")
    fl = load("amhs-fleet")
    y, pa, ve = am.get("years", []), am.get("passengers", []), am.get("vehicles", [])
    dp = am.get("departures", {})
    dy = dp.get("years", [])
    dt = [a + b for a, b in zip(dp.get("southeast", []), dp.get("southwest", []))]
    pct = lambda a, b: (a / b - 1) * 100 if a and b else None
    val = lambda ys, vs, yr: vs[ys.index(yr)] if yr in ys else None
    last = y[-1] if y else ""
    p_now, p_prev = (pa[-1], pa[-2]) if len(pa) > 1 else (None, None)
    d_now, d_prev = (dt[-1], dt[-2]) if len(dt) > 1 else (None, None)
    p_peak = max(pa) if pa else None
    p_peak_y = y[pa.index(p_peak)] if pa else ""
    v_peak = max(ve) if ve else None
    v_peak_y = y[ve.index(v_peak)] if ve else ""
    d_peak = max(dt) if dt else None
    d_peak_y = dy[dt.index(d_peak)] if dt else ""

    # 1. hero + supply counterweight
    vessels = fl.get("vessels", [])
    nfleet = sum(v.get("kind") != "layup" for v in vessels)
    laid = [v["name"] for v in vessels if v.get("kind") == "layup"]
    stats = [stat(f"Passengers, {last}", f"{fnum(pct(p_now, p_prev), 1, suffix='%', sign=True)} from {y[-2] if len(y) > 1 else ''}",
                  value=fnum(p_now / 1000, 0, suffix="K") if p_now else "—"),
             stat("Vessels operating", f"Of {nfleet} not laid up · {{date}}", {"file": "amhs-fleet", "series": "operating"}),
             stat(f"Port departures, {last}", f"{fnum(pct(d_now, d_prev), 1, suffix='%', sign=True)} from {dy[-2] if len(dy) > 1 else ''} · {fnum(pct(d_now, val(dy, dt, '2015')), 0, suffix='%', sign=True)} since 2015",
                  value=fnum(d_now)),
             stat(f"Passengers vs. {p_peak_y} peak", f"Vehicles {fnum(pct(ve[-1], v_peak), 0, suffix='%', sign=True)} vs. {v_peak_y}" if ve else "",
                  value=fnum(pct(p_now, p_peak), 0, suffix="%", sign=True))]

    # 2. indexed trend, 2015 = 100
    yrs = [str(x) for x in range(2015, int(last) + 1)] if last else []
    idx = lambda ys, vs: [round(val(ys, vs, x) / val(ys, vs, "2015") * 100, 1) if val(ys, vs, x) and val(ys, vs, "2015") else None for x in yrs]
    ip, iv, idp = idx(y, pa), idx(y, ve), idx(dy, dt)
    ppd = lambda yr: val(y, pa, yr) / val(dy, dt, yr) if val(y, pa, yr) and val(dy, dt, yr) else None
    trend = section("Traffic and the sailings behind it",
        f"Passengers, vehicles and port departures, each indexed to 2015 = 100. Riders came back faster than sailings after 2020, "
        f"from {fnum(ppd('2021'), 0)} passengers per departure in 2021 to {fnum(ppd(last), 0)} in {last}, but both have stalled: "
        f"departures fell {fnum(-pct(d_now, d_prev) if d_prev else None, 1)}% in {last} and passengers slipped with them. "
        f"The long slide is older and deeper: passengers are down {fnum(-pct(p_now, p_peak) if p_peak else None, 0)}% from {p_peak_y}, "
        f"vehicles {fnum(-pct(ve[-1], v_peak) if v_peak else None, 0)}% from {v_peak_y} and departures {fnum(-pct(d_now, d_peak) if d_peak else None, 0)}% from {d_peak_y}.",
        lines("Indexed traffic, 2015 = 100", yrs,
              [("Passengers", ip, BLUE), ("Vehicles", iv, ORANGE), ("Port departures", idp, "#2E7D4F")],
              f"Port departures are vessel departures from each port, Southeast and Southwest combined. "
              f"Passengers per departure: {fnum(ppd('2015'), 0)} in 2015, {fnum(ppd('2019'), 0)} in 2019, {fnum(ppd(last), 0)} in {last}. "
              f"Source: AMHS Annual Traffic Volume Reports.", dec=0, base=100),
        vbars("Passengers since 1995, thousands", y, [round(x / 1000) for x in pa],
              f"Calendar years. Source: {am.get('source', '')}.", dec=0, show_values=True))

    # 3. corridors
    cr = am.get("corridors", {})
    rows = cr.get("rows", [])
    tp = sum(r["passengers"] for r in rows) or 1
    trows = [[r["name"], r["vessels"], fnum(r["passengers"]), f"{r['passengers'] / tp * 100:.0f}%", fnum(r["vehicles"]), fnum(r["sailings"]),
              fnum(r["passengers"] / r["sailings"], 0) if r.get("sailings") else "—"] for r in rows]
    if rows:
        trows.append(["Total", "", fnum(tp), "100%", fnum(sum(r["vehicles"] for r in rows)), fnum(sum(r["sailings"] for r in rows)),
                      fnum(tp / sum(r["sailings"] for r in rows), 0)])
    corridors = section("Where the ferries run",
        "Day boats and shuttles in northern Southeast carry most riders. The mainline Columbia makes the fewest, longest trips and is the only link to Bellingham; "
        "no cross-Gulf trips ran in 2024 or 2025.",
        table(f"Traffic by corridor, {cr.get('year', '')}", ["Corridor", "Vessels", "Passengers", "Share", "Vehicles", "Sailings", "Passengers per sailing"],
              trows, f"Built from each vessel's {cr.get('year', '')} totals in the AMHS traffic report; the corridor sums match the system totals. Sailings are link-volume trips. "
              "Commercial container vans by corridor: AMHS's recent traffic reports don't publish van counts, so this column is still to come.",
              right=(2, 3, 4, 5, 6)))

    # 4. live fleet
    def card(v):
        k = "disrupted" if v.get("disrupted") else v.get("kind", "other")
        st = "In service · disrupted" if v.get("disrupted") else v.get("status", "")
        built = am.get("fleet_built", {}).get(v["name"])
        return (f'<div class="vcard {k}"><span class="st">{E(st)}</span><b>{E(v["name"])}</b><span>{E(v.get("note", ""))}</span>'
                + (f"<em>Built {built}</em>" if built else "") + "</div>")
    order = {"disrupted": 0, "service": 1, "shipyard": 2, "out": 3, "layup": 4, "other": 5}
    vs_sorted = sorted(vessels, key=lambda v: order["disrupted" if v.get("disrupted") else v.get("kind", "other")])
    act = [n for n in fl.get("notices", []) if n.get("active")]
    notices = ("<ul class=\"notices\">" + "".join(f"<li><b>{E(n['title'])}.</b> {E(n['text'][:260] + ('…' if len(n['text']) > 260 else ''))}</li>" for n in act[:5]) + "</ul>"
               if act else '<p class="note">No AMHS service notices about cancellations or repairs at the last check.</p>')
    op = (fl.get("series", {}).get("operating") or {}).get("dates") or [""]
    day = lambda d: f"{MON[int(d[5:7]) - 1]} {int(d[8:10])}, {d[:4]}" if d and len(d) >= 10 else "—"
    checked = day(op[-1])
    fu = fl.get("fleet_updated")
    box = (AMHS_CSS + '<div class="fleetbox"><div class="fbh"><h3>Fleet today</h3>'
           f'<span>Checked {E(checked)} · AMHS fleet page last updated {E(day(fu))}</span></div>'
           f'<div class="vlist">{"".join(card(v) for v in vs_sorted)}</div>'
           f'<div><h3 style="font-size:17px;margin-bottom:6px">Service notices</h3>{notices}</div></div>')
    fleet = section("Fleet status",
        "Which ships are sailing, from the AMHS fleet page and service notices, checked every morning. A ship listed in service counts as disrupted while a notice about cancellations or repairs names it.",
        box)

    srcs = [src("Alaska Marine Highway System, Fleet Status", "https://dot.alaska.gov/amhs/fleet/fleet_status.shtml"),
            src("Alaska Marine Highway System, service notices", "https://dot.alaska.gov/amhs/index.shtml"),
            src(am.get("source", "Alaska Marine Highway System, Annual Traffic Volume Report"), am.get("url") or "https://dot.alaska.gov/amhs/doc/ATVR/atvr_2025.pdf"),
            src("AMHS Annual Traffic Volume Reports 2018, 2020, 2022, 2024 (port departures)", "https://dot.alaska.gov/amhs/reports.shtml")]
    return dict(slug="amhs", group=G, title="Alaska Marine Highway System", row="Physical volumes", status="partial",
        lead="The state-run ferry system carries people, cars and freight vans between Southeast, Southcentral and Southwest Alaska. For many coastal towns off the road system it is the only highway, so its ridership tracks both the fleet's condition and the economies of the communities it serves.",
        stats=stats, body=[trend, corridors, fleet],
        notes=["Traffic counts are calendar-year totals of passengers and vehicles boarding AMHS vessels, including contract vessels.",
               "Southwest includes Prince William Sound, Kodiak, the Kenai Peninsula and the Aleutian chain.",
               f"Vessels operating counts ships the AMHS fleet page lists in service, less any named in an active cancellation or repair notice, out of the {nfleet} ships not laid up"
               + (f" (the page also lists {' and '.join(laid)}, laid up)." if laid else "."),
               "AMHS's fleet page is updated irregularly; service notices on the AMHS home page are usually more current."],
        sources=srcs,
        tile=tile(value=fnum(p_now / 1000, 0, suffix="K") if p_now else "—", change=f"{fnum(pct(p_now, p_prev), 1, suffix='%', sign=True)} y/y" if p_prev else "",
                  unit="ferry passengers",
                  period=f"Jan–Dec {last}" if last else "No data yet", cadence="Yearly", source="AMHS traffic report", track=["amhs_traffic"]))


def oil_page(G, tile):
    """North Slope oil: ANS price and spreads, production, oil and gas jobs (oil.json, key-sectors)."""
    O = "oil"
    oil = load(O).get("series", {})
    log_start = (oil.get("ANS-WC") or {}).get("dates", [None])[0]
    usd = {"prefix": "$", "dec": 2}
    return dict(slug="north-slope-oil", group=G, title="North Slope oil", row="Physical volumes", status="live",
        lead="The price of Alaska North Slope crude, how much of it flows and how full the Trans-Alaska Pipeline runs. Oil still pays a large share of the state's unrestricted budget through production tax, royalties and property tax, and oil field hiring and spending follow the price within months, so it is one of the quickest signals for the state budget and the resource economy.",
        stats=[stat("ANS crude, West Coast", "Dollars per barrel · {date}", {"file": O, "series": "ANS-WC", **usd}),
               stat("ANS minus Brent", "Spread, dollars per barrel · {date}", {"file": O, "series": "ANS-BRENT", **usd, "sign": True}),
               stat("ANS minus WTI", "Spread, dollars per barrel · {date}", {"file": O, "series": "ANS-WTI", **usd, "sign": True}),
               stat("North Slope production", "Barrels per day · {date}", {"file": O, "series": "ANS-PROD", "dec": 0}),
               stat("Alaska production, weekly", "vs. same week a year earlier · {date}", {"file": O, "series": "AK-PROD-W", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Oil and gas jobs", "Change from a year earlier · {date}", {"file": "key-sectors", "series": "Oil & Gas", "calc": "yoy_diff", "sign": True})],
        body=[section("Price", "ANS is priced on delivery to West Coast refineries, so it trades against Pacific basin crudes and can sit above or below the two global benchmarks.",
                      chart("Crude oil spot prices, daily", "line",
                            [{"file": O, "id": "ANS-WC", "label": "ANS"}, {"file": O, "id": "BRENT", "label": "Brent"}, {"file": O, "id": "WTI", "label": "WTI"}],
                            "Dollars per barrel. ANS: Alaska Department of Revenue via DNR, logged daily" + (f" since {month(log_start)}" if log_start else "")
                            + ". Brent and WTI: EIA via FRED. Latest: {date}.", prefix="$", zero=False, **{"from": "2025-01-01"}),
                      chart("ANS first purchase price, monthly", "line", [{"file": O, "id": "ANS-FPP", "label": "ANS"}],
                            "What first buyers paid for North Slope crude, dollars per barrel, as reported to EIA. A long monthly record to set the daily West Coast price against. Latest: {date}. Source: EIA, Petroleum Marketing Monthly.",
                            prefix="$", zero=False, **{"from": "2005-01-01"})),
              section("Production", "North Slope output, daily as reported to the state, weekly and monthly from EIA.",
                      chart("North Slope production, daily", "line", [{"file": O, "id": "ANS-PROD", "label": "ANS", "scale": 0.001}],
                            "Thousand barrels per day, as posted each day. Fills in as the daily log grows. Source: Alaska Department of Revenue via DNR.", dec=0, suffix="k", zero=False),
                      chart("Alaska crude production, weekly", "line", [{"file": O, "id": "AK-PROD-W", "label": "Alaska"}],
                            "Thousand barrels per day, EIA weekly estimate. Output dips each late summer for field maintenance. Latest: week ending {date}.", dec=0, suffix="k", zero=False, **{"from": "2022-01-01"}),
                      chart("Alaska crude production, monthly", "line", [{"file": O, "id": "AK-PROD-M", "label": "Alaska"}],
                            "Thousand barrels per day. Peak: 1988. Latest: {date}. Source: EIA.", dec=0, suffix="k", **{"from": "1977-01-01"})),
              section("Pipeline throughput", "Nearly all North Slope oil reaches market through the 800-mile Trans-Alaska Pipeline (TAPS) to Valdez. "
                      "Less oil means slower, colder flow, which raises operating costs and risks, so how full the line runs matters as much as how much it carries.",
                      '<div class="stats">' + "".join([
                          stat("TAPS throughput", "Barrels per day · {date}", {"file": O, "series": "TAPS-M", "dec": 0}),
                          stat("Capacity used", "Of today's 1.14 million bbl/day maximum · {date}", {"file": O, "series": "TAPS-UTIL-M", "dec": 1, "suffix": "%"}),
                          stat("Year to date", "Daily average, barrels · through {date}", {"file": O, "series": "TAPS-YTD", "dec": 0}),
                          stat("Of original design capacity", "Annual average vs. 2.14 million bbl/day · {date}", {"file": O, "series": "TAPS-UTIL-A", "dec": 1, "suffix": "%"})]) + "</div>",
                      chart("TAPS throughput, monthly", "line",
                            [{"file": O, "id": "TAPS-M", "label": "TAPS", "scale": 0.001}],
                            "Thousand barrels per day entering Pump Station 1, monthly average. Alyeska posts only the latest six months, so this page keeps its own log, which starts in May 2026 and grows each month. Latest: {date}. Source: Alyeska Pipeline Service Co.",
                            dec=0, suffix="k", zero=False, **{"from": "2026-05-01"}),
                      chart("Capacity used, monthly", "line", [{"file": O, "id": "TAPS-UTIL-M", "label": "Capacity used"}],
                            "Throughput as a percent of the 1.14 million barrels a day the line can move with its four operating pump stations (Alyeska TAPS Factbook). Latest: {date}.",
                            dec=0, suffix="%", **{"from": "2026-05-01"}),
                      chart("TAPS throughput since 1977, annual", "bars", [{"file": O, "id": "TAPS-A", "label": "TAPS", "scale": 0.001}],
                            "Thousand barrels per day, calendar-year average. Peak: 2.03 million in 1988. Latest: {date}. Source: Alyeska Pipeline Service Co.",
                            dec=0, suffix="k"),
                      chart("Share of original design capacity, annual", "line", [{"file": O, "id": "TAPS-UTIL-A", "label": "Share of design capacity"}],
                            "Annual average throughput as a percent of the roughly 2.14 million barrels a day the line was built to carry with all pump stations running. Latest: {date}.",
                            dec=0, suffix="%")),
              section("Jobs", "Oil and gas payroll jobs react to the price with a lag of months, as companies add or drop rigs and contractors.",
                      chart("Oil and gas payroll jobs", "line", [{"file": "key-sectors", "id": "Oil & Gas", "label": "Oil and gas", "scale": 0.001}],
                            "Thousands of jobs, not seasonally adjusted. Latest: {date}. Source: Alaska DOLWD.", dec=1, suffix="k", zero=False, **{"from": "2014-01-01"}),
                      chart("Oil and gas jobs, change from a year earlier", "line", [{"file": "key-sectors", "id": "Oil & Gas", "label": "Oil and gas", "transform": "yoy_diff"}],
                            "Jobs, against the same month a year earlier.", dec=0, **{"from": "2016-01-01"}))],
        notes=["The West Coast price is the daily ANS spot assessment the Department of Revenue uses to value oil for production tax and royalties; the state publishes only the current day, so this page keeps its own log.",
               "Weekly and monthly production from EIA covers all of Alaska; Cook Inlet adds only a small amount to the North Slope.",
               "Spreads compare same-day spot prices. ANS has traded at a premium when Pacific basin supply is tight.",
               "TAPS throughput is crude entering Pump Station 1, as reported by Alyeska each month. The log also holds November and December 2025 for year-over-year comparisons; December is worked out from Alyeska's 2025 annual total less its November year-to-date total. January to April 2026 are missing because Alyeska had already dropped them from its page.",
               "Capacity used is measured two ways. Against today's maximum: Alyeska idled most of the original pump stations as flow fell, and the four still running (1, 3, 4 and 9) can move about 1.14 million barrels a day, with drag reducing agent needed above 750,000. Against the original design: about 2.14 million barrels a day with all pump stations, which the line nearly reached in 1988."],
        sources=[src("Alaska DNR, Division of Oil and Gas, current numbers", "https://dog.dnr.alaska.gov/Newsroom/Index"),
                 src("FRED, WTI spot price (DCOILWTICO)", "https://fred.stlouisfed.org/series/DCOILWTICO"),
                 src("FRED, Brent spot price (DCOILBRENTEU)", "https://fred.stlouisfed.org/series/DCOILBRENTEU"),
                 src("EIA, Weekly Petroleum Status Report, Alaska field production", "https://www.eia.gov/dnav/pet/PET_SUM_SNDW_A_EPC0_FPF_MBBLPD_W.htm"),
                 src("EIA, Alaska field production of crude oil, monthly", "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=MCRFPAK2&f=M"),
                 src("EIA, domestic crude oil first purchase prices", "https://www.eia.gov/dnav/pet/pet_pri_dfp1_k_m.htm"),
                 src("Alyeska Pipeline Service Co., historic TAPS throughput", "https://alyeska-pipe.com/historic-throughput/"),
                 src("Alyeska Pipeline Service Co., TAPS Factbook (2024 update)", "https://alyeska-pipe.com/wp-content/uploads/2025/01/24-APSC-0352-FACTBOOK-UPDATE-FOR-WEB-FINAL1_AA.pdf")],
        tile=tile({"file": O, "series": "ANS-WC", **usd}, {"file": O, "series": "ANS-BRENT", **usd, "sign": True, "after": " vs. Brent"}, unit="ANS crude, per barrel",
                  period="{date}", cadence="Daily", source="Alaska DNR"))


# (label, DOLWD key-sectors name or None, FRED payroll id in air-cargo.json, hours id in hours.json, hours label)
CLAIMS_SECTORS = [
    ("Oil and gas", "Oil & Gas", None, None, "not published for Alaska"),
    ("Construction", "Construction", None, "SMU02000002000000002", "construction"),
    ("Health care", "Health Care", None, None, "not published for Alaska"),
    ("Leisure and hospitality", "Leisure & Hospitality", None, "SMU02000007000000002", "leisure and hospitality"),
    ("Transportation and warehousing", None, "SMU02000004340008901", "SMU02000004000000002", "trade, transportation, utilities"),
]


def claims_page(G, tile):
    """Weekly UI claims (claims.json) plus sector jobs (key-sectors, air-cargo) and hours (hours.json)."""
    ks, ac, hr = load("key-sectors"), load("air-cargo"), load("hours")
    d0, tot = last(ks, "Total Nonfarm")
    rows = []
    for lab, dname, fid, hid, hlab in CLAIMS_SECTORS:
        src_d, sid, k = (ks, dname, 1) if dname else (ac, fid, 1000)
        dd, v = last(src_d, sid)
        p = at(src_d, sid, year_ago(dd)) if dd else None
        hd, h = last(hr, hid) if hid else (None, None)
        hp = at(hr, hid, year_ago(hd)) if hd else None
        rows.append((lab, v * k if v is not None else None, (v - p) * k if v is not None and p is not None else None,
                     (v / p - 1) * 100 if v and p else None, dd, h, h - hp if h is not None and hp is not None else None, hlab, hd))
    t_change = d0 and tot is not None and at(ks, "Total Nonfarm", year_ago(d0))
    total_chg = tot - t_change if t_change else None
    sector_tbl = table("Five sectors, change from a year earlier",
                       ["Sector", "Jobs", "Change", "Percent", "Weekly hours", "Hours change", "Hours measure"],
                       [(r[0], fnum(r[1]), fnum(r[2], sign=True), fnum(r[3], 1, suffix="%", sign=True),
                         fnum(r[5], 1), fnum(r[6], 1, sign=True), r[7]) for r in rows],
                       (f"Jobs: {month(d0)}, not seasonally adjusted" if d0 else "Jobs: latest month")
                       + (f"; all industries {fnum(total_chg, sign=True)} from a year earlier" if total_chg is not None else "")
                       + ". Oil and gas, construction, health care and leisure from Alaska DOLWD; transportation and warehousing from BLS. "
                       + "Hours are average weekly hours of all employees in the broader sector BLS publishes for Alaska (BLS state CES via FRED); BLS does not publish hours for Alaska's oil and gas or health care workers.",
                       right=(1, 2, 3, 4, 5)) if any(r[1] is not None for r in rows) else ""
    share = ""
    if total_chg and rows[0][2] is not None and total_chg > 0:
        share = text("Where the year's job growth came from", [
            f"Alaska had {fnum(total_chg)} more payroll jobs in {month(d0)} than a year earlier. By sector: "
            + ", ".join(f"{r[0].lower()} {fnum(r[2], sign=True)}" + (f" ({month(r[4])})" if r[4] and r[4] != d0 else "") for r in rows if r[2] is not None)
            + ". Other sectors account for the difference."])
    CL = "claims"
    return dict(slug="jobless-claims", group=G, title="Jobless claims", row="Labor market", status="live",
        lead="Weekly unemployment insurance claims are the earliest read on layoffs: they come out every Thursday, weeks before the monthly payroll count. Below them, jobs and weekly hours in five sectors that swing the most, since employers often cut hours before they cut people.",
        stats=[stat("Initial claims, week ending {date}", "New UI claims, not seasonally adjusted", {"file": CL, "series": "AKICLAIMS"}),
               stat("vs. same week a year earlier", "Initial claims", {"file": CL, "series": "AKICLAIMS", "calc": "yoy_pct", "dec": 0, "suffix": "%", "sign": True}),
               stat("Continued claims, {date}", "People drawing benefits", {"file": CL, "series": "AKCCLAIMS"}),
               stat("Insured unemployment rate", "Share of covered jobs · {date}", {"file": CL, "series": "AKINSUREDUR", "dec": 1, "suffix": "%"})],
        body=[section("Weekly claims", "Alaska's claims follow the seasons: they jump each fall and winter as seafood processing, construction and tourism wind down, so compare a week with the same week a year earlier.",
                      chart("Initial claims, weekly", "line", [{"file": CL, "id": "AKICLAIMS", "label": "Alaska"}],
                            "New unemployment insurance claims filed each week. Latest: week ending {date}. Source: U.S. Department of Labor via FRED.", dec=0, **{"from": "2023-01-01"}),
                      chart("Continued claims, weekly", "line", [{"file": CL, "id": "AKCCLAIMS", "label": "Alaska"}],
                            "People claiming benefits for a week of unemployment. Latest: week ending {date}.", dec=0, **{"from": "2023-01-01"}),
                      chart("Initial claims, change from a year earlier", "line", [{"file": CL, "id": "AKICLAIMS", "label": "Alaska", "transform": "yoy_pct"}, {"file": CL, "id": "ICNSA", "label": "U.S.", "transform": "yoy_pct"}],
                            "Percent change from the same week a year earlier. Single weeks are noisy; look for runs.", dec=0, suffix="%", zero=False, **{"from": "2024-01-01"})),
              section("Sector hiring and hours", "Jobs and average weekly hours in oil and gas, construction, health care, leisure and hospitality, and transportation, against the same month a year earlier.",
                      share, sector_tbl,
                      chart("Average weekly hours", "line",
                            [{"file": "hours", "id": "SMU02000000500000002", "label": "All private"}, {"file": "hours", "id": "SMU02000002000000002", "label": "Construction"},
                             {"file": "hours", "id": "SMU02000007000000002", "label": "Leisure"}, {"file": "hours", "id": "SMU02000004000000002", "label": "Trade and transport"}],
                            "Average weekly hours of all employees, not seasonally adjusted. Latest: {date}. Source: BLS via FRED.", dec=1, zero=False, **{"from": "2019-01-01"}))],
        notes=["Claims are counted where the claimant worked. Alaska's numbers are small, so a single plant closing or the end of a fishing season can move a week.",
               "Continued claims lag initial claims by a week and count people, not new claims.",
               "Sector job counts are not seasonally adjusted, so the comparison is with the same month a year earlier."],
        sources=[src("U.S. Department of Labor, Unemployment Insurance Weekly Claims", "https://oui.doleta.gov/unemploy/claims.asp"),
                 src("FRED, AKICLAIMS", "https://fred.stlouisfed.org/series/AKICLAIMS"),
                 src("FRED, AKCCLAIMS", "https://fred.stlouisfed.org/series/AKCCLAIMS"),
                 src("Alaska DOLWD, monthly employment by industry", "https://live.laborstats.alaska.gov/labforce/000000/01/ces.html"),
                 src("BLS, State and Metro Area Employment, Hours and Earnings", "https://www.bls.gov/sae/")],
        tile=tile({"file": CL, "series": "AKICLAIMS"}, {"file": CL, "series": "AKICLAIMS", "calc": "yoy_pct", "dec": 0, "suffix": "%", "sign": True, "after": " y/y"}, unit="initial claims",
                  period="Week ending {date}", cadence="Weekly", source="U.S. Dept. of Labor"))


RENT_CHART_AREAS =["anchorage", "fairbanks", "mat-su", "kenai-peninsula"]  # four lines max (chart palette)


def rent_page(G, m_hou, tile):
    """Median rent page. Uses data/rent.json (scripts/fetch_rent.py, the full DOLWD survey
    since 2010) when present; otherwise the hand-kept two-year table in manual/housing.json."""
    rd = load("rent")
    live = bool(rd.get("detail"))
    if live:
        yr = rd["latest_year"]
        py = yr - 1
        det = rd["detail"]
        cur, prev = det.get(str(yr), {}), det.get(str(py), {})

        def cell(d, area, unit, br):
            v = ((d.get(area) or {}).get(unit) or {}).get(br)
            return v or [None, None, None]
        rows = []
        for a in rd["areas"]:
            c2, p2 = cell(cur, a["name"], "Apartment", "2"), cell(prev, a["name"], "Apartment", "2")
            rows.append((a["short"], c2[0], p2[0], c2[1], p2[1], a["slug"]))
        source = rd.get("source", "Alaska Rental Market Survey")
    else:
        rents = m_hou.get("rents", {})
        yr, py = 2026, 2025
        short = {"Matanuska-Susitna": "Mat-Su", "Fairbanks North Star": "Fairbanks", "Ketchikan Gateway": "Ketchikan", "Kodiak Island": "Kodiak"}
        rows = [(short.get(r[0], r[0]), r[1], r[2], r[3] if len(r) > 3 else None, r[4] if len(r) > 4 else None, "") for r in rents.get("rows", [])]
        source = rents.get("source", "AK DOLWD rental market survey")
    rows.sort(key=lambda r: -(r[1] or 0))
    pct = lambda now, was: (now / was - 1) * 100 if now and was else None
    by = {r[0]: r for r in rows}
    anc, ms = by.get("Anchorage"), by.get("Mat-Su")
    ranked = sorted([r for r in rows if pct(r[1], r[2]) is not None], key=lambda r: -pct(r[1], r[2]))

    # ---- what changed: worked out from the numbers, so it rewrites itself each March
    callout = ""
    if ranked:
        chs = sorted(pct(r[1], r[2]) for r in ranked)
        med = chs[len(chs) // 2] if len(chs) % 2 else (chs[len(chs) // 2 - 1] + chs[len(chs) // 2]) / 2
        lead_rows = [r for r in ranked if pct(r[1], r[2]) >= max(5, 2 * med)][:3] or ranked[:1]
        names = [r[0] for r in lead_rows]
        andjoin = lambda xs: xs[0] if len(xs) == 1 else ", ".join(xs[:-1]) + " and " + xs[-1]
        joined = andjoin(names)
        paras = [f"Two-bedroom apartment rents rose fastest in "
                 + andjoin([f"{r[0]} ({fnum(pct(r[1], r[2]), 1, suffix='%', sign=True)}, to {fnum(r[1], prefix='$')})" for r in lead_rows])
                 + f". Across all {len(ranked)} survey areas the median change was {fnum(med, 1, suffix='%', sign=True)}"
                 + ((", the same as Anchorage." if round(pct(anc[1], anc[2]), 1) == round(med, 1) else f"; Anchorage's was {fnum(pct(anc[1], anc[2]), 1, suffix='%', sign=True)}.")
                    if anc and anc[0] not in names and pct(anc[1], anc[2]) is not None else ".")]
        vac = [(r[0], r[3], r[4]) for r in lead_rows if r[3] is not None and r[4] is not None]
        if vac:
            paras.append("Vacancy for two-bedroom apartments " + andjoin([
                (f"{'fell' if v < w else 'rose'} from {w:.1f}% to {v:.1f}% in {n}" if v != w else f"held at {v:.1f}% in {n}")
                for n, v, w in vac]) + f", March {py} to March {yr}.")
        if live and anc and lead_rows[0][0] != "Anchorage":
            s_l = rd["series"].get(f"apt2:{lead_rows[0][5]}", {})
            s_a = rd["series"].get("apt2:anchorage", {})
            both = sorted(set(s_l.get("dates", [])) & set(s_a.get("dates", [])))
            if len(both) >= 3:
                L = dict(zip(s_l["dates"], s_l["values"]))
                A = dict(zip(s_a["dates"], s_a["values"]))
                d0 = both[0]
                gap = {d: A[d] - L[d] for d in both}
                line = (f"Since {d0[:4]}, {lead_rows[0][0]}'s two-bedroom rent is up {fnum(pct(L[both[-1]], L[d0]), 0, suffix='%')}, "
                        f"against {fnum(pct(A[both[-1]], A[d0]), 0, suffix='%')} in Anchorage.")
                g_now = gap[both[-1]]
                if g_now > 0 and g_now == min(gap.values()):
                    line += f" It now rents for {fnum(g_now, prefix='$')} a month less than Anchorage, the smallest gap in the survey since {d0[:4]}."
                elif g_now <= 0:
                    line += f" It now rents for {fnum(-g_now, prefix='$')} a month more than Anchorage."
                paras.append(line)
        callout = section(f"What changed in the {yr} survey", "", text(f"{joined} lead{'s' if len(names) == 1 else ''} the increases", paras))

    # ---- tables
    t_area = table("Two-bedroom apartments by area", ["Area", f"Rent, {yr}", f"Rent, {py}", "Change", f"Vacancy, {yr}", f"Vacancy, {py}"],
                   [(r[0], fnum(r[1], prefix="$"), fnum(r[2], prefix="$"), fnum(pct(r[1], r[2]), 1, suffix="%", sign=True),
                     fnum(r[3], 1, suffix="%"), fnum(r[4], 1, suffix="%")) for r in rows],
                   f"Median adjusted rent and March vacancy rate. Source: {source}. Next survey: March {yr + 1}.", right=(1, 2, 3, 4, 5))
    size_blocks, small = [], False
    if live:
        def sized(unit, brs, lab):
            nonlocal small
            out = []
            for a in rd["areas"]:
                cells = []
                for b in brs:
                    v = cell(cur, a["name"], unit, b)
                    if v[0] is None:
                        cells.append("—")
                    else:
                        thin = v[2] is not None and v[2] < 10
                        small = small or thin
                        cells.append(fnum(v[0], prefix="$") + ("*" if thin else ""))
                if any(c != "—" for c in cells):
                    out.append((a["short"], *cells))
            return table(lab, ["Area"] + [("Studio" if b == "0" else f"{b} BR") for b in brs], out,
                         f"Median adjusted rent, March {yr}." + (" * Fewer than 10 units surveyed." if small else ""), right=tuple(range(1, len(brs) + 1)))
        size_blocks = [sized("Apartment", ["0", "1", "2", "3", "4"], "Apartments"),
                       sized("Single-Family", ["1", "2", "3", "4"], "Single-family homes")]

    hist = []
    if live:
        have = [a for a in rd["areas"] if a["slug"] in RENT_CHART_AREAS and f"apt2:{a['slug']}" in rd["series"]]
        have.sort(key=lambda a: RENT_CHART_AREAS.index(a["slug"]))
        if have:
            hist = [chart("Two-bedroom apartment rent", "line",
                          [{"file": "rent", "id": f"apt2:{a['slug']}", "label": a["short"]} for a in have],
                          f"Median adjusted rent, March of each year. Every area is in the table below. Source: {source}.", prefix="$", zero=False),
                    chart("Two-bedroom apartment vacancy", "line",
                          [{"file": "rent", "id": f"vac2:{a['slug']}", "label": a["short"]} for a in have],
                          "Share of surveyed two-bedroom apartments empty in March.", dec=1, suffix="%")]

    first = rd.get("first_year", 2010)
    oth = [r for r in ranked if r[0] not in ("Anchorage", "Mat-Su")]
    return dict(slug="rent", group=G, title="Median rent", row="Local cost of living", status="live" if live else "partial",
        lead="What apartments and houses rent for across Alaska, with utilities included, from the state's rental market survey taken every March, plus the monthly rent index for urban Alaska.",
        stats=[stat("Anchorage 2-bedroom", f"Median adjusted rent · Mar {yr}", value=fnum(anc[1] if anc else None, prefix="$")),
               stat("Mat-Su 2-bedroom", f"Change from a year earlier: {fnum(pct(ms[1], ms[2]) if ms else None, 1, suffix='%', sign=True)}", value=fnum(ms[1] if ms else None, prefix="$")),
               *([stat(f"{oth[0][0]} 2-bedroom", f"Largest rise among the other areas: {fnum(pct(oth[0][1], oth[0][2]), 1, suffix='%', sign=True)}", value=fnum(oth[0][1], prefix="$"))] if oth else []),
               stat("Rent index, 12-month change", "Urban Alaska CPI, rent of primary residence · {date}", {"file": "cost-of-living", "series": "CUURS49GSEHA", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True})],
        body=[callout,
              section("Rent by area", f"Two-bedroom apartments, March {yr}, highest rent first.", t_area),
              section(f"Rent over time", f"Two-bedroom apartments in four areas since {first}.", *hist) if hist else "",
              section("Rent by size", f"Median adjusted rent by number of bedrooms, March {yr}.", *size_blocks) if size_blocks else "",
              section("Rent inflation", "Urban Alaska rent index, change from a year earlier.",
                      chart("Rent of primary residence, change from a year earlier", "line", [{"file": "cost-of-living", "id": "CUURS49GSEHA", "label": "Urban Alaska", "transform": "yoy_pct"}],
                            "Latest: {date}. Source: BLS CPI.", dec=1, suffix="%", zero=False, **{"from": "2018-01-01"}))],
        notes=["Adjusted rent adds the cost of any utilities not included in the lease, so units that include them and units that don't can be compared.",
               "Vacancy is the share of surveyed units of that type that were empty at the time of the March survey.",
               "The survey covers selected areas only. Medians for small areas and less common unit sizes rest on few units and can jump from year to year.",
               "October 2025 rent index prices were not collected during the federal shutdown, so the 12-month change falls back to the latest month with a comparison."],
        sources=[src("Alaska DOLWD, Alaska Rental Market Survey results, 2010 on", "https://live.laborstats.alaska.gov/housing/rentnumbedrms.html"),
                 src("Alaska DOLWD, survey results as CSV", "https://live.laborstats.alaska.gov/housing/csv/1/rentnumbedrms.csv"),
                 src("BLS, CPI rent of primary residence, Urban Alaska", "https://data.bls.gov/timeseries/CUURS49GSEHA")],
        tile=tile(value=fnum(anc[1] if anc else None, prefix="$"),
                  change=f"{fnum(pct(anc[1], anc[2]), 1, suffix='%', sign=True)} y/y" if anc and pct(anc[1], anc[2]) is not None else "",
                  unit="Anchorage 2BR",
                  period=f"Mar {yr} survey", cadence="Yearly", source="DOLWD/AHFC survey"))


MIX_COLORS = {"Gravel": "#14213D", "Interline & other": "#1F5FA8", "Coal": "#5A6580", "Petroleum": "#C2610C"}


def fday(d):
    return f"{MON[int(d[5:7]) - 1]} {int(d[8:10])}, {d[:4]}" if d else "—"


def mixbar(parts):
    """Stacked horizontal bar of shares: parts = [(label, share_pct, color)]."""
    bar = "".join(f'<span style="width:{v:.2f}%;background:{c}" title="{E(l)} {v:.0f}%">{v:.0f}%</span>' for l, v, c in parts)
    key = "".join(f'<li><i style="background:{c}"></i>{E(l)} · {v:.0f}%</li>' for l, v, c in parts)
    label = ", ".join(f"{l} {v:.0f}%" for l, v, _ in parts)
    return f'<div class="mix" role="img" aria-label="{E(label)}">{bar}</div><ul class="mixkey">{key}</ul>'


def railroad_page(G, tile):
    m = manual("railroad")
    live = load("railroad")
    yrs, tons, cars, rev = m["years"], m["tons"], m["bulk_railcars"], m["freight_revenue"]
    bt = m["by_type"]
    pct = lambda a, b: (a / b - 1) * 100 if a and b else None
    y, t, t0 = yrs[-1], tons[-1], tons[-2]
    chg = pct(t, t0)
    k = bt["years"].index(y)
    part = {name: bt[name][k] for name in ("Gravel", "Coal", "Petroleum", "Interline", "Other")}
    tot = sum(part.values())
    shares = [("Gravel", part["Gravel"] / tot * 100), ("Interline & other", (part["Interline"] + part["Other"]) / tot * 100),
              ("Coal", part["Coal"] / tot * 100), ("Petroleum", part["Petroleum"] / tot * 100)]
    gravel_chg = part["Gravel"] - bt["Gravel"][k - 1]
    non_g = tot - part["Gravel"]
    non_g0 = sum(bt[n][k - 1] for n in ("Coal", "Petroleum", "Interline", "Other"))

    hero = (f'<section class="hero" aria-label="Freight moved, {y}"><div class="hn"><b>{t / 1000:.1f}M</b><span class="u">tons of freight, {y}</span>'
            f'<span class="chg">{fnum(chg, 0, suffix="%", sign=True)} vs {yrs[-2]}</span></div>'
            + mixbar([(l, v, MIX_COLORS[l]) for l, v in shares])
            + f'<p class="hs">Share of {y} tonnage. Gravel alone was {shares[0][1]:.0f}%: rock from Mat-Su pits hauled to Anchorage job sites. '
              f'Gravel added {gravel_chg:,} thousand tons from {yrs[-2]}; everything else together moved {fnum(pct(non_g, non_g0), 0, suffix="%", sign=True)}.</p></section>')

    # Track 1: annual structural series
    bulk = lambda i: (sum(bt[n][bt["years"].index(yrs[i])] for n in ("Gravel", "Coal", "Petroleum")) if yrs[i] in bt["years"] else None)
    rows = []
    for i, yr in enumerate(yrs):
        tpc = bulk(i) * 1000 / cars[i] if cars[i] and bulk(i) else None
        rows.append([yr, fnum(tons[i]), fnum(pct(tons[i], tons[i - 1]) if i else None, 0, suffix="%", sign=True),
                     fnum(cars[i]), fnum(tpc, 1), fnum(rev[i], 1, prefix="$")])
    track1 = ('<span class="track">Track 1 · Annual structural series</span>'
              + table("Tonnage, railcars and freight revenue, 2019–" + y,
                      ["Year", "Tons (thousands)", "Tons y/y", "Bulk railcars", "Tons per bulk car", "Freight revenue ($M)"], rows[::-1],
                      "Bulk railcars are the hopper and tank cars of gravel, coal and petroleum that ARRC counts each year; tons per car uses those three commodities only. "
                      + m["notes"]["2020"] + " " + m["notes"]["2024"] + " Freight revenue is the railroad's freight line as reported in each annual report.",
                      right=(1, 2, 3, 4, 5)))

    # Track 2: high-frequency proxies
    sail = live.get("sailings") or {}
    vo = sorted((dict(voyage=kk, **v) for kk, v in (sail.get("voyages") or {}).items() if v.get("dir") == "North"), key=lambda v: v["etd"])
    today = sail.get("checked", "")
    past = [v for v in vo if v["etd"] <= today][-8:]
    wk = sail.get("weekly") or {}
    last4 = sum((wk.get("values") or [])[-4:])
    srows = [[v["voyage"], v["etd"], v["eta_whittier"], (f'{v["slip_days"]:+d} days' if v.get("slip_days") else "As posted")] for v in past[::-1]]
    nxt = [v for v in vo if v["etd"] > today][:3]
    srows_next = [[v["voyage"] + " (next)", v["etd"], v["eta_whittier"], "Scheduled"] for v in nxt[::-1]]
    sail_block = table("Rail-barge sailings, Seattle to Whittier",
                       ["Voyage", "Leaves Seattle", "Due Whittier", "Vs. first posted"], srows_next + srows,
                       f"Northbound voyages on the Alaska Railroad's posted marine schedule, checked every Monday (log began {fday(min((v['first_seen'] for v in vo), default=''))}). "
                       f"{last4} sailings in the last four weeks (a full schedule is one a week). A voyage that leaves later than first posted shows as days late. "
                       "These are scheduled departures as posted, not confirmed sailings.",
                       ) if vo else '<p class="note">Rail-barge sailings load with the next weekly refresh.</p>'

    rc = live.get("receipts") or {}
    def rec_table(key, title, unit):
        s_ = rc.get(key) or {}
        d_, v_ = s_.get("dates") or [], s_.get("values") or []
        if not d_:
            return f'<p class="note">{E(title)} load with the next weekly refresh (EIA API).</p>'
        idx = {dd: vv for dd, vv in zip(d_, v_)}
        rr = []
        for dd, vv in list(zip(d_, v_))[-12:][::-1]:
            ya = idx.get(year_ago(dd))
            rr.append([month(dd), fnum(vv, 1), fnum(pct(vv, ya), 0, suffix="%", sign=True)])
        return table(title, ["Month", unit, "vs. year earlier"], rr, "", right=(1, 2))
    coal_block = rec_table("coal", "Interior coal receipts at power plants", "Thousand tons")
    fuel_block = rec_table("petroleum", "Fuel-oil receipts at power plants", "Thousand barrels")
    track2 = ('<span class="track">Track 2 · High-frequency leading proxies</span>'
              f'<div class="two">{sail_block}<div class="sec" style="gap:18px">{coal_block}{fuel_block}</div></div>'
              '<p class="note">Receipts are EIA-923 monthly fuel deliveries to Alaska power plants, all sectors. Every coal plant in Alaska is in the Interior, '
              'and coal for the Fairbanks-area plants comes from Usibelli at Healy by rail (Healy\'s own plant sits at the mine). EIA collects receipts only from '
              'larger plants, so small rural diesel plants are not counted and fuel oil here is mostly Interior backup and peaking units. EIA posts each month '
              'about two to three months late and withholds some Alaska months.</p>')

    howto = ('<div class="howto"><h3>How to read this</h3>'
             '<p>The railroad\'s numbers are driven by weather and by a few big projects. A single gravel contract or a North Slope pipe '
             'sealift can swing annual tonnage by 10–15% without saying anything about consumer spending or small-business health.</p><ul>'
             f'<li>Gravel jumped from {bt["Gravel"][0]:,} to {bt["Gravel"][1]:,} thousand tons in {bt["years"][1]}, supplying more than half of that year\'s '
             f'{fnum(pct(tons[yrs.index(bt["years"][1])], tons[yrs.index(bt["years"][0])]), 0, suffix="%", sign=True)} rise in total tonnage.</li>'
             f'<li>In {bt["years"][2]}, gravel fell by {bt["Gravel"][1] - bt["Gravel"][2]:,} thousand tons, more than the drop in the total.</li>'
             f'<li>In {y}, ARRC credits an unusually early start to the gravel season; non-gravel freight changed {fnum(pct(non_g, non_g0), 0, suffix="%", sign=True)}.</li>'
             '<li>For a read on the consumer economy, interline freight (goods arriving from the Lower 48 by rail barge) and the weekly sailing count are better signals than total tons.</li>'
             '</ul></div>')

    return dict(slug="railroad-freight", group=G, title="Alaska Railroad freight", row="Physical volumes", status="partial",
        lead="The state-owned Alaska Railroad runs from Seward and Whittier to Fairbanks. Its freight volume reflects construction (gravel), power generation (coal), fuel distribution and goods arriving from the Lower 48 by rail barge.",
        body=[hero,
              section("Two tracks", "Annual figures show the railroad's structure; weekly and monthly proxies show what is moving now.", track1, track2),
              howto],
        notes=["Gravel moves mostly in summer from Palmer-area pits to Anchorage, so tonnage swings with the construction season.",
               m["notes"]["railcars"],
               "Annual figures update automatically when ARRC posts its annual report (about April) and freight fact sheet (spring); the site checks weekly from March to June and monthly otherwise. Sailings and receipts refresh every Monday."],
        sources=[src(n, u) for n, u in m["sources"]]
                + [src("Alaska Railroad, marine shipping schedule (Seattle–Whittier)", "https://alaskarailroad.com/freight/shipping-schedule"),
                   src("EIA API, electric power operational data: fuel receipts, Alaska (EIA-923)", "https://www.eia.gov/opendata/browser/electricity/electric-power-operational-data")],
        tile=tile(value=f"{t / 1000:.1f}M", change=f"{fnum(chg, 0, suffix='%', sign=True)} vs {yrs[-2]}", unit="tons hauled",
                  period=f"Jan–Dec {y}", cadence="Yearly", source="Alaska Railroad"))


# ---------------------------------------------------------------- Dec 2026 tiles: airfare, nonresident workers,
# new housing supply, young-worker cost of living

def receipt_html(kick, lines_, total, note):
    rows = "".join(f'<div class="rl"><span>{E(a)}</span><span>{E(b)}</span></div>' for a, b in lines_)
    return (f'<div class="receipt"><span class="kick">{E(kick)}</span>{rows}'
            f'<div class="rt"><span>Total</span><span>{E(total)}</span></div><p>{E(note)}</p></div>')


def airfare_page(G, tile):
    """Average domestic itinerary fare from Anchorage (BTS), with Fairbanks, Juneau, Seattle and
    the U.S. average, plus the site's monthly figures from BTS ticket data (Anchorage, Seattle,
    U.S., and nonstop Anchorage–Seattle). data/airfare.json, kept by scripts/fetch_airfare.py."""
    m = load("airfare")
    a, q = m.get("annual") or {}, m.get("latest_quarter") or {}
    yrs, nom, real = a.get("years") or [], a.get("nominal") or {}, a.get("real") or {}
    f, per = q.get("fares") or {}, q.get("period", "")
    anc, us, sea = f.get("ANC"), f.get("US"), f.get("SEA")
    prem = (anc / us - 1) * 100 if anc and us else None
    ly = yrs[-1] if yrs else None
    ya, yu = (nom["ANC"][-1], nom["US"][-1]) if yrs else (None, None)
    yprem = (ya / yu - 1) * 100 if ya and yu else None
    base = a.get("real_base", "")
    r0, r1 = (real["ANC"][0], real["ANC"][-1]) if yrs and real.get("ANC") else (None, None)
    rchg = (r1 / r0 - 1) * 100 if r0 and r1 else None
    prem_s = [(x / u - 1) * 100 for x, u in zip(nom.get("ANC", []), nom.get("US", []))]
    labs = [str(y) for y in yrs]
    rec_p = [x for y, x in zip(yrs, prem_s) if y >= 2015]
    prem_intro = ("Anchorage's average fare compared with the U.S. average each year."
                  + (f" In {yrs[0]}–{yrs[2]} Anchorage fares ran {min(prem_s[:3]):.0f}% to {max(prem_s[:3]):.0f}% above the U.S. average; since 2015 the gap has ranged from {min(rec_p):.0f}% to {max(rec_p):.0f}%." if len(prem_s) > 3 and rec_p else ""))
    trows = ([[per] + [fnum(f.get(k), 0, "$") for k in ("ANC", "FAI", "JNU", "SEA", "US")]] if f else []) + \
            [[str(y)] + [fnum(nom[k][i], 0, "$") for k in ("ANC", "FAI", "JNU", "SEA", "US")] for i, y in reversed(list(enumerate(yrs)))]
    # Monthly figures from the DB1C ticket files: [fare total, passengers] per month.
    mo = m.get("monthly") or {}
    mks = sorted(mo)
    avg = lambda pair: pair[0] / pair[1] if pair and pair[1] >= 30 else None
    m_or = lambda code: [avg((mo[k].get("origins") or {}).get(code)) for k in mks]
    m_rt = [avg((mo[k].get("anc_sea") or {}).get("rt")) for k in mks]
    m_ow = [avg((mo[k].get("anc_sea") or {}).get("ow")) for k in mks]
    mlabs = [datetime.strptime(k, "%Y%m").strftime("%b %y") for k in mks]
    mlast = datetime.strptime(mks[-1], "%Y%m").strftime("%B %Y") if mks else ""
    m_anc, m_us = (m_or("ANC")[-1], m_or("US")[-1]) if mks else (None, None)
    m_rt_last = m_rt[-1] if mks else None
    # The site's monthly figures rolled up to quarters, beside BTS's official number.
    qcmp = []
    for qk, qf in sorted((m.get("quarters") or {}).items()):
        y, qn = qk[:4], int(qk[-1])
        ms_ = [f"{y}{3 * (qn - 1) + i:02d}" for i in (1, 2, 3)]
        if all(x in mo for x in ms_):
            tot = [sum((mo[x]["origins"].get(c) or [0, 0])[j] for x in ms_) for c in ("ANC", "US") for j in (0, 1)]
            qcmp.append([f"Q{qn} {y}", fnum(qf.get("ANC"), 0, "$"), fnum(tot[0] / tot[1] if tot[1] else None, 0, "$"),
                         fnum(qf.get("US"), 0, "$"), fnum(tot[2] / tot[3] if tot[3] else None, 0, "$")])
    monthly_sec = section("Month by month, including Anchorage to Seattle",
                          "BTS's ticket data now comes monthly, about two and a half months after each month ends. From it this site works out its own monthly averages, including the fare for nonstop trips between Anchorage and Seattle, which the government doesn't publish.",
                          lines("Average fare by month", mlabs,
                                [x for x in [("From Anchorage", m_or("ANC"), ACC), ("From Seattle", m_or("SEA"), BLUE), ("U.S. average", m_or("US"), ORANGE)] if any(v is not None for v in x[1])],
                                "Average domestic itinerary fare, current dollars. Computed by this site from BTS's 40% ticket sample (DB1C). Source: BTS.", step=100) if mks else "",
                          lines("Nonstop Anchorage–Seattle fare by month", mlabs,
                                [x for x in [("Round trip", m_rt, ACC), ("One way", m_ow, BLUE)] if any(v is not None for v in x[1])],
                                "Average fare paid for nonstop trips from Anchorage to Seattle, round trip (back to Anchorage) or one way, current dollars. Computed by this site from BTS's 40% ticket sample. Source: BTS.", step=100) if mks else "",
                          table("Checking the site's figures against BTS", ["Quarter", "Anchorage, BTS", "Anchorage, this site", "U.S., BTS", "U.S., this site"], qcmp,
                                "The site's monthly averages combined into quarters, beside BTS's published averages for the same quarter.", right=(1, 2, 3, 4)) if qcmp else "") if mks else ""
    return dict(slug="airfare", group=G, title="Anchorage airfare", row="Input costs", status="live",
        lead="What it costs to fly out of Anchorage. For Alaskans, a plane ticket is a basic cost of doing business and of keeping family ties: many trips Outside start with a flight to Seattle. This page tracks the average fare paid for domestic trips starting in Anchorage, against Seattle and the U.S. average.",
        stats=[stat(f"Average fare from Anchorage, {per}", "Domestic trips, mostly round trips", value=fnum(anc, 0, "$")),
               stat("Above the U.S. average", f"{per} · U.S. average {fnum(us, 0, '$')}", value=fnum(prem, 0, suffix="%", sign=True)),
               stat(f"Seattle, {per}", "Same measure", value=fnum(sea, 0, "$")),
               stat(f"Anchorage, {ly} average", f"{fnum(yprem, 0, suffix='%', sign=True)} vs. the U.S." if yprem is not None else "", value=fnum(ya, 0, "$")),
               stat(f"Change since {yrs[0] if yrs else ''}, after inflation", f"Anchorage, in {base} dollars", value=fnum(rchg, 0, suffix="%", sign=True))]
              + ([stat(f"Nonstop Anchorage–Seattle round trip, {mlast}", "This site's estimate from BTS ticket data", value=fnum(m_rt_last, 0, "$")),
                  stat(f"Average fare from Anchorage, {mlast}", f"This site's estimate · U.S. {fnum(m_us, 0, '$')}", value=fnum(m_anc, 0, "$"))] if mks else []),
        body=[section("Fares since 2010, after inflation", f"Average domestic itinerary fare by origin airport, in {base} dollars.",
                      lines("Average fare, inflation-adjusted", labs,
                            [("Anchorage", real.get("ANC", []), ACC), ("Seattle", real.get("SEA", []), BLUE), ("U.S. average", real.get("US", []), ORANGE)],
                            f"Dollars per itinerary, adjusted by BTS to {base} dollars. Source: BTS.", step=100) if yrs else ""),
              section("How much more Anchorage pays", prem_intro,
                      vbars("Anchorage fare premium over the U.S. average", labs, prem_s,
                            "Percent above the U.S. average fare, calendar years. Source: BTS.", dec=0, suffix="%",
                            bar_colors=[ACC if i == len(prem_s) - 1 else BLUE for i in range(len(prem_s))]) if prem_s else ""),
              section("Alaska's three biggest airports", "Fairbanks and Juneau fares run close to Anchorage's.",
                      table("Average domestic fare by origin airport", ["Period", "Anchorage", "Fairbanks", "Juneau", "Seattle", "U.S."], trows,
                            "Current dollars, not adjusted for inflation. Years are calendar years. Source: BTS.", right=(1, 2, 3, 4, 5)) if trows else ""),
              monthly_sec,
              text("What this measures", [
                  "BTS averages the fare paid for every domestic itinerary that starts at an airport, using a sample of tickets. An itinerary counts as a round trip unless the traveler bought only a one-way ticket. The averages leave out bag fees and other extras, and free frequent-flyer tickets.",
                  "Most trips out of Anchorage connect through or end in Seattle, but the government doesn't publish a fare for the Anchorage–Seattle route by itself. Its city-pair fare report covers only the 48 contiguous states. So this page compares Anchorage's average fare with Seattle's and the nation's, and works out the Anchorage–Seattle fare itself from BTS's ticket data.",
                  "The monthly figures are this site's own. Since July 2025 airlines report a 40% sample of tickets to BTS every month. The site averages the fares in each month's file using the screens BTS lists for its published averages: fares under $50 and fares over $3 a mile are left out. BTS also drops bulk fares, which the public file doesn't flag, so the site's numbers come close to BTS's but won't match exactly. Monthly figures start in July 2025, when the new sample began."])],
        notes=[m.get("sample_change", ""),
               "Inflation-adjusted fares are BTS's own, in the base year BTS uses for its current release.",
               f"Next BTS quarter: {m.get('next_update', '')}. A new month of ticket data usually arrives mid-month. The site checks both every Monday."],
        sources=[src("BTS TransStats, Average Domestic Airline Itinerary Fares by origin airport", "https://transtats.bts.gov/AverageFare/"),
                 src("BTS, Air fares", "https://www.bts.gov/airfares"),
                 src("BTS, Origin and Destination Survey, DB1C ticket files (monthly 40% sample)", "https://www.bts.gov/topics/airlines-and-airports/origin-and-destination-survey-data-ticket"),
                 src("U.S. DOT, Domestic Airline Consumer Airfare Report (48 contiguous states only)", "https://www.transportation.gov/policy/aviation-policy/domestic-airline-consumer-airfare-report")],
        tile=tile(value=fnum(anc, 0, "$") if anc else None, change=f"{fnum(prem, 0, suffix='%', sign=True)} vs U.S." if prem is not None else "",
                  unit="avg fare from ANC", date=per,
                  period=quarter_span(per) or "No data yet", cadence="Quarterly", source="BTS"))


def nonresident_page(G, tile):
    """Where the paychecks go: wages paid to nonresident workers, from DOLWD's annual report, set
    against BEA's residence adjustment. data/nonresident-workers.json: history (shares and wage
    dollars), totals and industry groups refreshed weekly by scripts/fetch_nonresident.py; the
    detailed industry and area tables are hand-kept from the PDF report. data/bea-residence-flows.json:
    BEA's gross inflows and outflows of earnings (SAINC91), refreshed by scripts/fetch_bea_flows.py.
    data/personal-income.json: BEA's quarterly residence adjustment (FRED AKEADJ) and personal income.
    The comparison text is written to the numbers, so it moves with the data."""
    m = load("nonresident-workers") or manual("nonresident-workers")
    fl, pi = load("bea-residence-flows") or {}, load("personal-income") or {}
    h = m.get("history") or {}
    ys, pw = h.get("years") or [], h.get("pct_workers") or []
    ly = str(ys[-1]) if ys else ""
    t, tp = (m.get("totals") or {}).get(ly) or {}, (m.get("totals") or {}).get(str(int(ly) - 1) if ly else "") or {}
    v, p = (pw[-1], pw[-2]) if len(pw) >= 2 else (None, None)
    ind, ars, hv, wa, rec = m.get("industries") or {}, m.get("areas") or {}, m.get("harvesting") or {}, m.get("working_age") or {}, m.get("record") or {}
    grp = m.get("industry_groups") or {}
    stale = bool(m.get("pdf_tables_stale")) and bool(grp.get("rows"))
    sea = next((r for r in (grp if stale else ind).get("rows", []) if r[0].startswith("Seafood")), None)
    top = sorted(ind.get("rows", []), key=lambda r: -r[2])[:10]
    wages_bn = t.get("nonres_wages", 0) / 1e9 if t.get("nonres_wages") else None

    # BEA's two sides for the same year as DOLWD's latest, in billions.
    fy = fl.get("years") or []
    fi = lambda k, y: (fl[k][fy.index(int(y))] / 1e6 if y and int(y) in fy and fl[k][fy.index(int(y))] is not None else None)
    b_out, b_in, b_adj = fi("outflows", ly), fi("inflows", ly), fi("adjustment", ly)
    gap = wages_bn - b_out if wages_bn and b_out is not None else None
    # Personal income and people for the same year: annual average of BEA's quarterly figures.
    S = pi.get("series") or {}
    def yavg(sid, y):
        s = S.get(sid) or {}
        vals = [x for d, x in zip(s.get("dates", []), s.get("values", [])) if d.startswith(str(y)) and x is not None]
        return sum(vals) / len(vals) if len(vals) == 4 else None
    pi_bn = (yavg("AKOTOT", ly) or 0) / 1000 or None   # millions -> billions
    pc_s = S.get("AKPCPI") or {}   # annual, dollars per person
    pcpi = next((x for d, x in zip(pc_s.get("dates", []), pc_s.get("values", [])) if d.startswith(ly)), None) if ly else None
    people = pi_bn * 1e9 / pcpi if pi_bn and pcpi else None
    gap_pct = gap / pi_bn * 100 if gap and pi_bn else None
    adj_d, adj_v = last(pi, "AKEADJ") if S.get("AKEADJ") else (None, None)
    adj_q = f"Q{(int(adj_d[5:7]) - 1) // 3 + 1} {adj_d[:4]}" if adj_d else ""
    adj_m = adj_v / 1000 if adj_v is not None else None   # thousands -> millions

    # The two series over time, in billions: DOLWD from 2006, BEA's gross outflow from 2001.
    y0 = 2001
    yrs = list(range(y0, max([int(ly) if ly else 0] + fy) + 1))
    nw = dict(zip(ys, h.get("nonres_wages") or []))
    s_dol = [nw[y] / 1e9 if y in nw else None for y in yrs]
    s_bea = [fl["outflows"][fy.index(y)] / 1e6 if y in fy and fl["outflows"][fy.index(y)] is not None else None for y in yrs]
    b01, b08 = (fi("outflows", 2001), fi("outflows", 2008)) if fy else (None, None)
    b15, b16 = (fi("outflows", 2015), fi("outflows", 2016)) if fy else (None, None)
    d06, d08 = nw.get(2006), nw.get(2008)
    B = lambda x, dec=2, sign=False: bn(x, sign=sign, dec=dec) if x is not None else "—"

    cmp_rows = [(f"Wages paid to nonresidents (DOLWD)", wages_bn),
                ("Earnings of people living elsewhere (BEA outflow)", b_out),
                ("Alaskans' earnings in other states (BEA inflow)", b_in),
                ("Net residence adjustment (BEA)", b_adj)]
    ch_cmp = hbar(f"Two counts of pay leaving Alaska, {ly}", cmp_rows,
                  "Billions of dollars. DOLWD: gross wages paid to workers who applied for no Permanent Fund dividend in "
                  f"{ly} or {int(ly) + 1 if ly else ''}; excludes federal workers, the military and the self-employed. BEA: earnings by place of work, "
                  "net of social insurance contributions; the residence adjustment equals the inflow minus the outflow. Sources: Alaska DOLWD; BEA table SAINC91.",
                  dec=2, prefix="$", suffix="B", highlight="DOLWD", lw=330) if wages_bn and b_out is not None else ""
    ch_time = lines("Pay leaving Alaska, two measures", [str(y) if y % 3 == 1 else "" for y in yrs],
                    [("DOLWD: wages paid to nonresidents", s_dol, ACC), ("BEA: earnings of people living elsewhere", s_bea, BLUE)],
                    "Billions of current dollars per year. DOLWD's series on its data page begins in 2006. Sources: Alaska DOLWD, worker residency data; BEA table SAINC91 (gross flow of earnings).",
                    dec=2, step=1) if fy and nw else ""
    ch_q = chart("BEA residence adjustment, quarterly", "line", [{"file": "personal-income", "id": "AKEADJ", "label": "Adjustment", "scale": 0.001}],
                 "Millions of dollars, seasonally adjusted annual rate. Negative means more earnings leave Alaska than come in. Latest: {date}. Source: BEA via FRED (AKEADJ).",
                 dec=0, prefix="$", suffix="M", zero=False, **{"from": f"{y0}-01-01"}) if S.get("AKEADJ") else ""

    lead = ("How much of the pay earned in Alaska goes to people who don't live here, and why the federal income statistics barely register it. "
            "Alaska's labor department checks every worker against Permanent Fund dividend applications, which makes its count of nonresident wages unusually direct. "
            "The federal Bureau of Economic Analysis (BEA) estimates the same flow from commuting surveys and arrives at a far smaller number.")

    diverge = textlinks("Three reasons", [
        para("1. Different tests of who lives here. DOLWD counts a worker as a resident only if they applied for a dividend in either of the two most recent years "
             f"({ly} or {int(ly) + 1 if ly else ''} for {ly} wages). Seasonal processing crews, tourism staff and rotational North Slope workers who live elsewhere fail that test. "
             "BEA counts people where they live, but measures that mainly from the Census Bureau's American Community Survey, which records anyone staying at an address for more than two months as living there. "
             "A worker surveyed at a summer bunkhouse or a work camp can therefore show up as an Alaskan working in Alaska, and their pay never enters BEA's outflow."),
        para(f"2. Gross versus net explains little of the gap. BEA's adjustment is net: it subtracts what Alaskans earn in other states. But that inflow is small, {B(b_in)} in {ly}, "
             f"so BEA's gross outflow ({B(b_out)}) is close to its net adjustment ({B(b_adj, sign=True)}). Nearly all of the {B(gap, 1)} difference comes from the first reason, not from netting.") if b_in is not None and gap else "",
        para(f"3. BEA's series moves with its methods. BEA's estimate of earnings leaving Alaska fell from {B(b01)} in 2001 to {B(b08)} in 2008, "
             + (f"while DOLWD's count of nonresident wages rose from {B(d06 / 1e9)} in 2006 to {B(d08 / 1e9)} in 2008. " if d06 and d08 else "")
             + "That points to changes in BEA's source data and estimating methods rather than fewer nonresident workers; BEA's documentation for its 2001 estimates describes a judgmental increase to Alaska's outflows to account for seasonal workers. "
             + (f"A smaller step came in 2016, from {B(b15)} to {B(b16)}. " if b15 and b16 else "")
             + "In the quarterly series, changes show up as steps at the start of each year.") if b01 and b08 else "",
        para("Each count has its own blind spots. DOLWD's includes newcomers in their first year in Alaska, who aren't yet eligible for a dividend, and residents who simply didn't apply, so it runs somewhat high. "
             "BEA's misses most workers who stay for a season. Neither covers federal workers, the military or the self-employed, including most commercial fishermen."),
    ])
    means = textlinks("What it means for income statistics", [
        para(f"BEA's estimate of earnings by place of work starts from the same unemployment insurance payroll records that DOLWD uses, so it includes the {B(wages_bn, 1)} paid to nonresidents. "
             f"Its residence adjustment then takes out only {B(b_out)}. The difference, about {B(gap, 1)} in {ly}, is counted in BEA's personal income of Alaska residents"
             + (f", about {gap_pct:.0f}% of the {B(pi_bn, 0)} total" if gap_pct else "") + ". "
             + (f"Spread over Alaska's {fnum(round(people, -3))} residents, that is about {fnum(round(gap * 1e9 / people, -2), 0, '$')} a person, while most of the workers who earned it aren't counted in Alaska's population. " if people else "")
             + "Not all of it belongs to people who live elsewhere, since DOLWD's count includes newcomers, so this is an upper bound on how far BEA's figures overstate the income of people who live here."),
        para("For Alaska's personal income figures and how they're built, see ", ("Personal income", "/personal-income/"),
             ". For the summer hiring surge that draws many of these workers, see ", ("Summer payroll surge", "/seasonal-jobs/"),
             ", and for the wider balance of money flowing in and out of the state, ", ("Current account", "/current-account/"), "."),
    ]) if gap else ""
    reading = textlinks("Reading the leakage", [
        para(f"Nonresidents earned {fnum(t.get('pct_wages'), 1, suffix='%')} of wages while making up {fnum(v, 1, suffix='%')} of workers, because many of their jobs last only part of the year. "
             + (f"The jobs they fill are concentrated where demand peaks are sharp or work sites are remote: in {ind.get('year', '')}, {fnum(sea[3], 1, suffix='%')} of seafood processing workers were nonresidents. " if sea else "")
             + "High nonresident hiring shows where Alaska's own labor supply runs short at the margin: in season, in remote places and in specialized trades."),
        para("The paychecks that leave are a cost to local spending, but the work still gets done in Alaska. The output, the taxes on it and the business income stay. "
             "What leaves is the part of each paycheck that would otherwise be spent on Alaska housing, stores and services."),
    ]) if t else ""

    return dict(slug="nonresident-workers", group=G, title="Where the paychecks go", kick="Nonresident wages", row="Labor market",
        status="live" if grp.get("rows") else "static",
        lead=lead,
        stats=[stat(f"Wages paid to nonresidents, {ly}", f"{fnum(t.get('pct_wages'), 1, suffix='%')} of all non-federal wages · {fnum(v, 1, suffix='%')} of workers", value=f"${wages_bn:.1f}B" if wages_bn else "—"),
               stat(f"BEA's net residence adjustment, {ly}", f"Gross outflow {B(b_out)}, inflow {B(b_in)}", value=B(b_adj, sign=True)),
               stat("Gap between the two counts", f"{ly} · counted as Alaska residents' income by BEA", value=B(gap, 1)),
               stat(f"BEA's adjustment, {adj_q}", "Latest quarter, seasonally adjusted annual rate", value=fnum(adj_m, 0, "$", "M", sign=True) if adj_m is not None else "—"),
               stat(f"Nonresident workers, {ly}", f"{fnum(t.get('nonresidents', 0) - tp.get('nonresidents', 0), 0, sign=True)} from a year earlier" if tp else "", value=fnum(t.get("nonresidents"))),
               stat("Seafood processing", f"Share of workers who were nonresidents, {ind.get('year', '') if not stale else ly}", value=fnum(sea[3], 1, suffix="%") if sea else "—")],
        body=[section("Two measures of the same paychecks", f"DOLWD counts {B(wages_bn, 1)} in wages paid to nonresidents in {ly}. BEA, whose figures feed Alaska's official personal income, counts {B(b_out)} of earnings by people living elsewhere, and nets that down to {B(b_adj, sign=True)}." if gap else "",
                      ch_cmp, ch_time),
              section("Why the numbers diverge", "", diverge, ch_q),
              section("What the gap means", "", means, reading),
              section("Share of workers who were nonresidents", f"Each year since {ys[0] if ys else ''}. The share dipped in 2020, when the pandemic shut down much of the seasonal economy, and has since climbed to near the record of {rec.get('pct', '')}% set in {rec.get('year', '')}.",
                      vbars("Nonresident share of Alaska workers", [str(y) for y in ys], pw,
                            "Percent of everyone who worked in Alaska during the year. Source: Alaska DOLWD, Nonresidents Working in Alaska.", dec=1, suffix="%",
                            bar_colors=[ACC if i == len(pw) - 1 else BLUE for i in range(len(pw))]) if pw else "",
                      vbars("Nonresident share of Alaska wages", [str(y) for y in ys], h.get("pct_wages") or [],
                            "Percent of all wages in DOLWD's payroll records. Source: Alaska DOLWD, worker residency data.", dec=1, suffix="%",
                            bar_colors=[ACC if i == len(ys) - 1 else BLUE for i in range(len(ys))]) if h.get("pct_wages") else ""),
              section("By industry", f"Percent of each industry group's workers who were nonresidents, {grp.get('year', '')}. {grp.get('note', '')} The report's detailed industry table for {ly} will be added once it is transcribed; the detail below is for {ind.get('year', '')}.",
                      hbar(f"Nonresident share of workers by industry group, {grp.get('year', '')}", [(r[0], r[3]) for r in grp.get("rows", [])],
                           "Source: Alaska DOLWD, worker residency data.", dec=1, suffix="%", highlight="Seafood", lw=330),
                      table(f"Industry groups, {grp.get('year', '')}", ["Industry group", "Workers", "Nonresidents", "Share"],
                            [(r[0], fnum(r[1]), fnum(r[2]), fnum(r[3], 1, suffix="%")) for r in grp.get("rows", [])], "", right=(1, 2, 3))) if stale else "",
              section("By industry" if not stale else f"By detailed industry, {ind.get('year', '')}", f"Percent of each industry's workers who were nonresidents, {ind.get('year', '')}. {ind.get('note', '')}",
                      hbar(f"Nonresident share of workers by industry, {ind.get('year', '')}", [(r[0], r[3]) for r in ind.get("rows", [])],
                           "Source: Alaska DOLWD, Nonresidents Working in Alaska.", dec=1, suffix="%", highlight="Seafood", lw=330) if ind.get("rows") else "",
                      table(f"Industries with the most nonresident workers, {ind.get('year', '')}", ["Industry", "Workers", "Nonresidents", "Share"],
                            [(r[0], fnum(r[1]), fnum(r[2]), fnum(r[3], 1, suffix="%")) for r in top],
                            "Some rows are parts of others: oilfield services is part of mining, quarrying, oil and gas.", right=(1, 2, 3)) if top else ""),
              section("By area", f"Percent of workers in each area who were nonresidents, {ars.get('year', '')}. {ars.get('note', '')}",
                      hbar(f"Nonresident share of workers by area, {ars.get('year', '')}", [(r[0], r[2]) for r in ars.get("rows", [])],
                           "Source: Alaska DOLWD, Nonresidents Working in Alaska.", dec=1, suffix="%", highlight="^Anchorage$|Matanuska", lw=260) if ars.get("rows") else ""),
              text("Context", [
                  f"Alaska's working-age population (ages 18 to 64) fell to {fnum(wa.get('value'))} in {wa.get('year', '')}, the lowest since 2008 and about {fnum(round((wa.get('peak', 0) - wa.get('value', 0)) / 1000))},000 below its {wa.get('peak_year', '')} peak, after more than a decade of net out-migration. With fewer residents of working age, employers have hired more workers from outside the state." if wa else "",
                  f"Commercial fishing isn't in these counts, because most fishermen are self-employed. The department estimates nonresidents were {hv.get('pct_workers')}% of the harvesting workforce in {hv.get('year')} and took in {hv.get('pct_earnings')}% of gross harvesting earnings." if hv else ""])],
        notes=[f"DOLWD counts a worker as a resident if they applied for a Permanent Fund Dividend in either of the two most recent years ({ly} or {int(ly) + 1 if ly else ''} for {ly}). Because dividend eligibility takes a full calendar year in the state, some recent movers are counted as nonresidents at first.",
               "DOLWD's counts come from state unemployment insurance wage records, so they leave out federal workers, the military and the self-employed. Its shares are of people who worked at any point in the year, not of jobs. Wages are total gross pay.",
               "BEA's residence adjustment is part of state personal income. BEA measures earnings where people work, then adds earnings residents bring in from other states and subtracts earnings that people living elsewhere take out. The two sides are published once a year in table SAINC91 (gross flow of earnings); FRED carries only the net figure, quarterly.",
               "BEA's earnings are net of contributions for government social insurance, while DOLWD's wages are gross, so the two aren't exactly the same concept; the difference is small next to the gap between them.",
               h.get("note", ""),
               "DOLWD's yearly figures are checked every Monday against its worker residency data page (new edition usually late January or February). BEA's gross flows are checked twice a month and change each September; its quarterly adjustment comes with each quarterly personal income release. The detailed industry and area tables and the fishing estimate come from the PDF report and are updated by hand."],
        sources=[src(f"Alaska DOLWD, Nonresidents Working in Alaska {ly}", m.get("url", "https://live.laborstats.alaska.gov/reshire/nonres.pdf")),
                 src("Alaska DOLWD, Alaska Worker Residency Information", m.get("data_page", "https://live.laborstats.alaska.gov/node/9177")),
                 src("Alaska Economic Trends, February 2026: nonresident workers", "https://live.laborstats.alaska.gov/sites/default/files/trends/feb26art2_0.pdf"),
                 src("BEA, SAINC91 gross flow of earnings (state annual personal income bulk download)", "https://apps.bea.gov/regional/downloadzip.htm"),
                 src("FRED, AKEADJ (Alaska residence adjustment, quarterly)", "https://fred.stlouisfed.org/series/AKEADJ"),
                 src("BEA, Local Area Personal Income Methodology: residence adjustment (2006 edition, archived)", "https://webarchive.library.unt.edu/web/20080917210921/http://bea.gov/regional/pdf/lapi2006/resadj.pdf"),
                 src("Census Bureau, Who counts as a resident for the ACS", "https://www.census.gov/help/topics/faq.who-counts-as-a-resident-for-the-acs.html")],
        tile=tile(value=f"${wages_bn:.1f}B" if wages_bn else None,
                  change=f"vs. {B(b_adj, sign=True)} BEA net adjustment" if b_adj is not None else "",
                  unit=f"wages paid to nonresidents · {fnum(v, 1, suffix='%')} of workers, {fnum(t.get('pct_wages'), 1, suffix='%')} of wages",
                  date=ly, period=f"Jan–Dec {ly}" if ly else "No data yet", cadence="Yearly", source="Alaska DOLWD, BEA"))


AREA_SHORT = {"Matanuska-Susitna Borough": "Mat-Su", "Anchorage, Municipality": "Anchorage",
              "Fairbanks North Star Borough": "Fairbanks North Star", "Juneau, City and Borough": "Juneau"}


def area_short(a):
    if a in AREA_SHORT:
        return AREA_SHORT[a]
    a = re.sub(r",\s*(City and Borough|Municipality)$", "", a)
    return re.sub(r"\s+(Borough|Census Area)$", "", a).strip()


def survey_blocks(a_ak, c_ak):
    """New homes by borough and census area from DOLWD's Alaska Housing Unit Survey
    (data/new-housing-units.json, from scripts/fetch_new_units.py). Unlike Census permits, the survey
    counts homes built where no permits are issued, so it is the fuller count, but yearly and later."""
    nu = load("new-housing-units")
    empty = {"stats": [], "body": [], "notes": [], "sources": []}
    yrs, areas, st = nu.get("years") or [], nu.get("areas") or {}, nu.get("state") or {}
    if not yrs or not areas or not st.get("total"):
        return empty
    ly, n = yrs[-1], len(yrs)
    tot = st["total"]
    at = lambda a, g="total", i=-1: areas[a][g][i]
    ranked = sorted(areas, key=lambda a: -(at(a) or 0))
    big = ranked[:5]
    ms = "Matanuska-Susitna Borough"
    ms_share = at(ms) / tot[-1] * 100 if ms in areas and tot[-1] else None
    last5 = lambda a: [v for v in areas[a]["total"][-5:] if v is not None]
    cols = [ACC, BLUE, ORANGE, "#2E7D4F", "#7A4FA3"]
    labs = [y if int(y) % 5 == 0 or y == ly else "" for y in yrs]
    permits = [a_ak.get(y) if c_ak.get(y) == 12 else None for y in yrs]
    rows = []
    for a in ranked:
        v = at(a)
        if v is None:
            continue
        l5 = last5(a)
        rows.append((area_short(a), fnum(v), fnum(at(a, "sf")), fnum(at(a, "mf")),
                     fnum(v / tot[-1] * 100, 1, suffix="%") if tot[-1] else "", fnum(sum(l5) / len(l5)) if l5 else ""))
    out = {
        "ly": ly, "survey_ly": tot[-1], "permits_ly": a_ak.get(ly) if c_ak.get(ly) == 12 else None,
        "stats": [stat(f"Homes built, {ly}", "All areas, including where no permits are issued · state survey", value=fnum(tot[-1])),
                  stat(f"Mat-Su share, {ly}", f"{fnum(at(ms))} of the state's new homes", value=fnum(ms_share, 0, suffix="%")) if ms_share is not None else ""],
        "body": [section("New homes by area",
                         f"The state labor department's Alaska Housing Unit Survey asks local governments and housing agencies each year how many new homes were built, "
                         f"including in places that don't issue building permits. It covers every borough and census area, {yrs[0]} to {ly}.",
                         lines("Permits vs. homes counted by the state survey, Alaska", labs,
                               [("State survey (all areas)", tot, ACC)] + ([("Census permits", permits, BLUE)] if any(permits) else []),
                               "Calendar years. Sources: Alaska DOLWD, Alaska Housing Unit Survey; Census Building Permits Survey via FRED.", step=500),
                         lines("New homes in the five busiest areas", labs,
                               [(area_short(a), areas[a]["total"], cols[i]) for i, a in enumerate(big)],
                               f"Ranked by {ly} total. Source: Alaska DOLWD, Alaska Housing Unit Survey.", step=250),
                         hbar(f"New homes by area, {ly}: the 15 busiest", [(area_short(a), at(a)) for a in ranked[:15] if at(a)],
                              "Every area is in the table below. Source: Alaska DOLWD, Alaska Housing Unit Survey.", highlight="^Mat-Su$", lw=230),
                         vbars("Single-family vs. multifamily, statewide", yrs, [("Single-family", st["sf"]), ("Multifamily", st["mf"])],
                               "Mobile homes are counted in the total but not shown. Source: Alaska DOLWD, Alaska Housing Unit Survey.", show_values=False),
                         table(f"New homes by area, {ly}", ["Area", f"Total {ly}", "Single-family", "Multifamily", "Share of state", f"Yearly average, {yrs[max(0, n - 5)]}–{ly}"],
                               rows, "Totals include mobile homes. Source: Alaska DOLWD, Alaska Housing Unit Survey.", right=(1, 2, 3, 4, 5)))],
        "notes": ["The state survey is yearly and comes out about eight or nine months after the year ends. The site checks for a new year's page twice a month and adds it automatically. The survey also reports quarters, but many areas report the whole year in the fourth quarter, so only yearly totals are used.",
                  "Area names follow the survey. The Valdez-Cordova Census Area was split in 2019; the survey lists the Copper River Census Area separately from 2023."],
        "sources": [src("Alaska DOLWD, Alaska New Housing Units (Alaska Housing Unit Survey), 2009 on", nu.get("url", "https://live.laborstats.alaska.gov/housing/new.html")),
                    src(f"Alaska DOLWD, Alaska New Housing Units, {ly}", f"https://live.laborstats.alaska.gov/housing/{ly}/new.html")],
    }
    out["stats"] = [x for x in out["stats"] if x]
    return out


def housing_supply_page(G, tile):
    """New homes authorized by building permits, per 1,000 residents, Alaska vs. U.S.
    Live: data/housing.json (AKBPPRIV, PERMITNSA) and data/population.json (AKPOP, B230RC0A052NBEA)."""
    hou, pop = load("housing"), load("population")
    sr = (hou.get("series") or {})
    ak, us = sr.get("AKBPPRIV"), sr.get("PERMITNSA")
    akp = {d[:4]: v for d, v in zip(*(((pop.get("series") or {}).get("AKPOP") or {}).get(k, []) for k in ("dates", "values")))}
    usp = {d[:4]: v for d, v in zip(*(((pop.get("series") or {}).get("B230RC0A052NBEA") or {}).get(k, []) for k in ("dates", "values")))}

    def annual(s):
        out, cnt = {}, {}
        for d, v in zip(s["dates"], s["values"]):
            if v is None:
                continue
            out[d[:4]] = out.get(d[:4], 0) + v
            cnt[d[:4]] = cnt.get(d[:4], 0) + 1
        return out, cnt

    if not ak or not ak.get("dates"):
        return None
    a_ak, c_ak = annual(ak)
    full = [y for y in sorted(a_ak) if c_ak[y] == 12]
    lf = full[-1]
    d = ak["dates"][-1]
    yy, mm = d[:4], d[5:7]
    last12 = sum(ak["values"][-12:])
    p_last = akp.get(lf) or (akp[max(akp)] if akp else None)
    p_now = akp[max(akp)] if akp else None
    r12 = last12 / p_now if p_now else None
    ytd = sum(v for dd, v in zip(ak["dates"], ak["values"]) if dd[:4] == yy and dd[5:7] <= mm)
    ytd0 = sum(v for dd, v in zip(ak["dates"], ak["values"]) if dd[:4] == str(int(yy) - 1) and dd[5:7] <= mm)
    ytd_chg = (ytd / ytd0 - 1) * 100 if ytd0 else None
    ten = [a_ak[y] for y in full[-10:]]
    vs10 = (a_ak[lf] / (sum(ten) / len(ten)) - 1) * 100 if ten else None
    pk = max(full, key=lambda y: a_ak[y])
    per_ak = {y: a_ak[y] / akp[y] for y in full if akp.get(y)}
    per_us, us12 = {}, None
    if us and us.get("dates"):
        a_us, c_us = annual(us)
        per_us = {y: a_us[y] * 1000 / usp[y] for y in a_us if c_us[y] == 12 and usp.get(y)}
        if usp and us["dates"][-1] >= d[:7]:
            ui = us["dates"].index(d) if d in us["dates"] else None
            if ui is not None and ui >= 11:
                us12 = sum(us["values"][ui - 11:ui + 1]) * 1000 / usp[max(usp)]
    yrs = [y for y in full if int(y) >= 1990 and y in per_ak]
    labs = [y if int(y) % 5 == 0 else "" for y in yrs]
    sers = [("Alaska", [per_ak[y] for y in yrs], ACC)]
    if per_us:
        sers.append(("U.S.", [per_us.get(y) for y in yrs], BLUE))
    bar_yrs = [y for y in sorted(a_ak) if int(y) >= 2010]
    MONF = MONTHS_FULL[int(mm) - 1]
    sv = survey_blocks(a_ak, c_ak)
    return dict(slug="new-housing", group=G, title="New housing supply", row="Local cost of living", status="live",
        lead="How many new homes Alaska is starting to build, measured by building permits and scaled to the population. Permits are the first official sign of new supply, months before a home is finished, and supply is what eventually decides whether rents and home prices keep climbing.",
        stats=[stat("Homes permitted, past 12 months", f"Housing units authorized, through {month(d)}", value=fnum(last12)),
               stat("Per 1,000 residents", "Past 12 months, Alaska", value=fnum(r12, 1)),
               stat("U.S., per 1,000 residents", "Past 12 months", value=fnum(us12, 1)) if us12 else stat(f"Alaska, {lf}", "Per 1,000 residents", value=fnum(per_ak.get(lf), 1)),
               stat(f"{yy} so far vs. last year", f"Units authorized, January–{MONF}", value=fnum(ytd_chg, 1, suffix="%", sign=True)),
               stat(f"Homes permitted, {lf}", f"{fnum(vs10, 0, suffix='%', sign=True)} vs. the 10-year average · peak since 1988: {fnum(a_ak[pk])} in {pk}", value=fnum(a_ak[lf]))]
              + sv["stats"],
        body=[section("New homes per 1,000 residents", "Housing units authorized by building permits each year, divided by the July 1 population.",
                      lines("Housing units permitted per 1,000 residents", labs, sers,
                            "Calendar years. Sources: Census Bureau building permits and population estimates via FRED.", dec=1, step=2)),
              section("Homes permitted each year", f"Total housing units authorized statewide since 2010. A single-family house is one unit; a 20-unit apartment building is 20. The peak since 1988 was {fnum(a_ak[pk])} in {pk}.",
                      vbars("Housing units authorized, Alaska", bar_yrs, [a_ak[y] for y in bar_yrs],
                            f"Faded bar: {yy} through {MONF}. Source: Census Building Permits Survey via FRED (AKBPPRIV).", partial_last=c_ak[bar_yrs[-1]] < 12, show_values=True),
                      chart("Units authorized each month", "bars", [{"file": "housing", "id": "AKBPPRIV", "label": "Alaska"}],
                            "Not seasonally adjusted: winter months are always low. Latest: {date}. Source: Census via FRED.", **{"from": f"{int(yy) - 2}-01-01"})),
              text("What permits miss", [
                  "The Census Bureau counts permits only in places that issue them. Much of the Mat-Su Borough and most of rural Alaska don't issue residential building permits, so homes built there never show up in these numbers." + (f" In {sv['ly']}, Census permits came to {fnum(sv['permits_ly'])} homes statewide; the state's survey, which also counts homes built without permits, found {fnum(sv['survey_ly'])}." if sv.get("permits_ly") else ""),
                  "A permit is also a plan, not a finished home. Some permitted projects are delayed or never built."]),
              *sv["body"],
              plan(["New homes per 1,000 residents in each area, using the state's borough population estimates."])],
        notes=["Population is the Census Bureau's July 1 estimate. The past-12-months rate uses the latest estimate.",
               "Permits are reported by the month they were issued, not seasonally adjusted.",
               *sv["notes"]],
        sources=[src("Census Bureau, Building Permits Survey", "https://www.census.gov/construction/bps/"),
                 *sv["sources"],
                 src("FRED, AKBPPRIV (Alaska housing units authorized)", "https://fred.stlouisfed.org/series/AKBPPRIV"),
                 src("FRED, PERMITNSA (U.S. housing units authorized)", "https://fred.stlouisfed.org/series/PERMITNSA"),
                 src("FRED, AKPOP (Alaska population)", "https://fred.stlouisfed.org/series/AKPOP"),
                 src("FRED, B230RC0A052NBEA (U.S. population)", "https://fred.stlouisfed.org/series/B230RC0A052NBEA")],
        tile=tile(value=fnum(r12, 1) if r12 else None,
                  change=f"vs {fnum(us12, 1)} U.S." if us12 else (f"{fnum(ytd_chg, 1, suffix='%', sign=True)} YTD" if ytd_chg is not None else ""),
                  unit="homes permitted per 1,000 residents", date=month(d),
                  period=f"12 months to {month(d)}", cadence="Monthly", source="Census permits"))


def young_worker_page(G, tile):
    """Monthly cost of a one-bedroom apartment, toddler care and two trips home a year, by area.
    Rent is live (data/rent.json); childcare and assumptions in data/manual/young-worker.json;
    fares in data/airfare.json. The arithmetic lives in whats_new.young_costs()."""
    m = manual("young-worker")
    rows, info = whats_new.young_costs()
    if not rows:
        return None
    by = {r["slug"]: r for r in rows}
    a, ms = by.get("anchorage"), by.get("mat-su")
    cc = m.get("childcare") or {}
    k = info["flights"]
    lo = min(rows, key=lambda r: r["total"])
    ten, info10 = whats_new.young_compare()
    a_s, a10 = a, next((r for r in ten if r["slug"] == "anchorage"), None)
    occ = m.get("outside_childcare") or {}
    care_years = ", ".join(sorted({str(cc.get("year", ""))} | {str(v["year"]) for v in occ.values() if isinstance(v, dict) and v.get("year")}))
    gaps = [r for r in ten if not r["total"]]
    no_care_note = (" and ".join(r["name"] for r in gaps) + (" is" if len(gaps) == 1 else " are") + " left out: no comparable childcare price.") if gaps else ""

    def rec(r):
        return receipt_html(r["name"], [("One-bedroom apartment", fnum(r["rent"], 0, "$")),
                                        ("Full-time toddler care", fnum(r["care"], 0, "$")),
                                        (f"{k} trips home a year, per month", fnum(r["flights"], 0, "$"))],
                            fnum(r["total"], 0, "$") + " a month",
                            f"Without childcare: {fnum(r['no_care'], 0, '$')}." + (f" Average pay in the area: {fnum(r['pay'], 0, '$')} a month." if r.get("pay") else ""))

    return dict(slug="young-worker-costs", group=G, title="Young-worker cost of living", row="Local cost of living", status="partial",
        lead="A custom measure of what it costs to start out in Alaska: rent for a one-bedroom apartment, full-time care for a toddler, and two trips home a year to see family Outside. Alaska's working-age population has shrunk for more than a decade as more people leave than arrive, and these are some of the bills that shape whether young workers stay.",
        stats=[stat("Anchorage, per month", "Rent + toddler care + two trips home", value=fnum(a["total"], 0, "$")) if a else "",
               stat("Anchorage, without childcare", "Rent + two trips home", value=fnum(a["no_care"], 0, "$")) if a else "",
               stat("Mat-Su, per month", "Same budget", value=fnum(ms["total"], 0, "$")) if ms else "",
               stat("Share of average Anchorage pay", f"Average monthly wage for jobs in Anchorage, {info['pay_year']}", value=fnum(a["share"], 0, suffix="%")) if a and a.get("share") else "",
               stat("Toddler care's share of the bill", f"Anchorage · lowest of the five Alaska areas: {lo['name']}, {fnum(lo['total'], 0, '$')}", value=fnum(a["care"] / a["total"] * 100, 0, suffix="%")) if a else ""],
        body=[section("The monthly bill", "Two of the five Alaska areas, item by item, using the state's rental survey.",
                      '<div class="receipts">' + "".join(rec(r) for r in (a, ms) if r) + "</div>"),
              section("Ten areas compared",
                      f"The same budget in the five Alaska areas and in five of the counties outside Alaska that the most Alaskans moved to ({info10['mig_years']} tax years). To compare like with like, rent here is the Census Bureau's figure for every area, so the Alaska totals are lower than in the bill above.",
                      hbar("Rent + toddler care + two trips home, per month", [(r["name"], round(r["total"])) for r in sorted(ten, key=lambda r: -(r["total"] or 0)) if r["total"]],
                           f"Rent: Census ACS {info10['acs_year']} 5-year estimates. Childcare: each state's market rate survey, {care_years}. Fares: {info['fare_year']} average."
                           + (" " + no_care_note if no_care_note else ""), prefix="$", highlight="^Anchorage$"),
                      table("What goes into each total", ["Area", "Rent (1BR)", "Toddler care", "Trips home", "Total", "Avg. pay", "Share of pay"],
                            [(r["name"], fnum(r["rent"], 0, "$"), fnum(r["care"], 0, "$") if r["care"] else "n/a", fnum(r["flights"], 0, "$"),
                              fnum(r["total"], 0, "$") if r["total"] else "n/a",
                              fnum(r["pay"], 0, "$") if r.get("pay") else "—", fnum(r["share"], 0, suffix="%") if r.get("share") else "—") for r in ten],
                            f"All figures per month. Rent is the median gross rent (rent plus utilities) for one-bedroom units. Trips home use the average fare from the nearest airport ({', '.join(sorted(set(r['airport'] for r in ten)))}), times {k}, spread over 12 months. Average pay is for jobs located in the county ({info['pay_year']}).", right=(1, 2, 3, 4, 5, 6)),
                      table("Where Alaskans moved", ["County", "People", "Per year", "Compared above"],
                            [(t["name"], fnum(t["total"]), fnum(t["total"] / len(t["people"])), "Yes" if t["fips"] in info10["mig_picked"] else "") for t in info10["mig_top"][:10]],
                            f"People moving from Alaska to each county, {info10['mig_years']} tax years, counted from tax returns (filers and their dependents)."
                            + "".join(" " + v for v in info10["mig_skipped"].values())
                            + (" The ranking has changed since the five were chosen; the list of areas is due for a review." if info10["mig_changed"] else ""),
                            right=(1, 2, 3)) if info10["mig_top"] else ""),
              text("How it's built", [
                  m.get("household", ""),
                  f"Rent is the median adjusted rent for a one-bedroom apartment in the state's {info['rent_year']} rental survey, which includes utilities. It updates automatically each year.",
                  f"Childcare is the {cc.get('label', '').lower()}, from the state's {cc.get('year', '')} market price survey. {cc.get('note', '')}",
                  f"Trips home are the average domestic itinerary fare from Anchorage, Fairbanks or Juneau in {info['fare_year']}. Most itineraries are round trips.",
                  "Average pay covers workers of every age. Workers in their twenties usually earn less than the average, so this budget would take a larger share of a typical young worker's paycheck."]),
              text("How the ten-area comparison is built", [
                  f"The five areas outside Alaska are among the counties that received the most people moving from Alaska in the IRS county-to-county migration data, {info10['mig_years']} tax years. Several are home to large military bases, such as Joint Base Lewis-McChord near Tacoma and Joint Base San Antonio, so military transfers are part of the flow." + "".join(" " + v for v in info10["mig_skipped"].values()),
                  f"Rent is the Census Bureau's American Community Survey median gross rent (rent plus utilities) for one-bedroom units, {info10['acs_year']} 5-year estimates, for all ten areas. Alaska's rental survey has no equivalent outside the state, and it runs well above the ACS"
                  + (f": {fnum(a_s['rent'], 0, '$')} for Anchorage in the {info['rent_year']} survey against {fnum(a10['rent'], 0, '$')} in the ACS" if a_s and a10 else "")
                  + ". The survey asks landlords about rents now; the ACS asks every renting household, including long-time tenants, and covers five years, so it is lower everywhere.",
                  "Outside Alaska, childcare is the 75th-percentile price for full-time toddler care in licensed child care centers from each state's own market rate survey, the same kind of survey and the same percentile as Alaska's: "
                  + "; ".join(f"{r['name']}, {v['raw']} ({v['year']})" for r in ten if r.get("outside") and (v := occ.get(r["slug"]) or {}).get("price"))
                  + ". Daily prices are converted to a month at five days a week, weekly prices at 52 weeks a year. Nevada's latest price survey is from 2022. The Texas figure is for the Alamo workforce area, Bexar and 12 nearby counties."
                  + "".join(f" {r['name']}: {(occ.get(r['slug']) or {}).get('note', '')}" for r in gaps),
                  f"Trips home use the same BTS average fare, from the area's own airport ({info10['out_fare_year']}); both Washington counties use Seattle-Tacoma. Pay is the same BLS average weekly wage, for jobs in the county ({info10['out_pay_year']})."])],
        notes=["The inputs come from different years because each is surveyed on its own schedule: rent every year, childcare every two to three years, fares every quarter.",
               "Mat-Su pay is for jobs in the Mat-Su. Many Mat-Su residents commute to higher-paying jobs in Anchorage.",
               "In the ten-area comparison the childcare surveys also differ by state and year (Alaska 2023, Arizona and Washington 2024, Texas 2025, Nevada 2022). Prices have risen since, so the older figures likely understate today's prices.",
               "Assumptions are kept in data/manual/young-worker.json; the out-of-state inputs in data/outside-costs.json."],
        sources=[src("Alaska DOLWD and AHFC, Alaska Rental Market Survey", "https://live.laborstats.alaska.gov/housing/rentnumbedrms.html"),
                 src("2023 Alaska Child Care Market Price Survey Report (ISER for the Child Care Program Office)", cc.get("url", "")),
                 src("thread Alaska, release of the 2023 Market Price Survey", cc.get("release", "")),
                 src("BTS TransStats, Average Domestic Airline Itinerary Fares", "https://transtats.bts.gov/AverageFare/"),
                 src("BLS, Quarterly Census of Employment and Wages", "https://www.bls.gov/cew/"),
                 src("IRS Statistics of Income, county-to-county migration data", "https://www.irs.gov/statistics/soi-tax-stats-migration-data"),
                 src("Census Bureau, American Community Survey 5-year estimates, table B25031 (median gross rent by bedrooms)", "https://data.census.gov/table/ACSDT5Y2024.B25031"),
                 *[src(v["source"], v["url"]) for v in {v["url"]: v for v in occ.values() if isinstance(v, dict) and v.get("url")}.values()]],
        tile=tile(value=fnum(a["total"], 0, "$") if a else None, change=f"{fnum(a['no_care'], 0, '$')} without childcare" if a else "",
                  unit="a month in Anchorage", date=info["rent_year"],
                  period=f"Rent {info['rent_year']}, childcare {info['care_year']}, fares {info['fare_year']}",
                  cadence="Yearly", source="DOLWD, ISER, BTS"))


# ---------------------------------------------------------------- seasonal payroll swing

SEASONAL_SECTORS = [  # (DOLWD name, short label, color)
    ("Manufacturing", "Manufacturing (mostly seafood)", ACC),
    ("Leisure & Hospitality", "Leisure and hospitality", ORANGE),
    ("Trans/Warehouse/Utilities", "Transportation, warehousing, utilities", BLUE),
    ("Construction", "Construction", "#6B4C9A"),
]
BASELINE_SECTORS = [
    ("Government", "Government", INK),
    ("Health Care", "Health care", "#7A8599"),
    ("Oil & Gas", "Oil and gas", "#2E7D6B"),
]
SUMMER = range(5, 10)  # May–September: where the summer peak is looked for


def para(*parts):
    """A paragraph mixing plain text and (label, href) links, for prose that points to other pages."""
    return "<p>" + "".join(f'<a href="{E(x[1])}">{E(x[0])}</a>' if isinstance(x, tuple) else E(x) for x in parts if x) + "</p>"


def textlinks(title, paras):
    paras = [p for p in paras if p]
    return f'<div class="textblock"><h3>{E(title)}</h3>{"".join(paras)}</div>' if paras else ""


def seasonal_page(G, tile):
    """The summer payroll swing: which industries stretch between January and midsummer and which
    barely move. Everything is worked out here from data/key-sectors.json (DOLWD CES, refreshed by
    fetch_data.py) and data/nonresident-workers.json, so the figures and the prose move with the data.
    The analysis text below is written to the numbers: when a comparison stops holding, its sentence
    changes or drops out rather than going stale."""
    ks = load("key-sectors").get("series") or {}
    if not all(ks.get(n) for n, _, _ in SEASONAL_SECTORS + BASELINE_SECTORS) or not ks.get("Total Nonfarm"):
        return None

    def by_year(name):
        out = {}
        for d, v in zip(ks[name]["dates"], ks[name]["values"]):
            if v is not None:
                out.setdefault(int(d[:4]), {})[int(d[5:7])] = v
        return out

    Y = {n: by_year(n) for n in ks}
    tot = Y["Total Nonfarm"]
    # The year shown: the latest with January through September, so its summer peak is in.
    yr = max(y for y, m in tot.items() if all(k in m for k in range(1, 10)))
    last_m = max(tot[yr])
    lastd = f"{yr}-{last_m:02d}-01"

    def peak(name, y):
        m = Y[name].get(y, {})
        ks_ = [k for k in SUMMER if k in m]
        if 1 not in m or not ks_:
            return None
        k = max(ks_, key=lambda k: m[k])
        return k, m[k], m[1]

    def swing(name, y, jobs=False):
        p = peak(name, y)
        return None if not p else (p[1] - p[2]) if jobs else (p[1] / p[2] - 1) * 100

    def avg(xs):
        xs = [x for x in xs if x is not None]
        return sum(xs) / len(xs) if xs else None

    def ann(name, y):
        m = Y[name].get(y, {})
        ms = [k for k in range(1, last_m + 1)] if y == yr else list(range(1, 13))
        return avg([m.get(k) for k in ms]) if all(k in m for k in ms) else None

    years = sorted(y for y in tot if y <= yr and peak("Manufacturing", y))
    tens = [y for y in years if 2010 <= y <= 2019]
    mf, mf_k, mf_jan = peak("Manufacturing", yr)[1], peak("Manufacturing", yr)[0], peak("Manufacturing", yr)[2]
    mf_sw, mf_10 = swing("Manufacturing", yr), avg([swing("Manufacturing", y) for y in tens])
    # lowest manufacturing summer peak since ... (2020's pandemic summer set aside)
    mf_since = next((y for y in sorted(years, reverse=True) if y < yr and y != 2020 and peak("Manufacturing", y)[1] <= mf), None)
    mf_1519 = avg([peak("Manufacturing", y)[1] for y in years if 2015 <= y <= 2019])
    lh_sw, lh_10 = swing("Leisure & Hospitality", yr), avg([swing("Leisure & Hospitality", y) for y in tens])
    tw_k, tw, tw_jan = peak("Trans/Warehouse/Utilities", yr)
    tw_sw = swing("Trans/Warehouse/Utilities", yr)
    tw_run = 0  # consecutive years with a new summer high
    for y in sorted(years, reverse=True):
        prev = [peak("Trans/Warehouse/Utilities", x)[1] for x in years if x < y]
        if prev and peak("Trans/Warehouse/Utilities", y)[1] > max(prev):
            tw_run += 1
        else:
            break
    co_k, co, co_jan = peak("Construction", yr)
    co_sw, co_10 = swing("Construction", yr), avg([swing("Construction", y) for y in tens])
    co_jobs, co_jobs10 = swing("Construction", yr, True), avg([swing("Construction", y, True) for y in tens])
    co_peak10 = avg([peak("Construction", y)[1] for y in tens])
    co_jan_max = max((Y["Construction"][y][1], y) for y in years)
    tn_k, tn, tn_jan = peak("Total Nonfarm", yr)
    tn_jobs, tn_10 = tn - tn_jan, avg([swing("Total Nonfarm", y, True) for y in tens])
    tn_rest = [(swing("Total Nonfarm", y, True), y) for y in years if y != 2020]  # 2020: no summer hiring to speak of
    tn_low = tn_jobs <= min(v for v, _ in tn_rest)
    tn_tie = [y for v, y in tn_rest if y != yr and v == tn_jobs]
    lg = Y.get("Local Government", {}).get(yr, {})
    lg_drop = (lg[1] - min(lg[k] for k in SUMMER if k in lg)) if lg.get(1) else None

    gov, hc, og = ann("Government", yr), ann("Health Care", yr), ann("Oil & Gas", yr)
    mfa, tna = ann("Manufacturing", yr), ann("Total Nonfarm", yr)
    share = (gov + hc) / tna * 100
    y0 = min(y for y in years if ann("Health Care", y) and ann("Government", y))
    share0 = (ann("Government", y0) + ann("Health Care", y0)) / ann("Total Nonfarm", y0) * 100
    hc0 = ann("Health Care", y0)
    gov_pk = max((ann("Government", y), y) for y in years if y < yr and ann("Government", y))
    og_pk = max((ann("Oil & Gas", y), y) for y in years if ann("Oil & Gas", y))
    og_lo = min((ann("Oil & Gas", y), y) for y in years if ann("Oil & Gas", y))

    nr = load("nonresident-workers") or {}
    nrg = {r[0]: r[3] for r in (nr.get("industry_groups") or {}).get("rows", [])}
    nr_y = (nr.get("industry_groups") or {}).get("year")
    nh = nr.get("history") or {}
    nr_tot = (nh.get("pct_workers") or [None])[-1]
    nr_top = nr_tot is not None and nr_tot >= max(nh.get("pct_workers") or [0])

    MF = lambda k: MONTHS_FULL[k - 1]
    k_ = lambda v, dec=1: fnum(v / 1000, dec, suffix="k")
    pc = lambda v, sign=True: fnum(v, 0, suffix="%", sign=sign)
    YTD = f"January–{MF(last_m)} average" if last_m < 12 else "full-year average"

    # Chart 1: this year by month, January = 100
    mlabs = [MON[k - 1] for k in range(1, last_m + 1)]
    idx = lambda n: [Y[n][yr][k] / Y[n][yr][1] * 100 if k in Y[n][yr] else None for k in range(1, last_m + 1)]
    ch_idx = lines(f"Payroll jobs by month, {yr} (January = 100)", mlabs,
                   [(lab, idx(n), c) for n, lab, c in SEASONAL_SECTORS + BASELINE_SECTORS],
                   f"Each industry's jobs divided by its own January {yr} level. Preliminary. Source: Alaska DOLWD, Current Employment Statistics, not seasonally adjusted.",
                   dec=0, step=25)
    # Chart 2: levels of the seasonal industries over the past few years (rebuilt on every refresh)
    span = [(y, k) for y in range(yr - 3, yr + 1) for k in range(1, 13) if k in tot.get(y, {})]
    ch_lvl = lines("Seasonal industries, payroll jobs by month (thousands)", [str(y) if k == 1 else "" for y, k in span],
                   [(lab, [Y[n].get(y, {}).get(k, 0) / 1000 or None for y, k in span], c) for n, lab, c in SEASONAL_SECTORS],
                   f"Not seasonally adjusted. Latest: {month(lastd)} (preliminary). Source: Alaska DOLWD, Current Employment Statistics.",
                   dec=1, step=10)
    # Chart 3: the summer swing by year
    ylabs = [str(y) if y % 5 == 0 else "" for y in years]
    ch_hist = lines("Summer swing by year: peak month vs. January", ylabs,
                    [(lab, [swing(n, y) for y in years], c) for n, lab, c in SEASONAL_SECTORS],
                    f"Percent by which each industry's highest month from May to September was above January of the same year, {years[0]}–{yr}. In 2020 the pandemic wiped out most summer hiring. Source: Alaska DOLWD, Current Employment Statistics.",
                    dec=0, step=50)
    # Chart 4: the baseline, annual averages
    by = [y for y in years if y >= y0]
    ch_base = lines("Average payroll jobs per year (thousands)", [str(y) if y % 5 == 0 else "" for y in by],
                    [(lab, [(ann(n, y) or 0) / 1000 or None for y in by], c) for n, lab, c in BASELINE_SECTORS + SEASONAL_SECTORS[:1]],
                    f"Annual averages; {yr} is the {YTD}. Source: Alaska DOLWD, Current Employment Statistics.", dec=1, step=20)
    nr_order = ["Seafood Processing", "Leisure and Hospitality", "Oil Industry", "Construction", "Trade, Transportation and Utilities", "Educational and Health Services"]
    ch_nr = hbar(f"Share of workers who were nonresidents, {nr_y}", sorted([(g, nrg[g]) for g in nr_order if g in nrg], key=lambda r: -r[1]),
                 "Everyone who worked in the industry during the year. Source: Alaska DOLWD, Nonresidents Working in Alaska.",
                 dec=1, suffix="%", highlight="Seafood", lw=300) if nrg else ""

    # ---------------------------------------------------------------- analysis prose
    # Written to the numbers above. Review here: every figure is filled from the data at build time.
    lead = (f"Alaska's payrolls stretch by about {fnum(round(tn_jobs, -2))} jobs between January and midsummer, then contract again. "
            "Which industries stretch, and which barely move, shows where the economy adjusts quickly to demand and where it may be running into limits.")

    s1 = textlinks("What the numbers show", [
        para(f"Construction rose from {k_(co_jan)} jobs in January {yr} to {k_(co)} in {MF(co_k)}, up {pc(co_sw, False)}. "
             f"In the 2010s its summer swing averaged {pc(co_10, False)}, or about {fnum(round(co_jobs10, -2))} jobs; in {yr} it was {fnum(round(co_jobs, -2))}."),
        para("The narrower swing comes from a higher winter base, not a smaller summer. "
             + (f"January construction employment, {k_(co_jan)}, was " + ("the highest on record" if co_jan_max[1] == yr else f"second only to {k_(co_jan_max[0])} in {co_jan_max[1]}") + f" (the series starts in {years[0]}), "
                if co_jan >= sorted(Y['Construction'][y][1] for y in years)[-2] else f"January construction employment was {k_(co_jan)}, ")
             + f"while the summer peak, {k_(co)}, was " + ("above" if co > co_peak10 else "below") + f" the 2010s average of {k_(co_peak10)}. "
             "More work may now run through winter, North Slope oil field construction among it, but the monthly survey doesn't split construction by region or project, so this page can't confirm the cause."),
        para(f"Transportation, warehousing and utilities peaked at {k_(tw)} in {MF(tw_k)}, {pc(tw_sw, False)} above January"
             + (f", and set a new summer high for the {['', '', 'second', 'third', 'fourth', 'fifth', 'sixth'][tw_run] if tw_run < 7 else str(tw_run) + 'th'} year in a row." if tw_run >= 2 else ".")
             + " That's summer capacity growing, not hitting a ceiling, at least in the jobs that got filled."),
    ])
    s1b = textlinks("What they can't show", [
        para("Payroll counts measure jobs that were filled, not jobs that went unfilled or projects that never started. "
             "A housing shortage, slow permitting or costly shipping (including the Jones Act's limits on coastwise shipping) could each cap summer capacity, but none of them shows up directly in these figures. "
             "A binding limit would show up as rising pay, postings that stay open, and rents and freight rates that climb in summer: see ",
             ("Wage growth", "/wage-growth/"), ", ", ("Job postings", "/job-postings/"), ", ", ("Median rent", "/rent/"), ", ",
             ("Freight costs", "/freight/"), " and ", ("New housing supply", "/new-housing/"), "."),
    ])
    s2 = textlinks("What the numbers show", [
        para(f"In {yr} so far, government averaged {k_(gov)} payroll jobs and health care {k_(hc)}: {k_(gov + hc)} together, or {fnum(share, 1)}% of all payroll jobs. "
             f"Oil and gas averaged {k_(og)}. Manufacturing averaged {k_(mfa)}, with a January floor of {k_(mf_jan)}."),
        para(f"The mix inside that third has shifted. Government jobs peaked at an average of {k_(gov_pk[0])} in {gov_pk[1]} and are {fnum((1 - gov / gov_pk[0]) * 100, 0)}% lower now; "
             f"health care has grown from {k_(hc0)} in {y0} to {k_(hc)}" + (", nearly doubling" if 1.8 <= hc / hc0 < 2 else ", more than doubling" if hc / hc0 >= 2 else "")
             + f". The combined share was {fnum(share0, 1)}% in {y0}, so the baseline's weight has changed less than its makeup."),
        para("Health care is the textbook case of what economists call Baumol's cost disease: a labor-intensive service whose productivity grows slowly, so its costs and its share of jobs tend to rise as the rest of the economy gets more productive. "
             f"Oil and gas, by contrast, averaged {k_(og_pk[0])} jobs in {og_pk[1]}, fell to {k_(og_lo[0])} in {og_lo[1]}, and is at {k_(og)} now."),
        para("Government isn't quite flat either: " + (f"local government drops by about {fnum(round(lg_drop, -2))} jobs from January to its summer low as school staff come off payrolls, offsetting part of the private summer surge." if lg_drop else "school staff come off local government payrolls each summer.")),
    ])
    s2b = textlinks("What they can't show", [
        para("The payroll survey counts jobs by industry, not by who pays for them. Much of Alaska's health care is paid for through Medicaid, Medicare, the tribal health system and other federal programs, "
             "but the split between privately and publicly funded jobs isn't measured here, so the question of how much of the state's payroll stability rests on transfers stays open. "
             "For income from transfers, including the Permanent Fund dividend, see ", ("Personal income", "/personal-income/"), "."),
    ])
    s3 = textlinks("What the numbers show", [
        para(f"Statewide, payroll jobs rose by {fnum(round(tn_jobs, -2))} from January to {MF(tn_k)} {yr}, compared with an average of {fnum(round(tn_10, -2))} in the 2010s"
             + ((f", tied with {tn_tie[-1]} for the smallest" if tn_tie else ", the smallest") + f" January-to-summer gain since the series begins in {years[0]}, apart from the pandemic year 2020." if tn_low else ".")),
        para(f"Most of the shortfall is in seafood processing. Manufacturing jobs rose {pc(mf_sw, False)} from January to {MF(mf_k)} ({k_(mf_jan)} to {k_(mf)}), against a 2010s average swing of {pc(mf_10, False)}. "
             + (f"The {MF(mf_k)} peak was the lowest since {mf_since}, setting aside 2020, and {k_(mf_1519 - mf)} below the 2015–2019 average of {k_(mf_1519)}." if mf_since else f"The {MF(mf_k)} peak was {k_(mf_1519 - mf)} below the 2015–2019 average of {k_(mf_1519)}.")),
        para(f"Leisure and hospitality swung {pc(lh_sw, False)}, " + ("close to" if abs(lh_sw - lh_10) < 4 else "above" if lh_sw > lh_10 else "below") + f" its 2010s average of {pc(lh_10, False)}. "
             + (f"The summer workforce leans on people from outside: in {nr_y}, {fnum(nrg.get('Seafood Processing'), 1)}% of seafood processing workers and {fnum(nrg.get('Leisure and Hospitality'), 1)}% of leisure and hospitality workers were not Alaska residents"
                + (f", and the nonresident share of all workers, {fnum(nr_tot, 1)}%, was the highest since the yearly series began in {nh['years'][0]}." if nr_top else ".") if nrg else "")),
        para("Read together, these point less to Alaska failing to draw seasonal workers than to fewer seasonal jobs on offer in seafood processing: "
             "the processing peak has shrunk while tourism's swing held and the share of workers coming from outside the state rose.") if nrg and mf_sw < mf_10 and abs(lh_sw - lh_10) < 6 else "",
    ])
    s3b = textlinks("What they can't show", [
        para("These figures can't separate a drop in demand (plant closures, prices, smaller harvests) from a drop in supply (workers choosing other places, including lower-cost states where pay is rising). "
             "Payroll counts show only the jobs that were filled. Telling the two apart would take seafood processing pay, processor announcements and the next nonresident report. See ",
             ("Where the paychecks go", "/nonresident-workers/"), " and ", ("Net migration", "/net-migration/"), "."),
    ])

    return dict(slug="seasonal-jobs", group=G, title="Summer payroll surge", row="Labor market", status="live",
        lead=lead,
        stats=[stat(f"Manufacturing, {MON[mf_k - 1]} vs. Jan {yr}", f"{k_(mf)} vs. {k_(mf_jan)} jobs · 2010s average {pc(mf_10)}", value=pc(mf_sw)),
               stat(f"Transportation and warehousing, {MON[tw_k - 1]} {yr} peak", f"Incl. utilities · {pc(tw_sw)} from January", value=k_(tw)),
               stat("Government and health care", f"Share of payroll jobs, {yr} so far · {k_(gov + hc)} jobs vs. {k_(og)} in oil and gas", value=fnum(share, 1, suffix="%")),
               stat("Jobs added, January to summer", f"All industries, Jan to {MON[tn_k - 1]} {yr} · 2010s average {fnum(round(tn_10, -2), sign=True)}", value=fnum(round(tn_jobs, -2), sign=True)),
               stat(f"{yr} figures", "Revised each March when DOLWD benchmarks to unemployment insurance records", value="Preliminary")],
        body=[section("How each industry moves through the year", f"Monthly payroll jobs in {yr}, scaled so January equals 100: seasonal industries swing while the baseline barely moves. Below, the seasonal industries' actual levels over the past four years.",
                      ch_idx, ch_lvl),
              section("Binding constraints and summer capacity", "Construction and transportation each add thousands of jobs between January and August. Whether that's a market clearing easily or one pressing against limits depends on what happens at the margin.",
                      s1, s1b),
              section("The baseline: goods vs. transfers and services", "Government and health care barely follow the seasons, and together they make up about a third of Alaska's payroll jobs. Oil and gas and the winter floor of seafood processing are a fraction of that.",
                      ch_base, s2, s2b),
              section("Revealed preference and seasonal migration", "The summer surge depends on people coming from elsewhere. How big it is each year is one test of how attractive Alaska's seasonal work still is.",
                      ch_hist, s3, ch_nr, s3b)],
        notes=["Current Employment Statistics (CES) counts payroll jobs by place of work, from a monthly survey of employers. A person with two jobs is counted twice; the self-employed, most commercial fishermen and uniformed military aren't counted.",
               "Figures are not seasonally adjusted, which is the point of this page.",
               f"{yr} figures are preliminary. Each March, DOLWD revises the previous year's estimates to match the Quarterly Census of Employment and Wages (QCEW), a near-complete count from unemployment insurance tax records. Seasonal industries can be revised noticeably.",
               "Summer swing: the highest month from May through September compared with January of the same year.",
               "Manufacturing in Alaska is mostly seafood processing; DOLWD doesn't publish a separate monthly seafood processing figure for recent months.",
               "Government includes federal civilian, state, local (including school districts) and tribal government. Health care counts private employers, including nonprofits; hospitals run by government are counted under government.",
               "The nonresident shares come from DOLWD's annual report, which counts people who worked at any point in the year rather than jobs, and runs about two years behind."],
        sources=[src("Alaska DOLWD, monthly employment by industry (CES)", "https://live.laborstats.alaska.gov/labforce/000000/01/ces.html"),
                 src("Alaska DOLWD, CES data as CSV", "https://live.laborstats.alaska.gov/labforce/csv/000000/01/ces.csv"),
                 src("Alaska DOLWD, Quarterly Census of Employment and Wages (QCEW)", "https://live.laborstats.alaska.gov/article/current-quarterly-census-employment-and-wages-qcew"),
                 src("Alaska DOLWD, Alaska Worker Residency Information", nr.get("data_page", "https://live.laborstats.alaska.gov/data-pages/alaska-worker-residency-information"))],
        tile=tile(value=pc(mf_sw), change=f"2010s avg {pc(mf_10)}", unit=f"manufacturing jobs, {MON[mf_k - 1]} vs. Jan (mostly seafood)",
                  date=lastd, period=f"Jan–{MON[mf_k - 1]} {yr}", cadence="Monthly", source="Alaska DOLWD"))


def gdp_facts():
    """Figures the GDP page quotes in its text, read at build time from data/gdp.json."""
    S = (load("gdp").get("series") or {})
    m = lambda k: dict(zip(S[k]["dates"], S[k]["values"])) if k in S else {}
    n, r, mn, mr, nn, nr = (m(k) for k in ("AKNGSP", "AKRGSP", "AKMINNGSP", "AKMINRGSP", "AK_NONOIL_NGSP", "AK_NONOIL_RGSP"))
    f = {}
    ys = sorted(set(n) & set(r) & set(mn) & set(mr) & set(nn) & set(nr))
    if ys:
        y = ys[-1]
        f.update(year=y[:4], nom=n[y] / 1000, real=r[y] / 1000, gap=(n[y] - r[y]) / 1000, p_all=n[y] / r[y] * 100 - 100,
                 p_oil=mn[y] / mr[y] * 100 - 100, p_rest=nn[y] / nr[y] * 100 - 100)
    nq, rq = m("AKNQGSP"), m("AKRQGSP")
    qs = sorted(set(nq) & set(rq))
    if len(qs) >= 2:
        a, b = qs[-2], qs[-1]
        f.update(q=fdate(b, "quarterly"), q_nom=((nq[b] / nq[a]) ** 4 - 1) * 100, q_real=((rq[b] / rq[a]) ** 4 - 1) * 100)
    return f


def gdp_body():
    f = gdp_facts()
    G_ = "gdp"
    gap = []
    if f.get("year"):
        gap.append(f"In {f['year']}, nominal GDP was ${f['nom']:.1f}B and real GDP ${f['real']:.1f}B in 2017 dollars. The ${f['gap']:.1f}B difference is not extra output. "
                   f"It is how much the prices of what Alaska produces have risen since 2017: about {f['p_all']:.0f}% on average. Because real GDP is stated in 2017 prices, the two lines meet in 2017 and the gap after that tracks prices.")
    gap.append("When nominal GDP grows much faster than real GDP, rising prices are doing the work, often oil. When the two grow together, Alaska is producing more. When real GDP stalls while nominal GDP climbs, prices are rising on flat output.")
    if f.get("q"):
        gap.append(f"In {f['q']}, nominal GDP {'grew' if f['q_nom'] >= 0 else 'fell'} at a {abs(f['q_nom']):.1f}% annual rate while real GDP {'grew' if f['q_real'] >= 0 else 'fell'} {abs(f['q_real']):.1f}%"
                   + (": higher prices, not more production." if f["q_nom"] > 0 >= f["q_real"] else "."))
    prices = ""
    if f.get("year"):
        ab = lambda v: f"{abs(v):.0f}% {'above' if v >= 0 else 'below'}"
        prices = (f" In {f['year']}, non-oil prices were {ab(f['p_rest'])} 2017 levels and oil and gas prices {ab(f['p_oil'])}"
                  + (", so most of that year's gap came from price increases across the rest of the economy, not from oil." if f["p_rest"] > f["p_oil"] else ", so oil prices account for much of that year's gap."))
    return [
        section("Real and nominal GDP", "Real GDP measures the volume of what Alaska produces, valued at 2017 prices: barrels pumped, freight hauled, fish processed, buildings put up, services delivered. Nominal GDP values the same output at each year's own prices, which is what drives wages, profits, and oil and gas revenue to the state. This site leads with real GDP so that an oil price spike or general inflation doesn't look like growth.",
                chart("Real and nominal GDP", "line", [{"file": G_, "id": "AKRGSP", "label": "Real", "scale": 0.001},
                                                       {"file": G_, "id": "AKNGSP", "label": "Nominal", "scale": 0.001}],
                      "Billions of dollars, annual. Real is in chained 2017 dollars; nominal in current dollars. Latest: {date}. Source: BEA via FRED.", dec=0, prefix="$", suffix="B"),
                text("Reading the gap", gap)),
        section("Prices behind the gap", "Price index of Alaska's output, 2017 = 100, worked out as nominal GDP divided by real GDP. Oil and gas moves with crude prices; the rest of the economy has risen more steadily." + prices,
                chart("Price index of Alaska's output", "line", [{"file": G_, "id": "AKNGSP", "label": "Total", "div": {"file": G_, "series": "AKRGSP", "scale": 100}},
                                                                {"file": G_, "id": "AKMINNGSP", "label": "Oil & gas", "div": {"file": G_, "series": "AKMINRGSP", "scale": 100}},
                                                                {"file": G_, "id": "AK_NONOIL_NGSP", "label": "Non-oil", "div": {"file": G_, "series": "AK_NONOIL_RGSP", "scale": 100}}],
                      "2017 = 100. Annual. Oil & gas is BEA's whole mining sector. Latest: {date}. Source: BEA via FRED; worked out from BEA figures (see Data notes).", dec=0, zero=False)),
        section("Quarterly growth", "Percent change at an annual rate: real GDP, total and non-oil, and nominal GDP.",
                chart("Quarterly GDP growth", "bars", [{"file": G_, "id": "AKRQGSP", "label": "Real", "transform": "qgrowth"},
                                                       {"file": G_, "id": "AK_NONOIL_RQGSP", "label": "Real non-oil", "transform": "qgrowth"},
                                                       {"file": G_, "id": "AKNQGSP", "label": "Nominal", "transform": "qgrowth"}],
                      "Latest: {date}.", dec=1, suffix="%", **{"from": "2022-01-01"})),
    ]


def pages():
    P = []
    ks, bf, col, hou, lab, pop, gdp, en, util = (load(x) for x in
        ["key-sectors", "business-formation", "cost-of-living", "housing", "labor", "population", "gdp", "energy", "electricity-utilities"])
    m_en, m_ks, m_bf, m_col, m_hou, m_pop = (manual(x) for x in ["energy", "key-sectors", "business-formation", "cost-of-living", "housing", "population"])

    def tile(main=None, chg=None, value=None, change="", unit="", date="", period="", cadence="", source="", track=None):
        """A front-page tile. Every tile must say what its number covers (period), how often
        it's published (cadence, one of PULSE_CADENCES or BENCH_CADENCES; it decides the
        tile's section) and where it comes from (source). A live tile's period can use
        {date}, {year} and {prev_year}, filled from its main series. track: the whats_new
        keys that count as new data for this tile (default: every item on its page)."""
        return {"main": main, "chg": chg, "value": value, "change": change, "unit": unit, "date": date,
                "period": period, "cadence": cadence, "source": source, "track": track}

    # ======================= INPUT COSTS =======================
    G = "Micro · Input costs"
    P.append(dict(slug="electricity", group=G, title="Electricity", custom=True, row="Input costs",
        tile=tile({"file": "energy", "series": "AK-ALL", "dec": 1, "suffix": "¢"}, {"file": "energy", "series": "AK-ALL", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " y/y"}, unit="avg price, ¢/kWh",
                  period="{date}", cadence="Monthly", source="EIA")))

    # Hand-built page (site/natural-gas/index.html), like Electricity. Its figures live in
    # data/manual/natural-gas.json (Enstar cost of gas, supply) and data/natural-gas.json (EIA).
    gca = manual("natural-gas").get("gca", {}).get("rows", [])
    g_now, g_prev = (gca[-1], gca[-2]) if len(gca) >= 2 else (None, None)
    P.append(dict(slug="natural-gas", group=G, title="Railbelt natural gas", custom=True, row="Input costs",
        tile=tile(value=f"${g_now['value']:.2f}" if g_now else "—",
                  change=f"{(g_now['value'] / g_prev['value'] - 1) * 100:+.1f}% from {g_prev['period']}" if g_now else "",
                  unit="Enstar cost of gas, per Mcf",
                  period=(f"Jul {g_now['start'][:4]}–Jun {int(g_now['start'][:4]) + 1}" if g_now['start'][5:] == "07" else g_now["period"]) if g_now else "No data yet",
                  cadence="Yearly", source="Enstar filings (RCA)", track=["gca"])))

    # Freight costs: series and receipts from data/freight.json (scripts/fetch_freight.py); inputs in data/manual/freight.json.
    fr = load("freight")
    fr_status = load("status").get("freight", {})
    fr_man = manual("freight")
    rc = fr.get("receipts", {})

    def fr_date(d):
        y, m, dd = map(int, d.split("-"))
        return f"{MON[m - 1]} {dd}, {y}"

    def fr_val(r):
        v, u = r["value"], r["unit"]
        return f"{v:g}%" if u == "%" else f"${v:,.0f}" if v >= 100 else f"${v:,.2f}"

    def receipt(kick, lines, total, note):
        rows = "".join(f'<div class="rl"><span>{E(a)}</span><span>{E(b)}</span></div>' for a, b in lines)
        return (f'<div class="receipt"><span class="kick">{E(kick)}</span>{rows}'
                f'<div class="rt"><span>Total</span><span>{E(total)}</span></div><p>{E(note)}</p></div>')

    receipts_html = ""
    t, pl = rc.get("trailer"), rc.get("pallet")
    if t and pl:
        tn = f"Same load in January 2025: ${t['jan2025']:,.0f}, so up {(t['total'] / t['jan2025'] - 1) * 100:.0f}%." if t.get("jan2025") else ""
        if t.get("pamp_next"):
            tn += f" The port surcharge rises to ${t['pamp_next']['value']:,.2f} on {fr_date(t['pamp_next']['effective'])}."
        pn = f"Same pallet by Everts: ${pl['everts']:,.0f}. By USPS bypass mail: ${pl['bypass']:,.0f}."
        if pl.get("jan2025"):
            pn = f"In January 2025: about ${pl['jan2025']:,.0f}. " + pn
        receipts_html = '<div class="receipts">' + receipt(
            "One 40-ft trailer of groceries · Tacoma to Anchorage",
            [(f"TOTE base rate (tariff Item 2300)", f"${t['base']:,.0f}"), (f"Ocean fuel surcharge, {t['fsc']:g}%", f"${t['fuel']:,.0f}"),
             ("Port of Alaska modernization surcharge", f"${t['pamp']:,.2f}")], f"${t['total']:,.0f}", tn) + receipt(
            "1,000 lb pallet · Anchorage to Bethel · Northern Air Cargo",
            [(f"Base rate, ${pl['rate']:.2f}/lb", f"${pl['base']:,.0f}"), (f"Fuel surcharge, {pl['fsc']:g}%", f"${pl['fuel']:,.0f}"),
             ("Federal air cargo tax, 6.25%", f"${pl['tax']:,.0f}")], f"${pl['total']:,.0f}", pn) + "</div>"

    fr_rows = [(r["mode"], r["label"], fr_val(r) + ("/lb" if r["unit"] == "$/lb" else ""), fr_date(r["effective"])) for r in fr.get("current", [])]
    FS = {"file": "freight"}
    P.append(dict(slug="freight", group=G, title="Freight costs", row="Input costs", status="live",
        lead="Almost everything sold in Alaska arrives by ship, barge, truck or plane, so shipping costs are built into the price of nearly every good. This page tracks what it costs to move freight to and within Alaska, from the carriers' own published rates and fuel surcharges.",
        body=[section("What two typical shipments cost today", "Itemized from the published rates in effect now.", receipts_html),
              section("How these costs have changed", "Each chart follows one specific cost over time.",
                      chart("Groceries in one 40-ft trailer, Tacoma to Anchorage", "line", [{**FS, "id": "ocean:container", "label": "Rate + surcharges"}],
                            "TOTE tariff rate (Item 2300) plus TOTE's ocean fuel surcharge and the Port of Alaska modernization surcharge. Before TOTE's tariffs posted online, the rate is carried back using its announced rate increases.", prefix="$", zero=False),
                      chart("A 1,000 lb pallet flown from Anchorage to Bethel", "line", [{**FS, "id": "pallet:nac:BET", "label": "Delivered"}],
                            "Northern Air Cargo base rate plus fuel surcharge and the 6.25% federal air cargo tax. Northern Air Cargo posts only its current surcharge, so earlier months use Carlile Transportation's in-state air surcharge. Latest: {date}.", prefix="$", zero=False)),
              section("What a shipment costs now", "The latest published rate for each route tracked here, with the date it took effect. Fuel surcharges are added on top of the base rates.",
                      table("Current published rates", ["Mode", "Rate", "Value", "Effective"], fr_rows,
                            f"Collected {fr_date(fr['fetched']) if fr.get('fetched') else ''}. Air rates before fuel surcharge and the 6.25% federal air cargo tax. Bypass mail is a postal rate set by law.", right=(2,)))],
        notes=["These are published list prices. Large shippers negotiate contract rates, which move with the same surcharges but start from different base rates.",
               "TOTE posts only recent tariffs. Before November 2026 its rate is carried back using its general rate increases: 6.25% (Nov 2026), 5.75% (Nov 2025) and 7.5% (Nov 2024).",
               "TOTE's ocean surcharge did not change between May 2022 and March 2026, so the level in its oldest posted tariff is used for that whole stretch.",
               "Every rate and surcharge collected is saved with the date it took effect (data/freight-observations.json), so the charts can be rebuilt and checked."]
              + [n for n in fr_status.get("notes", []) if "in-state air" in n],
        sources=[src("TOTE Maritime Alaska, tariffs and notifications", "https://www.totemaritime.com/alaska/tote-alaska-notifications/"),
                 src("Alaska Railroad, fuel surcharge (customer tools)", "https://www.alaskarailroad.com/freight/customer-tools"),
                 src("Carlile Transportation, fuel surcharge history", "https://www.carlile.biz/fuel-surcharge-history/"),
                 src("Northern Air Cargo, rates", "https://www.nac.aero/rates/"),
                 src("Northern Air Cargo, fuel surcharge", "https://www.nac.aero/fuel-surcharge/"),
                 src("Everts Air Cargo, rates", "https://evertsair.com/cargo/rates"),
                 src("Alaska Air Cargo, rates", "https://public.alaskacargo.com/services/rates"),
                 src("USPS Notice 123 (Alaska Bypass Service)", "https://pe.usps.com/text/dmm300/Notice123.pdf"),
                 src("Port of Alaska, modernization program surcharge", "https://www.portofalaska.com/port-of-alaska-modernization-program/"),
                 src("Internet Archive Wayback Machine (past rate pages)", "https://web.archive.org/")],
        tile=tile({**FS, "series": "ocean:container", "prefix": "$"}, {**FS, "series": "ocean:container", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " y/y"}, unit="groceries trailer, Tacoma to Anchorage",
                  period="Rates in effect {date}", cadence="Weekly", source="TOTE, Port of Alaska")))

    P.append(airfare_page(G, tile))

    # ======================= PHYSICAL VOLUMES =======================
    G = "Micro · Physical volumes"
    pt = manual("port-tonnage")
    dk, phy, us = pt.get("dock", {}), pt.get("half_year", {}), pt.get("usace", {})
    d_y, d_t, d_f, d_c, d_b = (list(dk.get(k, [])) for k in ["years", "total", "fuel", "containers", "bulk"])
    # data/port.json (scripts/fetch_port.py) reads the port's own reports; it wins where it has a year
    p_pj = load("port")
    p_an = p_pj.get("annual")
    if p_an:
        p_R = p_an["rows"]
        p_col = lambda k, j: (p_R.get(k) or [0] * len(p_an["years"]))[j]
        p_by = {y: (d_t[i], d_f[i], d_c[i], d_b[i]) for i, y in enumerate(d_y)}
        for j, y in enumerate(p_an["years"]):
            p_by[y] = (p_an["total"][j], p_col("dock", j) + p_col("shore", j) + p_col("vessel", j), p_col("containers", j), p_col("bulk", j))
        d_y = sorted(p_by)
        d_t, d_f, d_c, d_b = ([p_by[y][i] for y in d_y] for i in range(4))
        dk = dict(dk, source=p_an.get("source", dk.get("source", "")))
    p_yt = p_pj.get("ytd")
    port_live = bool(p_an or p_yt)
    if p_yt and p_yt["as_of"] > "2026-06-30":
        p_mo = int(p_yt["as_of"][5:7])
        p_lab = {"dock": "Fuel, dockside", "shore": "Fuel, shoreside", "vessel": "Fuel, vessel fueling", "containers": "Containers & trailers",
               "bulk": "Cement / dry bulk", "freight": "Other freight", "vehicles": "Vehicles"}
        p_keep = slice(-4, None)
        phy = {"source": p_yt.get("source", ""), "years": p_yt["years"][p_keep], "label": "January" + ("" if p_mo == 1 else "–" + MONTHS_FULL[p_mo - 1]),
               "rows": [[p_lab[k], p_yt["rows"][k][p_keep]] for k in p_lab if k in p_yt["rows"] and max(p_yt["rows"][k][p_keep]) >= 100]}
    else:
        phy = dict(phy, label="January–June")
    M = lambda xs: [round(x / 1e6, 2) for x in xs]
    pchg = lambda xs: (xs[-1] / xs[-2] - 1) * 100 if len(xs) > 1 else None
    hy_rows = phy.get("rows", [])
    hy_tot = [sum(r[1][j] for r in hy_rows) for j in range(len(phy.get("years", [])))] if hy_rows else []
    hy_lab = f"{phy['label']} {phy['years'][-1]}" if phy.get("years") else ""
    p_rec = max(range(len(d_t)), key=lambda i: d_t[i]) if d_t else None
    hy_fmt = lambda v: [fnum(x) for x in v]
    sc = pt.get("surcharge_per_ton", {})
    P.append(dict(slug="port-tonnage", group=G, title="Port of Alaska tonnage", row="Physical volumes", status="live" if port_live else "static",
        lead="Most goods that reach Southcentral and Interior Alaska come through the Don Young Port of Alaska in Anchorage. Tonnage crossing its docks is a direct measure of how much the state is consuming and building.",
        stats=[stat("Total, " + (d_y[-1] if d_y else ""), f"Million short tons · {fnum(pchg(d_t), 1, suffix='%', sign=True)} from a year earlier", value=fnum(d_t[-1] / 1e6 if d_t else None, 2)),
               stat("Fuel, " + (d_y[-1] if d_y else ""), f"Million tons · {fnum(d_f[-1] / d_t[-1] * 100 if d_t else None, 0)}% of the total", value=fnum(d_f[-1] / 1e6 if d_f else None, 2)),
               stat("Containers and trailers, " + (d_y[-1] if d_y else ""), f"Million tons · {fnum(pchg(d_c), 1, suffix='%', sign=True)} from a year earlier", value=fnum(d_c[-1] / 1e6 if d_c else None, 2)),
               stat(hy_lab, f"Million tons · {fnum((hy_tot[-1] / hy_tot[-2] - 1) * 100 if len(hy_tot) > 1 else None, 1, suffix='%', sign=True)} from a year earlier", value=fnum(hy_tot[-1] / 1e6 if hy_tot else None, 2))],
        body=[section("Tonnage by year", "Short tons crossing the port's docks. Total tonnage fell from 4.4 million in 2008 to 3.4 million in 2013, then climbed" + (f" to a record {fnum(d_t[p_rec] / 1e6, 2)} million in {d_y[p_rec]}." if p_rec is not None else "."),
                      vbars("Total tonnage, million short tons", d_y, M(d_t), f"Source: {dk.get('source', '')}. Latest revision used for each year.", dec=2, show_values=True),
                      vbars("Fuel and containers, million short tons", d_y, [("Fuel", M(d_f)), ("Containers and trailers", M(d_c))],
                            "Fuel counts tanker and barge deliveries over the dock, pipeline transfers through the port's valve yard, and vessel fueling. Containers and trailers carry most groceries and consumer goods.", dec=2),
                      vbars("Cement and dry bulk, thousand short tons", d_y, [round(x / 1000) for x in d_b],
                            "Nearly all dry bulk here is cement, and most cement used in Alaska arrives through this port, so the series is a rough read on construction.", dec=0, show_values=True)),
              section(f"{phy['years'][-1] if phy.get('years') else ''} so far", f"{phy['label'].replace('–', ' through ')}, compared with the same months of earlier years.",
                      table(f"Tonnage by type, {phy['label']}", ["Commodity"] + phy.get("years", []) + ["vs. a year earlier"],
                            [[r[0]] + hy_fmt(r[1]) + [fnum((r[1][-1] / r[1][-2] - 1) * 100 if r[1][-2] else None, 1, suffix="%", sign=True)] for r in hy_rows]
                            + ([["Total"] + hy_fmt(hy_tot) + [fnum((hy_tot[-1] / hy_tot[-2] - 1) * 100, 1, suffix="%", sign=True)]] if hy_tot else []),
                            f"Short tons. Source: {phy.get('source', '')}.", right=tuple(range(1, len(phy.get('years', [])) + 2)))),
              section("The longer view", "The Army Corps of Engineers has counted waterborne freight at Anchorage for decades. Its count covers cargo moved by vessel in the harbor; the port's own dock count also includes fuel piped through its valve yard, so the two series aren't directly comparable.",
                      vbars("Waterborne freight at Anchorage (Army Corps), million short tons", us.get("years", []), [round(x / 1000, 2) for x in us.get("thousand_tons", [])],
                            f"Source: {us.get('source', '')}. Petroleum products were {fnum(us.get('petroleum_2001'))} thousand tons of the 2001 total.", dec=2)),
              section("Rebuilding the port", f"The Port of Alaska Modernization Program is a ${pt.get('program_cost_bn', '')} billion plan to replace the aging docks, paid for largely by a per-ton surcharge on cargo.",
                      bullets("Milestones", [
                          "2003–2013: a federally managed expansion raises about $439 million, then is abandoned when its dock design proves unsuitable.",
                          "2014: the city starts the current, scaled-back modernization program.",
                          "2022: the new petroleum and cement terminal opens.",
                          "March 2026: work starts on Cargo Terminal 1 ($977 million, due 2029).",
                          "July 2026: the federal government settles the expansion lawsuit for $191.3 million, which goes to construction."]),
                      bullets("What shippers pay", [
                          f"The modernization surcharge is ${sc.get('current', 0):.2f} per ton of cargo in 2026.",
                          f"It rises to ${sc.get('next', 0):.2f} per ton in January 2027."]))],
        notes=["Dock tonnage is in short tons (2,000 lb) as the port reports it. It counts weight, not value or container counts.",
               "\"Dockside\" fuel arrives by tanker or barge; \"shoreside\" fuel moves through the port's valve yard by pipeline. The split shifts sharply around 2015 after the North Pole refinery closed, so compare total fuel over long periods.",
               "The port revises recent years between reports; this page uses the latest figure for each year.",
               "Army Corps figures for 2002 onward are published in an online database that isn't yet loaded here."],
        sources=[src("Port of Alaska, ten-year tonnage reports", "https://www.portofalaska.com/business/ten-year-tonnage-summary/"),
                 src("Anchorage Port Commission meeting packets (year-to-date tonnage)", "https://www.portofalaska.com/about-us/port-commission/commission-meeting-minutes/"),
                 src("Municipality of Anchorage, port performance report (PVR), Q2 2026", "https://www.muni.org/Departments/Mayor/Documents/PVRs/2026%20PVRs/2026%20Q2%20PVRs/2026%202Q%20PVR%20Port%20for%20Web.pdf"),
                 src("Port of Alaska, ten-year tonnage reports", "https://www.portofalaska.com/business/ten-year-tonnage-summary/"),
                 src("Municipality of Anchorage, Port performance report Q2 2026", "https://www.muni.org/Departments/Mayor/Documents/PVRs/2026%20PVRs/2026%20Q2%20PVRs/2026%202Q%20PVR%20Port%20for%20Web.pdf"),
                 src("USACE, Waterborne Commerce of the United States 1995, Part 4", "https://rosap.ntl.bts.gov/view/dot/4655"),
                 src("USACE, Waterborne Commerce of the United States 1998, Part 4", "https://rosap.ntl.bts.gov/view/dot/42429/dot_42429_DS1.pdf"),
                 src("USACE, Waterborne Commerce of the United States 2001, Part 4", "https://rosap.ntl.bts.gov/view/dot/5467"),
                 src("PAMP Comprehensive Plan of Finance, Nov 2025", "https://modernization.portofalaska.com/wp-content/uploads/2026/02/PAMP_Comprehensive_Plan_of_Finance-First_Revision_Nov.2025.pdf"),
                 src("Port of Alaska, Modernization Program", "https://www.portofalaska.com/port-of-alaska-modernization-program/"),
                 src("Alaska Business, Feds settle Port of Alaska lawsuit for $191.3M", "https://www.akbizmag.com/industry/government/feds-settle-port-of-alaska-lawsuit-for-191-3m/"),
                 src("Alaska's News Source, Cargo Terminal 1 construction begins", "https://www.alaskasnewssource.com/2026/06/30/construction-begins-new-cargo-terminal-don-young-port-alaska/")],
        tile=tile(value=fnum(d_t[-1] / 1e6, 2, suffix="M") if d_t else "—", change=f"{fnum(pchg(d_t), 1, suffix='%', sign=True)} y/y" if d_t else "",
                  unit="short tons",
                  period=f"Jan–Dec {d_y[-1]}" if d_y else "No data yet", cadence="Yearly", source="Port of Alaska")))

    # ANC air cargo: hand-kept figures in data/manual/air-cargo.json; Alaska air
    # transportation jobs live from FRED (data/air-cargo.json).
    ac = manual("air-cargo")
    ton, hy, lw = ac.get("tonnage", {}), ac.get("half_year", {}), ac.get("landed_weight", {})
    ust, wt, ld = ac.get("us_top", {}), ac.get("world_top", {}), ac.get("landings", {})
    # Monthly cargo landings and landed weight at ANC and FAI, live from the AIAS dashboard
    am_ = load("aias-cargo")
    ops12 = am_.get("operators_12m", {})
    wb, nb, fl, jb, tr = (ac.get(k, {}) for k in ["carriers_widebody_2024", "carriers_narrowbody_2024", "flows_2021", "jobs_2021", "air_trade_2023"])
    t_y, t_v, t_r = ton.get("years", []), ton.get("values", []), ton.get("world_rank", [])
    h_p, h_a, h_f = hy.get("periods", []), hy.get("anc", []), hy.get("fai", [])
    h2 = hy.get("second_half", {})
    l_y, l_v = lw.get("years", []), lw.get("values", [])
    jf = ac.get("jet_fuel", {})
    jf_a, jf_n = jf.get("alaska", {}), jf.get("anc", {})
    pct = lambda a, b: (a / b - 1) * 100 if a and b else None
    h_chg = pct(h_a[-1], h_a[0]) if len(h_a) == 2 else None
    # Asia-to-U.S. air freight prices (BLS via FRED) against ANC tonnage, by calendar year
    acl = load("air-cargo").get("series", {}).get("IC1312", {})
    px = {}
    for d_, v_ in zip(acl.get("dates", []), acl.get("values", [])):
        if v_ is not None:
            px.setdefault(d_[:4], []).append(v_)
    px = {y: sum(v) / len(v) for y, v in px.items() if len(v) == 12}
    tn = dict(zip(t_y, t_v))
    cmp_rows = [[y, fnum(pct(tn[y], tn[str(int(y) - 1)]), 1, suffix="%", sign=True), fnum(pct(px[y], px[str(int(y) - 1)]), 1, suffix="%", sign=True)]
                for y in t_y if y in px and str(int(y) - 1) in px and str(int(y) - 1) in tn]
    jobs_spec = {"file": "air-cargo", "series": "SMU02000004348100001", "scale": 1000, "dec": 0}
    two = lambda *b: '<div class="two">' + "".join(x for x in b if x) + "</div>"
    P.append(dict(slug="air-cargo", group=G, title="ANC air cargo", row="Physical volumes", status="partial",
        lead="Anchorage sits on the great-circle route between Asia and North America, within about nine and a half hours' flying of 90% of the industrialized world, and most trans-Pacific freighters stop there to refuel. That makes Ted Stevens Anchorage International the busiest cargo airport in the United States and the third busiest in the world, though most of the freight is only passing through.",
        stats=[stat("Cargo handled, " + (t_y[-1] if t_y else ""), f"Million metric tons · #{t_r[-1] if t_r else '—'} in the world (ACI, preliminary)", value=fnum(t_v[-1] if t_v else None, 2)),
               stat("First half of " + (h_p[-1][-4:] if h_p else ""), f"Million metric tons · {fnum(h_chg, 1, suffix='%', sign=True)} from a year earlier", value=fnum(h_a[-1] / 1e6 if h_a else None, 2)),
               stat("All-cargo landed weight, " + (l_y[-1] if l_y else ""), f"Billion pounds · #1 in the U.S. (FAA) · {fnum(pct(l_v[-1], l_v[-2]) if len(l_v) > 1 else None, 1, suffix='%', sign=True)}", value=fnum(l_v[-1] if l_v else None, 1)),
               stat("Air transportation jobs, {date}", "Alaska, all airlines, passenger and cargo", jobs_spec),
               (stat("Cargo landings at ANC, {date}", "All-cargo flights in the month (AIAS)", {"file": "aias-cargo", "series": "ANC_landings", "dec": 0}) if am_ else
                stat("vs. a year earlier", "Air transportation jobs, same month", {"file": "air-cargo", "series": "SMU02000004348100001", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True})),
               stat("Jobs tied to cargo airlines", "Incl. FedEx and UPS, with spinoff jobs · 2021", value=fnum(jb.get("cargo_jobs")))],
        body=[section("Cargo handled each year", "Freight and mail loaded, unloaded or passing through ANC, in millions of metric tons. Anchorage counts transit freight that never leaves the plane during a refueling stop, which most airports don't.",
                      vbars(ton.get("label", "Cargo handled at ANC"), t_y, t_v,
                            f"{ton.get('as_of', '')}. Source: {ton.get('source', '')}. World rank in {t_y[-1] if t_y else ''}: #{t_r[-1] if t_r else ''}. Next: {ton.get('next_update', '')}.", dec=2, show_values=True),
                      vbars(lw.get("label", "All-cargo landed weight"), l_y, l_v,
                            f"Source: {lw.get('source', '')}. ANC ranked #1 in the U.S. through 2007, #2 behind Memphis from 2008 to 2020, and #1 again since 2021.", dec=1, show_values=True),
                      table("This year and last: cargo tonnage by half-year", ["Period", "ANC, metric tons", "Change"],
                                [[h2.get("periods", ["", ""])[0], fnum(h2.get("anc", [None])[0]), ""],
                                 [h2.get("periods", ["", ""])[-1], fnum(h2.get("anc", [None])[-1]), fnum(pct(h2.get("anc", [0, 0])[-1], h2.get("anc", [0, 0])[0]), 1, suffix="%", sign=True)],
                                 [h_p[0] if h_p else "", fnum(h_a[0] if h_a else None), ""],
                                 [h_p[-1] if h_p else "", fnum(h_a[-1] if h_a else None), fnum(h_chg, 1, suffix="%", sign=True)]] if h_a and h2 else [],
                                f"Source: {hy.get('source', '')}; {h2.get('source', '')}. Fairbanks, ANC's backup airport, handled {fnum(h_f[-1] if h_f else None)} metric tons in {h_p[-1] if h_p else ''}, up from {fnum(h_f[0] if h_f else None)}.", right=(1, 2))),
              section("How ANC compares", "Two ways to rank cargo airports: tons of freight and mail handled (ACI, worldwide) and the landed weight of cargo planes (FAA, U.S. only).",
                      two(hbar(wt.get("label", "World's busiest cargo airports"), [tuple(r) for r in wt.get("rows", [])],
                               f"Source: {wt.get('source', '')}.", dec=2, highlight="Anchorage", lw=150),
                          hbar(ust.get("label", "Top U.S. all-cargo airports"), [tuple(r) for r in ust.get("rows", [])],
                               f"Source: {ust.get('source', '')}. Next: {ust.get('next_update', '')}.", dec=2, highlight="Anchorage", lw=150))),
              section("The flights", "Cargo planes now make up most landings at ANC. The big international freighters are mostly Boeing 747s and 777s; a fleet of smaller planes carries freight on to the rest of Alaska.",
                      vbars("Aircraft landings at ANC, cargo and passenger", ld.get("years", []), [("Cargo", ld.get("cargo", [])), ("Passenger", ld.get("passenger", []))],
                            f"In 2021: {fnum((ld.get('cargo') or [None])[-1])} cargo and {fnum((ld.get('passenger') or [None])[-1])} passenger landings. Source: {ld.get('source', '')}. In fiscal 2026 the airport reported more than 55,000 cargo landings, about 138 wide-body cargo landings a day."),
                      two(hbar(wb.get("label", "Wide-body freighter landings by carrier"), [tuple(r) for r in wb.get("rows", [])],
                               f"Source: {wb.get('source', '')}.", suffix="%", lw=150),
                          hbar(nb.get("label", "Narrow-body freighter landings by carrier"), [tuple(r) for r in nb.get("rows", [])],
                               f"Source: {nb.get('source', '')}. These planes carry freight between Anchorage, Seattle and rural Alaska.", suffix="%", lw=190)),
                      (two(chart("All-cargo landings at ANC, monthly", "bars", [{"file": "aias-cargo", "id": "ANC_landings", "label": "ANC"}],
                                 "Every cargo flight that landed, international and in-state. Latest: {date}. Source: Alaska International Airport System, Monthly Air Service Dashboard.", dec=0),
                           chart("Cargo landings at ANC, change from a year earlier", "line", [{"file": "aias-cargo", "id": "ANC_landings", "label": "Landings", "transform": "yoy_pct"},
                                                                                              {"file": "aias-cargo", "id": "ANC_landed_weight", "label": "Landed weight", "transform": "yoy_pct"}],
                                 "Percent change from the same month a year earlier. Latest: {date}. Source: AIAS Monthly Air Service Dashboard.", dec=0, suffix="%", zero=True))
                       + hbar(ops12.get("label", "Cargo operators at ANC"), [tuple(r) for r in ops12.get("rows", [])],
                              f"{ops12.get('from', '')[:7]} to {ops12.get('through', '')[:7]}, share of all-cargo landed weight. Source: AIAS Monthly Air Service Dashboard; updated monthly.", dec=1, suffix="%", lw=190)
                       if am_ else "")),
              section("Jet fuel", "Most cargo planes crossing the Pacific stop in Anchorage for one reason: to refuel. A full 747 freighter can't fly from Asia to the eastern U.S. with a full load of cargo, so it lands at ANC halfway, fills up, and keeps going. That makes jet fuel the clearest measure of ANC's cargo business. More fuel pumped means more planes choosing to stop here.",
                      vbars(jf.get("label", "Jet fuel"), jf_a.get("years", []) + jf_n.get("years", []), jf_a.get("values", []) + jf_n.get("values", []),
                            f"Blue: {jf_a.get('source', '')} Orange: {jf_n.get('source', '')}. The two series measure different things (all of Alaska by calendar year, ANC alone by fiscal year), so the step from 2020 to fiscal 2023 isn't a like-for-like change. The state hasn't published ANC's own totals for earlier years; a 2020 fuel study for the Port of Alaska put ANC at a little over 15 million barrels (about 630 million gallons) in 2019.",
                            dec=0, show_values=True, bar_colors=[BLUE] * len(jf_a.get("values", [])) + [ORANGE] * len(jf_n.get("values", [])),
                            legend_items=[("Sold in Alaska, calendar year (EIA)", BLUE), ("Pumped at ANC, fiscal year (state)", ORANGE)]) if jf else ""),
              section("Freight prices across the Pacific", "What shippers pay to fly goods from Asia to the U.S. ANC's business depends on that trade, though tonnage and prices don't always move together: in 2020 and 2021 rates soared as passenger planes stopped flying and freighters picked up the slack, many of them through Anchorage.",
                      chart("Air freight prices, Asia to the U.S., change from a year earlier", "line", [{"file": "air-cargo", "id": "IC1312", "label": "Asia to U.S.", "transform": "yoy_pct"}],
                            "BLS inbound air freight price index for Asia, U.S. and foreign carriers. Monthly. Latest: {date}. Source: BLS via FRED, IC1312.", dec=1, suffix="%", zero=False, **{"from": "2016-01-01"}),
                      table("ANC cargo and Asia-to-U.S. air freight prices, change from the year before", ["Year", "ANC cargo tonnage", "Air freight prices (annual average)"],
                            cmp_rows, "Tonnage: ACI via the airport. Prices: BLS inbound air freight price index for Asia.", right=(1, 2)) if cmp_rows else ""),
              section("Jobs", "Payroll jobs at airlines in Alaska, live from the Bureau of Labor Statistics. This counts passenger and cargo airlines alike; ground handling, fueling and freight forwarding are counted in other industries.",
                      chart("Air transportation jobs, Alaska", "line", [{"file": "air-cargo", "id": "SMU02000004348100001", "label": "Air transportation", "scale": 1000}],
                            "Monthly, not seasonally adjusted. Latest: {date}. Source: BLS via FRED, SMU02000004348100001.", **{"from": "2005-01-01"})),
              section("What's changing", "",
                      bullets("Trade rules", [
                          "The U.S. ended the $800 duty-free allowance for small parcels: for China in May 2025, for everyone that August.",
                          "Cross-border e-commerce by air dropped, and NorthLink Aviation's planned e-commerce hub at ANC stalled.",
                          "ANC's tonnage kept growing as general freight and electronics filled the gap.",
                          "FedEx cut Anchorage landings about 12% in early 2025; Kalitta, China Airlines and EVA Air added flights."]),
                      bullets("Jet fuel", [
                          "More than 70% of ANC's jet fuel arrives by tanker from Asian refineries.",
                          "March 2026: with the Strait of Hormuz disrupted and China limiting fuel exports, international cargo landings fell 8%, the first real drop in over a year.",
                          "By August, landings were back 5% above a year earlier."]),
                      bullets("Room to park", [
                          "Wide-body parking is tight: in heavy snow, carriers without reserved spots divert.",
                          "Private projects planned: NorthLink's 120-acre South Airpark campus (up to 11 hardstands), Alaska Cold Cargo Storage on the North Airpark, and six hardstands from Alaska Airport Partners on the West Airpark.",
                          "The state lists $126 million for nine more airport-run hardstands."]),
                      bullets("Fairbanks as the backup", [
                          "Fairbanks, about 260 miles north, is ANC's main diversion airport.",
                          f"Its cargo nearly tripled in the first half of 2026, from {fnum(h_f[0] if h_f else None)} to {fnum(h_f[-1] if h_f else None)} metric tons, during storms and summer construction at ANC."]))],
        notes=["Tonnage counts freight and mail loaded, unloaded or in transit. Anchorage is the only top-10 airport whose count includes transit freight that stays aboard; in 2021 that was about 46% of its total, so ANC's world rank overstates how much freight is handled on the ground.",
               "Landed weight is the certificated maximum landing weight of the all-cargo aircraft that land, summed over the year. It measures flights, not freight, and is what the FAA uses to share out cargo grants to airports.",
               "ACI revises earlier years; the series here uses each year's figure as published with that year's ranking. The 2014 figure is from Air Cargo World. 2025 is preliminary.",
               "The 2021 economic impact study gives two figures for Anchorage's share of Asia-to-U.S. air cargo: 51% in its summary and 63% in its tables. The page uses the table figure.",
               "Monthly landings and landed weight are the state's own counts from the AIAS Monthly Air Service Dashboard, which runs about two to three months behind and is checked weekly. Annual figures (FAA landed weight, ACI tonnage, AIAS half-year tonnage) are checked on a schedule that follows each release and update automatically."],
        sources=[src(f"ACI World, {t_y[-1] if t_y else ''} airport rankings (via Wikipedia's list of busiest cargo airports)", "https://en.wikipedia.org/wiki/List_of_busiest_airports_by_cargo_traffic"),
                 src(f"FAA, all-cargo airports by landed weight ({ust.get('as_of', '')})", ust.get("url") or "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/ARP-CY2025-all-cargo-airports.pdf"),
                 src("Alaska International Airport System, Monthly Air Service Dashboard", "https://dot.alaska.gov/aias/dashboard/"),
                 src("FAA, all-cargo data, previous years", "https://www.faa.gov/airports/planning_capacity/passenger_allcargo_stats/passenger/previous_years"),
                 src(hy.get("source", "Alaska International Airport System, Development Report"), hy.get("url") or "https://dot.alaska.gov/aias/assets/2026-AIAS-Development-Report-Q1Q2.pdf"),
                 src("Alaska International Airport System, Biannual Report, Q3–Q4 2025", "https://dot.alaska.gov/aias/assets/AIAS-Biannual-Report-Q3-Q4-2025.pdf"),
                 src("Alaska International Airport System, Overview of ANC Air Cargo Activity 2016–2024", "https://dot.alaska.gov/aias/assets/Overview-of-ANC-Air-Cargo-Activity-2016-2024.pdf"),
                 src("McKinley Research Group for AEDC, ANC Economic Impact Study (2023)", "https://dot.alaska.gov/aias/assets/AEDC-ANC-Economic-Impact-Report.pdf"),
                 src("Ted Stevens Anchorage International Airport, facts", "https://dot.alaska.gov/anc/passengers-facts.shtml"),
                 src("EIA, Alaska kerosene-type jet fuel prime supplier sales (C500050021)", "https://www.eia.gov/dnav/pet/hist/LeafHandler.ashx?n=PET&s=C500050021&f=A"),
                 src("Alaska DOT&PF, Sustainable Aviation Fuel (ANC jet fuel uplift)", "https://dot.alaska.gov/comm/saf/"),
                 src("FHWA, Freight Facts and Figures 2010, Table 3-10 (landed weight 2000–2008)", "https://ops.fhwa.dot.gov/freight/freight_analysis/nat_freight_stats/docs/10factsfigures/table3_10hist.htm"),
                 src("FHWA, Freight Facts and Figures 2013, Table 3-7 (landed weight 2009–2012)", "https://ops.fhwa.dot.gov/freight/freight_analysis/nat_freight_stats/docs/13factsfigures/table3_07.htm"),
                 src("FRED, Air transportation jobs in Alaska (SMU02000004348100001)", "https://fred.stlouisfed.org/series/SMU02000004348100001"),
                 src("BLS via FRED, Inbound air freight price index, Asia (IC1312)", "https://fred.stlouisfed.org/series/IC1312"),
                 src("McDowell Group for the Port of Alaska, Fuel Forecast (Nov 2020)", "https://www.portofalaska.com/wp-content/uploads/Alaska-PoA_Fuel_Forecast_Nov2020.pdf"),
                 src("STAT Times, Freighter landings rise 5% at ANC in August (Sep 2026)", "https://www.stattimes.com/aviation/freighter-landings-rise-5-at-anc-in-august-1360616"),
                 src("The Loadstar, Atlas Air trims Anchorage operations as Fairbanks emerges as fallback", "https://theloadstar.com/atlas-air-trims-anchorage-operations-as-fairbanks-emerges-as-fallback/"),
                 src("The Loadstar, Ecommerce hopes for Anchorage tied in red tape, but airport traffic grows", "https://theloadstar.com/ecommerce-hopes-for-anchorage-tied-in-red-tape-but-airport-traffic-grows/")],
        tile=tile(value=fnum(h_a[-1] / 1e6, 2, suffix="M") if h_a else "—", change=f"{fnum(h_chg, 1, suffix='%', sign=True)} y/y" if h_chg is not None else "",
                  unit="metric tons",
                  period=h_p[-1] if h_p else "No data yet", cadence="Twice a year", source="Alaska airports (AIAS)", track=["anccargo"])))

    P.append(railroad_page(G, tile))

    P.append(amhs_page(G, tile))

    P.append(oil_page(G, tile))
    P.append(disruption_page(G, tile))

    # ======================= BUSINESS DYNAMISM =======================
    G = "Micro · Business dynamism"
    P.append(dict(slug="business-applications", group=G, title="Business applications", row="Business dynamism", status="live", front=False,
        lead="Applications for a federal employer ID number with signs of a real business, from the Census Bureau. They are an early, monthly signal of entrepreneurship: intent to start, not openings or jobs.",
        stats=[stat("Applications, {date}", "Not seasonally adjusted", {"file": "business-formation", "series": "BABATOTALNSAAK"}),
               stat("Year to date, {year}", "Through {date}", {"file": "business-formation", "series": "BABATOTALNSAAK", "calc": "ytd_sum"}),
               stat("vs. same months last year", "Alaska", {"file": "business-formation", "series": "BABATOTALNSAAK", "calc": "ytd_yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("U.S., same comparison", "Year to date", {"file": "business-formation", "series": "BABATOTALNSAUS", "calc": "ytd_yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Likely employers, {date}", "High-propensity share of applications", {"file": "business-formation", "series": "BAHBATOTALNSAAK", "calc": "ratio", "over": {"file": "business-formation", "series": "BABATOTALNSAAK"}, "scale": 100, "dec": 1, "suffix": "%"})],
        body=[section("Applications by year", "Sum of monthly applications.",
                      chart("Business applications, Alaska", "bars", [{"file": "business-formation", "id": "BABATOTALNSAAK", "label": "Alaska"}],
                            "Faded bar: year to date through {date}. Source: Census Business Formation Statistics via FRED.", agg="sum", **{"from": "2018-01-01"})),
              section("Month by month", "Not seasonally adjusted, so compare the same month across years.",
                      chart("Monthly applications", "line", [{"file": "business-formation", "id": "BABATOTALNSAAK", "label": "All applications"}, {"file": "business-formation", "id": "BAHBATOTALNSAAK", "label": "Likely employers"}],
                            "Latest: {date}.", **{"from": "2022-01-01"}))],
        notes=["An application is a filing for an employer ID number. It is not an LLC registration, an opening, or a job.",
               "High-propensity applications are those Census flags as likely to hire, for example because they list a planned wage date."],
        sources=[src("Census Bureau, Business Formation Statistics", "https://www.census.gov/econ/bfs/index.html"),
                 src("FRED, BABATOTALNSAAK", "https://fred.stlouisfed.org/series/BABATOTALNSAAK")],
        tile=tile({"file": "business-formation", "series": "BABATOTALNSAAK", "calc": "ytd_sum"}, {"file": "business-formation", "series": "BABATOTALNSAAK", "calc": "ytd_yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " YTD"}, unit="applications, year to date")))

    oc = m_bf.get("openings_closings", {})
    q, op_, cl_ = oc.get("quarters", []), oc.get("jobs_gained_openings", []), oc.get("jobs_lost_closings", [])
    bed_chart = vbars("Jobs at opening and closing establishments", q, [("Gained at openings", op_), ("Lost at closings", cl_)],
                      f"Seasonally adjusted. Latest: {oc.get('as_of', '')}. Source: {oc.get('source', '')}.") if q else ""
    # ---- Firm entry rate: Census Business Dynamics Statistics (data/firm-dynamics.json)
    fd = load("firm-dynamics")
    fds = fd.get("series") or {}
    FD = "firm-dynamics"

    def fser(sid):
        s = fds.get(sid) or {}
        return dict(zip((d[:4] for d in s.get("dates", [])), s.get("values", [])))

    ak_e, us_e = fser("FIRM_ENTRY_RATE-AK"), fser("FIRM_ENTRY_RATE-US")
    yrs = sorted(set(ak_e) & set(us_e))
    ly = yrs[-1] if yrs else None
    vint = (fds.get("FIRM_ENTRY_RATE-AK") or {}).get("vintage")

    # Decade averages, Alaska vs U.S. (the current decade is labeled with the years it covers so far)
    dec_rows = []
    for d0 in range(1980, 2030, 10):
        ys = [y for y in yrs if d0 <= int(y) < d0 + 10]
        if not ys:
            continue
        a, u = sum(ak_e[y] for y in ys) / len(ys), sum(us_e[y] for y in ys) / len(ys)
        lab = f"{d0}s" if len(ys) == 10 else f"{ys[0]}–{ys[-1]}"
        dec_rows.append((lab, f"{a:.1f}%", f"{u:.1f}%", fnum(a - u, 1, sign=True) + " pts"))

    # Years Alaska ran above the U.S.
    above = [y for y in yrs if ak_e[y] > us_e[y]]

    # Establishment entry by industry, latest year
    SECTORS = [("11", "Agriculture, forestry, fishing"), ("21", "Mining, oil and gas"), ("22", "Utilities"), ("23", "Construction"),
               ("31-33", "Manufacturing"), ("42", "Wholesale trade"), ("44-45", "Retail trade"), ("48-49", "Transportation and warehousing"),
               ("51", "Information"), ("52", "Finance and insurance"), ("53", "Real estate"), ("54", "Professional services"),
               ("56", "Administrative and support"), ("61", "Education"), ("62", "Health care and social assistance"),
               ("71", "Arts and recreation"), ("72", "Accommodation and food"), ("81", "Other services")]
    sec_rows, sec_bars = [], []
    sec_year = None
    for code, name in SECTORS:
        a, u, n = fser(f"SEC{code}:ESTAB_ENTRY_RATE-AK"), fser(f"SEC{code}:ESTAB_ENTRY_RATE-US"), fser(f"SEC{code}:ESTABS-AK")
        if not a:
            continue
        y = max(a)
        sec_year = max(sec_year or y, y)
    for code, name in SECTORS:
        a, u, n = fser(f"SEC{code}:ESTAB_ENTRY_RATE-AK"), fser(f"SEC{code}:ESTAB_ENTRY_RATE-US"), fser(f"SEC{code}:ESTABS-AK")
        if sec_year not in a:
            continue
        # five-year average smooths the year-to-year noise in small Alaska industries
        last5 = [str(int(sec_year) - k) for k in range(5)]
        a5 = [a[y] for y in last5 if y in a]
        u5 = [u[y] for y in last5 if y in u]
        avg_a = sum(a5) / len(a5) if len(a5) == 5 else None
        avg_u = sum(u5) / len(u5) if len(u5) == 5 else None
        sec_rows.append((name, fnum(n.get(sec_year)), f"{a[sec_year]:.1f}%", f"{u[sec_year]:.1f}%" if sec_year in u else "—",
                         f"{avg_a:.1f}%" if avg_a is not None else "—", f"{avg_u:.1f}%" if avg_u is not None else "—",
                         fnum(avg_a - avg_u, 1, sign=True) if avg_a is not None and avg_u is not None else "—", avg_a or 0))
        if avg_a is not None and avg_u is not None:
            sec_bars.append((name, avg_a - avg_u))
    sec_rows.sort(key=lambda r: -r[-1])
    sec_rows = [r[:-1] for r in sec_rows]
    sec_bars.sort(key=lambda r: -r[1])
    s5 = f"{int(sec_year) - 4}–{sec_year}" if sec_year else ""

    E_AK = {"file": FD, "series": "FIRM_ENTRY_RATE-AK", "dec": 1, "suffix": "%"}
    P.append(dict(slug="firm-entry", group=G, title="Firm entry rate", row="Business dynamism", status="live" if ly else "partial",
        lead="The share of Alaska's employer businesses that are brand new: firms in their first year with paid employees, as a percentage of all employer firms. A steady flow of new firms is one of the main ways an economy finds new products, raises productivity and creates jobs. The measure comes from the Census Bureau's Business Dynamics Statistics, which covers every employer in the country back to 1978 but is published with a lag of about two years.",
        stats=[stat("Firm entry rate, {year}", "Alaska, share of employer firms that are new", E_AK),
               stat("U.S., {year}", "Same measure, nationwide", {"file": FD, "series": "FIRM_ENTRY_RATE-US", "dec": 1, "suffix": "%"}),
               stat("Alaska vs. U.S.", "Percentage points, {year}", {"file": FD, "series": "FIRM_ENTRY_RATE-AK", "calc": "diff_vs", "over": {"file": FD, "series": "FIRM_ENTRY_RATE-US"}, "dec": 1, "sign": True, "suffix": " pts"}),
               stat("Change from a year earlier", "Alaska, percentage points", {"file": FD, "series": "FIRM_ENTRY_RATE-AK", "calc": "yoy_diff", "dec": 1, "sign": True, "suffix": " pts"}),
               stat("New employer firms, {year}", "Alaska, in their first year", {"file": FD, "series": "STARTUPS-AK"}),
               stat("Employer firms, {year}", "Alaska, all ages", {"file": FD, "series": "FIRMS-AK"})],
        body=[section("The long view", "In 1978 about one U.S. employer firm in seven was new. In Alaska, in the pipeline and early oil-revenue years, it was one in five. Alaska's rate fell to about the national rate after the 1986 oil-price crash, slipped below it around 2000, and has been roughly a point below since. Both have drifted down over the whole period.",
                      chart("Firm entry rate, Alaska and U.S.", "line", [{"file": FD, "id": "FIRM_ENTRY_RATE-AK", "label": "Alaska"}, {"file": FD, "id": "FIRM_ENTRY_RATE-US", "label": "U.S."}],
                            "New employer firms (age 0) as a share of all employer firms, percent. Each year is measured in March. Latest: {date}.", suffix="%", dec=0),
                      table("Average firm entry rate by decade", ["Period", "Alaska", "U.S.", "Alaska vs. U.S."], dec_rows,
                            f"Simple averages of annual rates. Alaska's rate was above the U.S. rate in {len(above)} of {len(yrs)} years from {yrs[0]} to {ly}." if yrs else "", right=(1, 2, 3)) if dec_rows else ""),
              section("New firms and the jobs they bring", "The count of new firms moves with the size of the economy; the share of jobs at those firms shows how much hiring they account for in their first year.",
                      '<div class="two">' +
                      chart("New employer firms, Alaska", "bars", [{"file": FD, "id": "STARTUPS-AK", "label": "Alaska"}], "Firms in their first year with paid employees. Latest: {date}.", **{"from": "2000-01-01"}) +
                      chart("Jobs at new firms, share of all jobs", "line", [{"file": FD, "id": "STARTUP_EMP_SHARE-AK", "label": "Alaska"}, {"file": FD, "id": "STARTUP_EMP_SHARE-US", "label": "U.S."}],
                            "Employment at age-0 firms as a percentage of total employment, March. Gaps are years the Census Bureau withheld Alaska's figure. Latest: {date}.", suffix="%", dec=1) +
                      "</div>"),
              section("By industry", f"Firm age isn't published by industry for individual states, so this compares the establishment entry rate: new business locations as a share of all locations. Small Alaska industries bounce around from year to year, so the comparison uses the {s5} average." if sec_year else "",
                      hbar(f"Alaska's establishment entry rate minus the U.S. rate, {s5} average", sec_bars, "Percentage points. Positive bars are industries where new locations open more often in Alaska than nationally.", dec=1, suffix=" pts", lw=250) if sec_bars else "",
                      table(f"Establishment entry rate by industry, {sec_year}", ["Industry", "Alaska locations", f"Alaska {sec_year}", f"U.S. {sec_year}", f"Alaska {s5} avg", f"U.S. {s5} avg", "Gap (pts)"], sec_rows,
                            "Sorted by Alaska's five-year average. Establishments are individual business locations; a new store opened by an existing chain counts as a new establishment but not as a new firm.", right=(1, 2, 3, 4, 5, 6)) if sec_rows else ""),
              section("A quicker read: openings and closings", f"Business Dynamics Statistics run about two years behind. The BLS Business Employment Dynamics series counts jobs at establishments that opened or closed each quarter, through {q[-1] if q else 'recent quarters'}.", bed_chart),
              section("Related measures", "",
                      chart("Establishment entry rate, Alaska and U.S.", "line", [{"file": FD, "id": "ESTAB_ENTRY_RATE-AK", "label": "Alaska"}, {"file": FD, "id": "ESTAB_ENTRY_RATE-US", "label": "U.S."}],
                            "New establishments as a share of the average number of establishments in the current and prior year, percent. Includes new locations of existing firms. Latest: {date}.", suffix="%", dec=0),
                      text("Three ways to count new businesses", [
                          "Business applications (Census Business Formation Statistics) count filings for an employer ID number. They are monthly and current, but many applications never become businesses with employees.",
                          "The firm entry rate on this page counts businesses that actually started paying employees. It is the most complete measure, covering every employer, but it is annual and about two years old.",
                          "Business Employment Dynamics (BLS) counts jobs at establishments that opened or closed, quarterly, with a lag of about seven months. It counts locations, not firms."]))],
        notes=["A firm is a business and all the locations it owns. A firm is age 0 in the year it first reports paid employees, measured in March. Firms with no employees (sole proprietors, most gig work) are not counted.",
               "Entry rate = age-0 firms ÷ all employer firms in the same year, the standard Census startup-rate definition. The U.S. figures use the national table; Census notes that firm counts summed across states can run slightly higher than the national total, because a firm operating in several states is counted once in each.",
               f"Figures are from the {vint} vintage of the Business Dynamics Statistics. Each new vintage can revise earlier years." if vint else "Each new vintage of the Business Dynamics Statistics can revise earlier years.",
               "The data refresh reads the Census Bureau's published CSV tables, checks for a new vintage on every run, and needs no API key.",
               "Alaska has about 15,000 employer firms, so 150 more or fewer new firms moves the rate by a full percentage point. Read single-year changes with care."],
        sources=[src("Census Bureau, Business Dynamics Statistics", "https://www.census.gov/programs-surveys/bds.html"),
                 src("Census Bureau, BDS data tables (CSV)", "https://www.census.gov/data/datasets/time-series/econ/bds/bds-datasets.html"),
                 src("BLS, Business Employment Dynamics", "https://www.bls.gov/bdm/")],
        tile=tile(E_AK, {"file": FD, "series": "FIRM_ENTRY_RATE-AK", "calc": "diff_vs", "over": {"file": FD, "series": "FIRM_ENTRY_RATE-US"}, "dec": 1, "sign": True, "after": " pts vs. U.S."}, unit="% of employer firms",
                  period="Mar {prev_year}–Mar {year}", cadence="Yearly", source="Census BDS") if ly else
             tile(value=fnum(op_[-1]) if op_ else None, change="", unit="jobs gained at openings",
                  period=q[-1] if q else "No data yet", cadence="Quarterly", source="BLS BED")))

    # ---- New business licenses: Alaska DCCED annual reports (hand-kept 'annual') and the CBPL license
    # database download (monthly counts, snapshot, lines of business; scripts/fetch_business_licenses.py)
    m_bl = load("business-licenses") or manual("business-licenses")
    bl_mo, bl_snap = m_bl.get("monthly") or {}, m_bl.get("snapshot") or {}
    bl_mk = sorted(bl_mo)
    bl_mlab = [Date(int(k[:4]), int(k[5:]), 1).strftime("%b") for k in bl_mk]
    bl_mval = [bl_mo[k]["new"] for k in bl_mk]
    bl_late = [bool(bl_mo[k].get("late")) for k in bl_mk]
    bl_sd = Date.fromisoformat(bl_snap["date"]) if bl_snap.get("date") else None
    if bl_sd and bl_snap.get("month_to_date"):
        bl_mlab.append(bl_sd.strftime("%b"))
        bl_mval.append(bl_snap["month_to_date"])
        bl_late.append(False)
    bl_sd_txt = f"{bl_sd.strftime('%B')} {bl_sd.day}, {bl_sd.year}" if bl_sd else ""
    bla = m_bl.get("annual", {})
    bl_fy, bl_new, bl_ren, bl_act = bla.get("fy", []), bla.get("new", []), bla.get("renewed", []), bla.get("active", [])
    waive = set(m_bl.get("fee_waiver_years", []))
    if bl_fy and bl_new:
        b_fy, b_v = bl_fy[-1], bl_new[-1]
        b_prev = bl_new[-2] if len(bl_new) > 1 else None
        b_chg = (b_v / b_prev - 1) * 100 if b_prev else None
        pre = [v for f, v in zip(bl_fy, bl_new) if f in ("FY2017", "FY2018", "FY2019")]
        pre_avg = sum(pre) / len(pre) if pre else None
        b_share = b_v / bl_act[-1] * 100 if bl_act and bl_act[-1] else None
        fy_span = f"July {int(b_fy[2:]) - 1}–June {b_fy[2:]}"
    else:
        b_fy = b_v = b_prev = b_chg = pre_avg = b_share = None
        fy_span = ""
    lob = m_bl.get("lines_of_business", {})
    P.append(dict(slug="business-licenses", group=G, title="New business licenses", row="Business dynamism", status="partial" if bl_mo else "static",
        lead="Alaska requires a state business license for almost any business activity in the state, from a sole proprietor to a national chain. New licenses are an Alaska-only count of people and companies setting up to do business here. They're broader and much more current than the firm entry rate, which counts only businesses with paid employees and runs about two years behind.",
        stats=[stat(f"New business licenses, {b_fy}", f"State fiscal year, {fy_span}", value=fnum(b_v) if b_v else "—"),
               stat(f"Change from {bl_fy[-2] if len(bl_fy) > 1 else 'prior year'}", "New licenses", value=fnum(b_chg, 1, suffix="%", sign=True) if b_chg is not None else "—"),
               stat("vs. FY2017–FY2019 average", "Before the pandemic and the fee waiver", value=fnum((b_v / pre_avg - 1) * 100, 0, suffix="%", sign=True) if pre_avg and b_v else "—"),
               *([stat(f"New licenses, {bl_snap.get('fy')} so far", f"July 1 to {bl_sd_txt}, from the license database", value=fnum(bl_snap.get("fy_new_to_date"))),
                  stat("Active business licenses now", f"As of {bl_sd_txt} · {fnum(bl_snap.get('active_ak'))} with an Alaska address", value=fnum(bl_snap.get("active")))] if bl_snap else
                 [stat(f"Active business licenses, {b_fy}", "New, renewed and mid-term", value=fnum(bl_act[-1]) if bl_act else "—"),
                  stat("New as a share of active", f"{b_fy}, a rough Alaska entry rate", value=fnum(b_share, 1, suffix="%") if b_share else "—")])],
        body=[section("New licenses by year", "State fiscal years, July to June. The jump in FY2021–FY2023 came while the state waived license fees during COVID-19, so the cleanest comparison for recent years is with FY2017–FY2019.",
                      vbars("New Alaska business licenses", bl_fy, bl_new,
                            f"Orange bars: years the state waived license fees for COVID-19. Source: {m_bl.get('source', 'Alaska DCCED')}.",
                            bar_colors=[ORANGE if f in waive else BLUE for f in bl_fy],
                            legend_items=[("New licenses", BLUE), ("Fee waiver years", ORANGE)]) if bl_new else "",
                      table("Business licenses by fiscal year", ["Fiscal year", "New", "Renewed", "Active", "New as % of active"],
                            [[f, fnum(nw), fnum(rn), fnum(ac), fnum(nw / ac * 100, 1, suffix="%")] for f, nw, rn, ac in reversed(list(zip(bl_fy, bl_new, bl_ren, bl_act)))],
                            "Licenses run two years, so renewals rise and fall with the renewal cycle. Active = new + renewed + licenses in the middle of their two-year term.", right=(1, 2, 3, 4)) if bl_new else ""),
              section("New licenses by month", f"Licenses issued each month that are still active, counted from DCCED's license database. Updated every Monday; the last bar is {bl_sd.strftime('%B') if bl_sd else 'this month'} so far.",
                      vbars(f"New Alaska business licenses by month, {Date.fromisoformat(bl_mk[0] + '-01').strftime('%B %Y') if bl_mk else ''} on", bl_mlab, bl_mval,
                            "Dark bars: counted within a month of the month ending. Light bars: counted when automation began in December 2026, so they leave out licenses that have since closed (about 5% for FY2026). * Month in progress. Source: Alaska DCCED, CBPL business license download.",
                            partial_last=bool(bl_snap.get("month_to_date")), bar_colors=["#9DB4D3" if lt else BLUE for lt in bl_late],
                            legend_items=[("Counted soon after the month", BLUE), ("Counted later", "#9DB4D3")])) if bl_mval else "",
              section("What Alaska's licensed businesses do", lob.get("note", ""),
                      hbar(f"{lob.get('label', 'Lines of business')}, {lob.get('as_of', '')}", [(r[0], r[1]) for r in lob.get("rows", [])],
                           f"Number of license entries listing each line of business, out of {fnum(lob['total_entries'])} in all." if lob.get("total_entries") else "", lw=300) if lob.get("rows") else ""),
              text("How this differs from the firm entry rate", [
                  "A business license is required for business activity in Alaska whether or not the business has an office or employees here. New licenses therefore include sole proprietors and side businesses, out-of-state contractors and companies starting work in Alaska, and existing businesses taking out a license for a new line of work.",
                  "The firm entry rate counts only businesses in their first year with paid employees, and it's built so that Alaska can be compared with the U.S. New licenses can't be compared with other states, but they're Alaska's own count and they come out within months of the year closing."]),
              plan(["New licenses by line of business and by community: Anchorage, Mat-Su, Fairbanks, Kenai, Southeast and rural Alaska.",
                    "Separating licenses held by Alaska-based businesses from out-of-state ones."])],
        notes=["Counts are for the state fiscal year, July 1 to June 30. FY2026 is July 2025 to June 2026.",
               m_bl.get("fee_waiver_note", ""),
               "A business with several locations or lines of work may hold more than one license, and a license isn't proof the business ever opened.",
               "Yearly counts come from DCCED's annual business license reports, added by hand when each report comes out. Monthly counts, active licenses and lines of business are refreshed every Monday from DCCED's license database download, which lists only licenses that are active on the day it is made." if bl_mo else
               "Figures are kept by hand from DCCED's annual business license reports."],
        sources=[src("Alaska DCCED, Business License Annual Report FY2026", "https://www.commerce.alaska.gov/web/Portals/5/pub/FY26BLAnnualReport.pdf"),
                 src("Alaska DCCED, Business License Annual Report FY2022 (FY2013–FY2022)", "https://www.commerce.alaska.gov/web/Portals/5/pub/BLannualreport_2022.pdf"),
                 src("Alaska DCCED, Business Licensing FAQs", "https://commerce.alaska.gov/web/cbpl/BusinessLicensing/BusinessLicensingFAQs"),
                 src("Alaska DCCED, CBPL search and database download", "https://www.commerce.alaska.gov/cbp/main")],
        tile=tile(value=fnum(b_v) if b_v else None, change=f"{fnum(b_chg, 1, suffix='%', sign=True)} vs. {bl_fy[-2]}" if b_chg is not None else "", unit="new business licenses", date=b_fy or "",
                  period=f"{b_fy} (Jul {int(b_fy[2:]) - 1}–Jun {b_fy[2:]})" if b_fy else "No data yet", cadence="Yearly", source="Alaska DCCED")))

    # ---- Firm exit rate and net business formation (BDS)
    ak_x, us_x = fser("FIRM_EXIT_RATE-AK"), fser("FIRM_EXIT_RATE-US")
    xyrs = sorted(set(ak_x) & set(us_x) & set(ak_e))
    xly = xyrs[-1] if xyrs else None
    net_ak = {y: ak_e[y] - ak_x[y] for y in xyrs}
    net_us = {y: us_e[y] - us_x[y] for y in xyrs if y in us_e}
    nyrs = [y for y in xyrs if int(y) >= 2000]
    net_bars = vbars("Net business formation, Alaska", nyrs, [net_ak[y] for y in nyrs],
                     "Firm entry rate minus firm exit rate, in percentage points. Red bars are years when more Alaska employer firms closed than opened.",
                     dec=1, show_values=True,
                     bar_colors=[ACC if net_ak[y] < 0 else BLUE for y in nyrs],
                     legend_items=[("More firms opened than closed", BLUE), ("More firms closed than opened", ACC)]) if nyrs else ""
    neg_yrs = [y for y in xyrs if net_ak[y] < 0]
    x_dec = []
    for d0 in range(1980, 2030, 10):
        ys = [y for y in xyrs if d0 <= int(y) < d0 + 10]
        if not ys:
            continue
        lab = f"{d0}s" if len(ys) == 10 else f"{ys[0]}–{ys[-1]}"
        avg = lambda m: sum(m[y] for y in ys) / len(ys)
        x_dec.append((lab, f"{avg(ak_e):.1f}%", f"{avg(ak_x):.1f}%", fnum(avg(net_ak), 1, sign=True) + " pts", fnum(avg(net_us), 1, sign=True) + " pts"))
    X_AK = {"file": FD, "series": "FIRM_EXIT_RATE-AK", "dec": 1, "suffix": "%"}
    P.append(dict(slug="firm-exit", group=G, title="Firm exit rate", row="Business dynamism", status="live" if xly else "partial",
        lead="The share of Alaska's employer businesses that shut down for good in a year. Some turnover is healthy: closing firms free up workers, space and capital for growing ones. What matters most is exits measured against new entrants. When closings outrun openings for long, the state's business base shrinks.",
        stats=[stat("Firm exit rate, {year}", "Alaska, share of employer firms that closed", X_AK),
               stat("U.S., {year}", "Same measure, nationwide", {"file": FD, "series": "FIRM_EXIT_RATE-US", "dec": 1, "suffix": "%"}),
               stat("Change from a year earlier", "Alaska, percentage points", {"file": FD, "series": "FIRM_EXIT_RATE-AK", "calc": "yoy_diff", "dec": 1, "sign": True, "suffix": " pts"}),
               stat(f"Net business formation, {xly}" if xly else "Net business formation", "Alaska entry rate minus exit rate", value=(fnum(net_ak[xly], 1, sign=True) + " pts") if xly else "—")],
        body=[section("The long view", "Alaska's exit rate spiked to 17% in 1987, when the oil-price crash closed about one employer firm in six. It then settled below the national rate and stayed there for most of three decades. Closures rose in 2022 and 2023, in Alaska and nationally, as pandemic-era support ended.",
                      chart("Firm exit rate, Alaska and U.S.", "line", [{"file": FD, "id": "FIRM_EXIT_RATE-AK", "label": "Alaska"}, {"file": FD, "id": "FIRM_EXIT_RATE-US", "label": "U.S."}],
                            "Employer firms that closed all their locations during the year, as a share of all employer firms, percent. Latest: {date}.", suffix="%", dec=0)),
              section("Openings against closings", (f"Subtracting the exit rate from the entry rate gives net business formation. Alaska's net rate has been negative in {len(neg_yrs)} of {len(xyrs)} years since {xyrs[0]}" + (f", most recently {neg_yrs[-1]}." if neg_yrs else ".")) if xyrs else "",
                      net_bars,
                      chart("Firm entry and exit rates, Alaska", "line", [{"file": FD, "id": "FIRM_ENTRY_RATE-AK", "label": "Entry"}, {"file": FD, "id": "FIRM_EXIT_RATE-AK", "label": "Exit"}],
                            "New firms and closed firms, each as a share of all employer firms, percent. Latest: {date}.", suffix="%", dec=0, **{"from": "1990-01-01"}),
                      table("Entry, exit and net formation by decade", ["Period", "Alaska entry", "Alaska exit", "Alaska net", "U.S. net"], x_dec,
                            "Simple averages of annual rates. Net = entry rate minus exit rate.", right=(1, 2, 3, 4)) if x_dec else ""),
              section("A quicker read: jobs lost at closings", f"Business Dynamics Statistics run about two years behind. The BLS Business Employment Dynamics series counts jobs at establishments that opened or closed each quarter, through {q[-1] if q else 'recent quarters'}.", bed_chart)],
        notes=["A firm exits when all of its locations stop reporting paid employees. A firm that closes one store but keeps others is not an exit, and a firm that is bought by another is not counted as a closure.",
               "Exit rate = firm deaths ÷ all employer firms in the same year. Entry rate (on the Firm entry rate page) = age-0 firms ÷ all employer firms, so the two can be subtracted directly.",
               f"Figures are from the {vint} vintage of the Business Dynamics Statistics. Each new vintage can revise earlier years." if vint else "Each new vintage of the Business Dynamics Statistics can revise earlier years.",
               "Alaska has about 15,000 employer firms, so 150 more or fewer closures moves the rate by a full percentage point."],
        sources=[src("Census Bureau, Business Dynamics Statistics", "https://www.census.gov/programs-surveys/bds.html"),
                 src("BLS, Business Employment Dynamics", "https://www.bls.gov/bdm/")],
        tile=tile(X_AK, {"file": FD, "series": "FIRM_EXIT_RATE-AK", "calc": "diff_vs", "over": {"file": FD, "series": "FIRM_EXIT_RATE-US"}, "dec": 1, "sign": True, "after": " pts vs. U.S."}, unit="% of employer firms closed",
                  period="Mar {prev_year}–Mar {year}", cadence="Yearly", source="Census BDS") if xly else
             tile(value=fnum(cl_[-1]) if cl_ else None, change="", unit="jobs lost at closings",
                  period=q[-1] if q else "No data yet", cadence="Quarterly", source="BLS BED")))

    # ---- Jobs at young firms (BDS, firms aged 0-5)
    ak_y, us_y = fser("YOUNG_EMP_SHARE-AK"), fser("YOUNG_EMP_SHARE-US")
    yyrs = sorted(set(ak_y) & set(us_y))
    yly = yyrs[-1] if yyrs else None
    # first year of the current unbroken run with Alaska below the U.S.
    above_y = [y for y in yyrs if ak_y[y] >= us_y[y]]
    cross = (str(int(above_y[-1]) + 1) if above_y and above_y[-1] != yly else None) if yyrs and ak_y[yly] < us_y[yly] else None
    low_y = min(yyrs, key=lambda y: ak_y[y]) if yyrs else None
    y_dec = []
    for d0 in range(1980, 2030, 10):
        ys = [y for y in yyrs if d0 <= int(y) < d0 + 10]
        if not ys:
            continue
        lab = f"{d0}s" if len(ys) == 10 else f"{ys[0]}–{ys[-1]}"
        a, u = sum(ak_y[y] for y in ys) / len(ys), sum(us_y[y] for y in ys) / len(ys)
        y_dec.append((lab, f"{a:.1f}%", f"{u:.1f}%", fnum(a - u, 1, sign=True) + " pts"))
    Y_AK = {"file": FD, "series": "YOUNG_EMP_SHARE-AK", "dec": 1, "suffix": "%"}
    P.append(dict(slug="young-firms", group=G, title="Jobs at young firms", row="Business dynamism", status="live" if yly else "planned",
        lead="The share of Alaska's jobs at firms five years old or younger. Research by John Haltiwanger and others finds that young firms, not small firms as such, account for most net job creation. A falling share means more of the state's work happens at long-established employers and less at businesses that are still growing into their markets.",
        stats=[stat("Jobs at young firms, {year}", "Alaska, firms aged 0–5, share of all jobs", Y_AK),
               stat("U.S., {year}", "Same measure, nationwide", {"file": FD, "series": "YOUNG_EMP_SHARE-US", "dec": 1, "suffix": "%"}),
               stat("Alaska vs. U.S.", "Percentage points, {year}", {"file": FD, "series": "YOUNG_EMP_SHARE-AK", "calc": "diff_vs", "over": {"file": FD, "series": "YOUNG_EMP_SHARE-US"}, "dec": 1, "sign": True, "suffix": " pts"}),
               stat(f"Alaska, {yyrs[0]}" if yyrs else "Alaska, earliest", "Where the series starts", value=f"{ak_y[yyrs[0]]:.1f}%" if yyrs else "—")],
        body=[section("The long view",
                      (f"In {yyrs[0]}, {ak_y[yyrs[0]]:.0f}% of Alaska jobs were at firms five years old or younger, against {us_y[yyrs[0]]:.0f}% nationally: the pipeline and oil-boom years had filled the state with new businesses. The share fell steeply after the 1986 crash and kept falling for two decades." +
                       (f" It has been below the U.S. share every year since {cross}, with a low of {ak_y[low_y]:.1f}% in {low_y}." if cross else "") +
                       f" It has recovered a little since, to {ak_y[yly]:.1f}% in {yly}, still below the U.S. share of {us_y[yly]:.1f}%.") if yyrs else "",
                      chart("Jobs at firms aged 0–5, share of all jobs", "line", [{"file": FD, "id": "YOUNG_EMP_SHARE-AK", "label": "Alaska"}, {"file": FD, "id": "YOUNG_EMP_SHARE-US", "label": "U.S."}],
                            "Employment at firms in their first six years (ages 0 through 5) as a percentage of total employment, measured each March. Latest: {date}.", suffix="%", dec=0),
                      table("Average share by decade", ["Period", "Alaska", "U.S.", "Alaska vs. U.S."], y_dec,
                            "Simple averages of annual shares. The series starts in 1982, the first year firms aged five can be identified.", right=(1, 2, 3)) if y_dec else ""),
              section("Brand-new firms alone", "Firms in their very first year are the leading edge of this measure. Their share of jobs follows the same path.",
                      chart("Jobs at new (age 0) firms, share of all jobs", "line", [{"file": FD, "id": "STARTUP_EMP_SHARE-AK", "label": "Alaska"}, {"file": FD, "id": "STARTUP_EMP_SHARE-US", "label": "U.S."}],
                            "Employment at age-0 firms as a percentage of total employment, March. Gaps are years the Census Bureau withheld Alaska's figure. Latest: {date}.", suffix="%", dec=1)),
              plan(["Hiring and earnings at young firms by industry, from the Census Bureau's Quarterly Workforce Indicators.",
                    "Survival: what share of Alaska firms started in a given year are still operating five years later."], title="Still to add")],
        notes=["A firm is a business and all the locations it owns. Its age counts from the first year it reported paid employees, so an old firm that opens a new location is still old. Firms with no employees are not counted.",
               "Share = employment at firms aged 0, 1, 2, 3, 4 and 5 ÷ total employment, summed from the Business Dynamics Statistics firm-age tables. If the Census Bureau withholds any one age group for Alaska in a year, that year is left blank instead of estimated.",
               f"Figures are from the {vint} vintage of the Business Dynamics Statistics, published with a lag of about two years. Each new vintage can revise earlier years." if vint else "Each new vintage of the Business Dynamics Statistics can revise earlier years.",
               "Part of Alaska's long decline reflects the end of an unusual boom: in the early 1980s oil money and construction created many new firms at once, and as they aged the share fell even without a slowdown in startups."],
        sources=[src("Census Bureau, Business Dynamics Statistics", "https://www.census.gov/programs-surveys/bds.html"),
                 src("Haltiwanger, Jarmin and Miranda, \"Who Creates Jobs? Small versus Large versus Young\" (2013)", "https://doi.org/10.1162/REST_a_00288")],
        tile=tile(Y_AK, {"file": FD, "series": "YOUNG_EMP_SHARE-AK", "calc": "diff_vs", "over": {"file": FD, "series": "YOUNG_EMP_SHARE-US"}, "dec": 1, "sign": True, "after": " pts vs. U.S."}, unit="share of employment",
                  period="Mar {year}", cadence="Yearly", source="Census BDS") if yly else
             tile(unit="share of employment", period="No data yet", cadence="Yearly", source="Census BDS")))


    # ======================= LABOR MARKET =======================
    G = "Micro · Labor market"
    rows = []
    d0, _ = last(ks, "Total Nonfarm")
    if d0:
        for sid, meta in (ks.get("series") or {}).items():
            v, p = at(ks, sid, d0), at(ks, sid, year_ago(d0))
            if v is not None and p:
                rows.append((meta["label"].replace("Payroll jobs, ", "").capitalize(), v, v - p, (v / p - 1) * 100))
        tot = [r for r in rows if r[0].startswith("Total")]
        rows = tot + sorted([r for r in rows if not r[0].startswith("Total") and not r[0].startswith(("Mining and logging", "Government (", "Transportation, warehousing"))], key=lambda r: -r[1])
    P.append(dict(slug="payroll-jobs", group=G, title="Payroll jobs", row="Labor market", status="live",
        lead="The number of wage and salary jobs in Alaska, counted from a monthly survey of employers by the Alaska Department of Labor and Workforce Development. It is the most timely broad measure of the state's economy.",
        stats=[stat("Payroll jobs, {date}", "Not seasonally adjusted", {"file": "key-sectors", "series": "Total Nonfarm", "scale": 0.001, "dec": 1, "suffix": "k"}),
               stat("vs. a year earlier", "Jobs, same month", {"file": "key-sectors", "series": "Total Nonfarm", "calc": "yoy_diff", "sign": True}),
               stat("Percent change", "Same month a year earlier", {"file": "key-sectors", "series": "Total Nonfarm", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Average, {year}", "Last full year", {"file": "key-sectors", "series": "Total Nonfarm", "calc": "annual_last", "scale": 0.001, "dec": 1, "suffix": "k"})],
        body=[section("Jobs over time", "Total nonfarm payroll jobs, annual averages and the latest year to date.",
                      chart("Payroll jobs, annual average", "bars", [{"file": "key-sectors", "id": "Total Nonfarm", "label": "Alaska", "scale": 0.001}],
                            "Thousands of jobs. Faded bar: year to date through {date}.", agg="avg", dec=1, suffix="k", **{"from": "2010-01-01"}),
                      chart("Change from a year earlier", "line", [{"file": "key-sectors", "id": "Total Nonfarm", "label": "Alaska", "transform": "yoy_pct"}],
                            "Percent change in total payroll jobs from the same month a year earlier.", dec=1, suffix="%", zero=False, **{"from": "2016-01-01"})),
              section("By industry", f"Payroll jobs in {month(d0) if d0 else ''} and change from a year earlier.",
                      table("Jobs by industry", ["Industry", "Jobs", "Change", "Percent"], [(n, fnum(v), fnum(c, sign=True), fnum(pc, 1, suffix="%", sign=True)) for n, v, c, pc in rows],
                            "Source: Alaska DOLWD, Current Employment Statistics, not seasonally adjusted. Industries overlap (oil and gas is part of mining).", right=(1, 2, 3)) if rows else "")],
        notes=["Payroll counts exclude the self-employed, most commercial fishermen and uniformed military.",
               "These are the state's own monthly estimates, which can differ from the federal (BLS) figures for recent months."],
        sources=[src("Alaska DOLWD, monthly employment by industry", "https://live.laborstats.alaska.gov/labforce/000000/01/ces.html")],
        tile=tile({"file": "key-sectors", "series": "Total Nonfarm", "scale": 0.001, "dec": 1, "suffix": "k"}, {"file": "key-sectors", "series": "Total Nonfarm", "calc": "yoy_diff", "sign": True, "after": " y/y"}, unit="nonfarm payroll jobs",
                  period="{date}", cadence="Monthly", source="Alaska DOLWD")))

    sj = seasonal_page(G, tile)
    if sj:
        P.append(sj)

    P.append(claims_page(G, tile))

    P.append(dict(slug="job-postings", group=G, title="Job postings", row="Labor market", status="live",
        lead="Online job postings show employers' demand for workers in close to real time. They lead official hiring data by weeks. The measure here is Indeed's daily index of postings on its site.",
        stats=[stat("Indeed postings index, {date}", "Alaska · Feb 1, 2020 = 100", {"file": "job-postings", "series": "AK", "dec": 0}),
               stat("vs. a year earlier", "Alaska", {"file": "job-postings", "series": "AK", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("U.S. postings index", "{date}", {"file": "job-postings", "series": "US", "dec": 0})],
        body=[section("Postings since 2020", "Indeed's index of job postings on its site, seasonally adjusted, with February 1, 2020 set to 100. Monthly averages of the daily index; the latest month is month to date.",
                      chart("Indeed job postings index", "line", [{"file": "job-postings", "id": "AK", "label": "Alaska"}, {"file": "job-postings", "id": "US", "label": "U.S."}],
                            "Feb 1, 2020 = 100. Latest: {date}. Source: Indeed Hiring Lab (CC BY 4.0).", dec=0, zero=False),
                      chart("Postings, change from a year earlier", "line", [{"file": "job-postings", "id": "AK", "label": "Alaska", "transform": "yoy_pct"}, {"file": "job-postings", "id": "US", "label": "U.S.", "transform": "yoy_pct"}],
                            "Percent change in the monthly average. Source: Indeed Hiring Lab.", dec=0, suffix="%", zero=False, **{"from": "2022-01-01"})),
              plan(["Active job orders by occupation and region from AlaskaJobs (Alaska DOLWD)."])],
        notes=["Indeed's index counts postings on Indeed only, and one job can be posted more than once; it is best read as a trend, not a count of jobs."],
        sources=[src("Indeed Hiring Lab, job postings tracker (GitHub)", "https://github.com/hiring-lab/job_postings_tracker")],
        tile=tile({"file": "job-postings", "series": "AK", "dec": 0}, {"file": "job-postings", "series": "AK", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " y/y"}, unit="Indeed index, Feb 2020 = 100",
                  period=postings_period(), cadence="Monthly", source="Indeed Hiring Lab", track=["postings"])))

    P.append(dict(slug="wage-growth", group=G, title="Wage growth", row="Labor market", status="live",
        lead="How fast pay is rising for Alaska's private-sector workers, measured by average hourly earnings from the monthly employer survey. Wage growth above inflation means rising real pay.",
        stats=[stat("Average hourly earnings, {date}", "All private employees, Alaska", {"file": "labor", "series": "SMU02000000500000003", "dec": 2, "prefix": "$"}),
               stat("vs. a year earlier", "Alaska", {"file": "labor", "series": "SMU02000000500000003", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("U.S. average hourly earnings", "{date}", {"file": "labor", "series": "CES0500000003", "dec": 2, "prefix": "$"}),
               stat("U.S., vs. a year earlier", "{date}", {"file": "labor", "series": "CES0500000003", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Real wage growth, {date}", "After Urban Alaska inflation", {"file": "labor", "series": "SMU02000000500000003", "div": {"file": "cost-of-living", "series": "CUURS49GSA0", "scale": 100}, "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True})] + qcew_stats(),
        body=[section("Pay growth", "Percent change in average hourly earnings from a year earlier.",
                      chart("Average hourly earnings, change from a year earlier", "line",
                            [{"file": "labor", "id": "SMU02000000500000003", "label": "Alaska", "transform": "yoy_pct"}, {"file": "labor", "id": "CES0500000003", "label": "U.S.", "transform": "yoy_pct"}],
                            "Monthly. Latest: {date}. Source: BLS Current Employment Statistics via FRED.", dec=1, suffix="%", zero=False, **{"from": "2015-01-01"}),
                      chart("Average hourly earnings", "line",
                            [{"file": "labor", "id": "SMU02000000500000003", "label": "Alaska"}, {"file": "labor", "id": "CES0500000003", "label": "U.S."}],
                            "Dollars per hour, all private employees.", dec=2, prefix="$", zero=False, **{"from": "2010-01-01"})),
              section("Real wage growth", "Pay growth after inflation: the change in average hourly earnings divided by the change in Urban Alaska consumer prices. Above zero means paychecks buy more than a year earlier.",
                      chart("Real average hourly earnings, change from a year earlier", "line",
                            [{"file": "labor", "id": "SMU02000000500000003", "label": "Real", "div": {"file": "cost-of-living", "id": "CUURS49GSA0", "scale": 100}, "transform": "yoy_pct"},
                             {"file": "labor", "id": "SMU02000000500000003", "label": "Nominal", "transform": "yoy_pct"}],
                            "Alaska, all private employees. Urban Alaska CPI is published every other month, so the real line has a point every two months. Latest: {date}.", dec=1, suffix="%", zero=False, **{"from": "2018-01-01"})),
              section("Weekly wages by industry and place", "From the Quarterly Census of Employment and Wages, a count of nearly every job covered by unemployment insurance. Weekly wages mix pay rates with hours, so seasonal and part-time work pulls an industry's average down.",
                      *qcew_blocks())],
        notes=["State earnings estimates come from a sample and move around from month to month; the year-over-year change is more reliable than any single month.",
               "Real wage growth uses the Urban Alaska CPI (Anchorage and the Mat-Su), which is the only Alaska price index.",
               "QCEW counts jobs by where they are, so North Slope oil field wages show up in the North Slope Borough even though most of those workers live elsewhere."],
        sources=[src("FRED, SMU02000000500000003 (Alaska)", "https://fred.stlouisfed.org/series/SMU02000000500000003"),
                 src("BLS, Urban Alaska CPI", "https://www.bls.gov/regions/west/cpi-summary/"),
                 src("BLS, Quarterly Census of Employment and Wages", "https://www.bls.gov/cew/"),
                 src("FRED, CES0500000003 (U.S.)", "https://fred.stlouisfed.org/series/CES0500000003")],
        tile=tile({"file": "labor", "series": "SMU02000000500000003", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}, {"file": "labor", "series": "SMU02000000500000003", "dec": 2, "prefix": "$", "after": "/hr"}, unit="hourly earnings, y/y",
                  period="12 months to {date}", cadence="Monthly", source="BLS", track=["wages"])))

    P.append(dict(slug="labor-force-participation", group=G, title="Labor force participation", row="Labor market", status="live",
        lead="The share of Alaskans 16 and older who are working or looking for work. It captures people who have left the job market altogether, which the unemployment rate misses, and it matters for an aging state with a tight supply of workers.",
        stats=[stat("Participation rate, {date}", "Alaska, seasonally adjusted", {"file": "labor", "series": "LBSSA02", "dec": 1, "suffix": "%"}),
               stat("vs. a year earlier", "Percentage points", {"file": "labor", "series": "LBSSA02", "calc": "yoy_diff", "dec": 1, "sign": True}),
               stat("U.S. participation rate", "{date}", {"file": "labor", "series": "CIVPART", "dec": 1, "suffix": "%"}),
               stat("Unemployment rate, {date}", "Alaska, seasonally adjusted", {"file": "labor", "series": "AKUR", "dec": 1, "suffix": "%"}),
               stat("U.S. unemployment rate", "{date}", {"file": "labor", "series": "UNRATE", "dec": 1, "suffix": "%"})],
        body=[section("Participation over time", "Percent of the population 16 and older in the labor force.",
                      chart("Labor force participation rate", "line", [{"file": "labor", "id": "LBSSA02", "label": "Alaska"}, {"file": "labor", "id": "CIVPART", "label": "U.S."}],
                            "Monthly, seasonally adjusted. Latest: {date}. Source: BLS via FRED.", dec=0, suffix="%", zero=False, **{"from": "2000-01-01"})),
              section("Unemployment", "",
                      chart("Unemployment rate", "line", [{"file": "labor", "id": "AKUR", "label": "Alaska"}, {"file": "labor", "id": "UNRATE", "label": "U.S."}],
                            "Monthly, seasonally adjusted. Latest: {date}.", dec=0, suffix="%", **{"from": "2000-01-01"})),
              section("Participation by age", "Share of each age group working or looking for work. Alaska's overall rate has drifted down partly because more of its adults are past typical working ages; comparing age groups separates that aging effect from people within an age group leaving work.",
                      chart("Participation by age group, Alaska", "line",
                            [{"file": "lfp-age", "id": "AK:25-54", "label": "25–54"}, {"file": "lfp-age", "id": "AK:16-24", "label": "16–24"},
                             {"file": "lfp-age", "id": "AK:55-64", "label": "55–64"}, {"file": "lfp-age", "id": "AK:65+", "label": "65+"}],
                            "Percent of each age group in the labor force. Annual, American Community Survey 1-year estimates (no 2020 release). Latest: {date}.", dec=0, suffix="%", zero=True),
                      chart("Prime-age (25–54) participation", "line",
                            [{"file": "lfp-age", "id": "AK:25-54", "label": "Alaska"}, {"file": "lfp-age", "id": "US:25-54", "label": "U.S."}],
                            "Percent of people 25 to 54 in the labor force. ACS 1-year. Latest: {date}.", dec=0, suffix="%", zero=False),
                      chart("Share of adults 55 and older", "line",
                            [{"file": "lfp-age", "id": "AK:pop55+", "label": "Alaska"}, {"file": "lfp-age", "id": "US:pop55+", "label": "U.S."}],
                            "People 55 and older as a percent of everyone 16 and older. A rising share pulls the overall participation rate down even if no age group changes. ACS 1-year. Latest: {date}.", dec=0, suffix="%", zero=False),
                      lfp_age_table()),
              plan(["Childcare cost and availability as a factor in participation."])],
        notes=["State participation and unemployment rates are modeled estimates from BLS and are revised each spring.",
               "Participation by age comes from the Census Bureau's American Community Survey, a different survey from the monthly BLS rate above, so its overall rate won't match exactly."],
        sources=[src("FRED, LBSSA02 (Alaska participation)", "https://fred.stlouisfed.org/series/LBSSA02"),
                 src("Census Bureau, ACS table S2301 (employment status by age)", "https://data.census.gov/table/ACSST1Y2024.S2301?g=040XX00US02"),
                 src("FRED, AKUR (Alaska unemployment)", "https://fred.stlouisfed.org/series/AKUR"),
                 src("BLS, Local Area Unemployment Statistics", "https://www.bls.gov/lau/")],
        tile=tile({"file": "labor", "series": "LBSSA02", "dec": 1, "suffix": "%"}, {"file": "labor", "series": "CIVPART", "dec": 1, "suffix": "%", "after": " U.S."}, unit="of 16+, seas. adj.",
                  period="{date}", cadence="Monthly", source="BLS")))

    comp, boro = m_pop.get("components", {}), m_pop.get("boroughs", {})
    mig = load("migration")
    crow = (mig.get("components") or {}).get("rows") or []
    last_c = crow[-1] if crow else None
    if last_c:
        net_v, nat_v, in_v, out_v, yr_lab = last_c[7], last_c[4], last_c[5], last_c[6], f"Jul {last_c[0][:4]} to Jul {int(last_c[0][:4]) + 1}"
    else:
        net_v, nat_v, in_v, out_v, yr_lab = comp.get("net_migration"), comp.get("natural_increase"), None, None, "Jul 2024 to Jul 2025"
    streak = 0
    for r in reversed(crow):
        if r[7] is not None and r[7] < 0:
            streak += 1
        else:
            break
    streak = streak or 13
    # migration by age (PFD), statewide
    ba = mig.get("by_age") or {}
    pers = sorted(ba)
    age_body = []
    if pers:
        cur = ba[pers[-1]]
        nets = [(a, i - o) for a, i, o in zip(cur["ages"], cur["in"], cur["out"]) if i is not None and o is not None]
        age_body.append(hbar(f"Average yearly net migration by age, {pers[-1].replace('-', '–')}",
                             [(a, v) for a, v in nets], "In-migrants minus out-migrants per year, by age at the time of the move. Source: AK DOLWD, from Permanent Fund Dividend applications.", lw=90))
        BROAD = [("Under 20", ("0-4", "5-9", "10-14", "15-19")), ("20–29", ("20-24", "25-29")), ("30–39", ("30-34", "35-39")),
                 ("40–54", ("40-44", "45-49", "50-54")), ("55–64", ("55-59", "60-64")), ("65+", ("65-69", "70-74", "75-79", "80-84", "85-89", "90+"))]

        def broad(per, grp):
            d = ba[per]
            m = dict(zip(d["ages"], zip(d["in"], d["out"])))
            if not all(g in m for g in grp):
                return None
            return sum(m[g][0] - m[g][1] for g in grp)
        rows = []
        for per in pers:
            vals = [broad(per, g) for _, g in BROAD]
            tot = (ba[per].get("total_in") or 0) - (ba[per].get("total_out") or 0)
            rows.append([per.replace("-", "–")] + [fnum(v, sign=True) if v is not None else "—" for v in vals] + [fnum(tot, sign=True)])
        age_body.append(table("Average yearly net migration by age group, each five-year period", ["Period"] + [b[0] for b in BROAD] + ["All ages"], rows,
                              "In-migrants minus out-migrants per year. PFD-based counts run below the official estimates because people who arrive and leave within a year never apply for a dividend.",
                              right=tuple(range(1, len(BROAD) + 2))))
        inout = [(a, i, o) for a, i, o in zip(cur["ages"], cur["in"], cur["out"])]
        age_body.append(vbars(f"Moving in and moving out by age, {pers[-1].replace('-', '–')}", [a.split("-")[0] for a, _, _ in inout],
                              [("In-migrants", [i for _, i, _ in inout]), ("Out-migrants", [o for _, _, o in inout])],
                              "Average per year, by five-year age group (labeled by the youngest age in each group). Source: AK DOLWD, PFD-based migration by age and sex.", show_values=False))
    P.append(dict(slug="net-migration", group=G, title="Net migration", row="Labor market", status="live" if crow else "partial",
        lead="People moving to Alaska minus people leaving. Migration is the main way a small state's workforce grows or shrinks quickly, and Alaska has lost more people than it gained for more than a decade.",
        stats=[stat("Net migration", yr_lab, value=fnum(net_v, sign=True)),
               stat("Natural increase", "Births minus deaths, same year", value=fnum(nat_v, sign=True)),
               stat("Moved in", yr_lab, value=fnum(in_v)) if in_v else stat("Population, {year}", "Census Bureau estimate, July 1", {"file": "population", "series": "AKPOP", "scale": 1000}),
               stat("Moved out", yr_lab, value=fnum(out_v)) if out_v else "",
               stat("Years in a row of net out-migration", f"Through {int(last_c[0][:4]) + 1 if last_c else 2025} · AK DOLWD", value=str(streak))],
        body=[section("Net migration since 1945", "People who moved to Alaska minus people who left, each year from July 1 to June 30. Bars are dated by the year that ends on June 30.",
                      chart("Net migration", "bars", [{"file": "migration", "id": "net", "label": "Net migration"}], "Source: AK DOLWD, annual components of population change. Latest: {date}.")),
              section("Moving in and moving out", "Gross flows since 1981. Tens of thousands of people move each way every year; net migration is the small difference between two big numbers.",
                      chart("In-migrants and out-migrants", "line", [{"file": "migration", "id": "in", "label": "In"}, {"file": "migration", "id": "out", "label": "Out"}],
                            "People per year, July to June. Source: AK DOLWD.", zero=False),
                      chart("Births minus deaths", "bars", [{"file": "migration", "id": "natural", "label": "Natural increase"}], "Natural increase per year. Source: AK DOLWD.")),
              section("Who moves: migration by age", "From Permanent Fund Dividend applications, which record when residents arrive and stop applying. Alaska is one of the few states that can track migrants by age this way.", *age_body) if age_body else "",
              section("Population since 1970", "Resident population, Census Bureau estimates.",
                      chart("Alaska population", "line", [{"file": "population", "id": "AKPOP", "label": "Alaska", "scale": 1000}], "July 1 estimates. Latest: {date}.", zero=False)),
              section("Change by borough, 2020–2025", "Percent change in population, with 2025 population.",
                      hbar("Population change, 2020–2025", [(r[0], r[1]) for r in boro.get("rows", [])], f"Source: {boro.get('source', '')}. {boro.get('note', '')}", dec=1, suffix="%"))],
        notes=["Alaska's migration estimates come from Permanent Fund Dividend applications, an unusually good source that most states lack.",
               "The yearly table is the state's official series (vintage " + str((mig.get("components") or {}).get("vintage", "")) + "); each new vintage can revise earlier years.",
               "Migration by age is published as yearly averages over five-year periods, and it counts only people who applied for a dividend, so it runs below the official totals."],
        sources=[src("Alaska DOLWD, annual components of population change, 1945 on", "https://live.laborstats.alaska.gov/pop/estimates/data/ComponentsOfChangeAK.xlsx"),
                 src("Alaska DOLWD, PFD-based migration by age and sex", "https://live.laborstats.alaska.gov/node/83"),
                 src("Alaska Economic Trends, Apr 2026: population change in the 2020s", "https://live.laborstats.alaska.gov/sites/default/files/trends/apr26art2.pdf"),
                 src("FRED, AKPOP", "https://fred.stlouisfed.org/series/AKPOP")],
        tile=tile(value=fnum(net_v, sign=True), change=f"{streak}th year negative", unit="people, moved in minus moved out",
                  period=f"Jul {int(last_c[0][:4])}–Jun {int(last_c[0][:4]) + 1}" if last_c else "Jul 2024–Jun 2025", cadence="Yearly", source="Alaska DOLWD")))

    P.append(nonresident_page(G, tile))

    # ======================= COST OF LIVING =======================
    G = "Micro · Local cost of living"
    cat = []
    # latest month with a year-earlier value (Oct 2025 was never collected)
    d1 = next((d for d in reversed((col.get("series") or {}).get("CUURS49GSA0", {}).get("dates", []))
               if at(col, "CUURS49GSA0", year_ago(d)) is not None), None)
    if d1:
        for sid, meta in (col.get("series") or {}).items():
            if sid == "CUUR0000SA0":
                continue
            v, p = at(col, sid, d1), at(col, sid, year_ago(d1))
            if v is not None and p:
                cat.append((meta["label"].replace("CPI, ", "").replace(", Urban Alaska", "").capitalize(), (v / p - 1) * 100))
        cat.sort(key=lambda r: -r[1])
    ai = m_col.get("annual_inflation", {})
    P.append(dict(slug="cpi", group=G, title="Urban Alaska CPI", row="Local cost of living", status="live",
        lead="The consumer price index for Anchorage and the Mat-Su measures how fast prices are rising for a typical basket of goods and services. It is published every two months and covers urban Alaska only.",
        stats=[stat("Consumer prices, 12-month change", "All items · {date}", {"file": "cost-of-living", "series": "CUURS49GSA0", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Excluding food and energy", "Core · {date}", {"file": "cost-of-living", "series": "CUURS49GSA0L1E", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("U.S. city average", "All items · {date}", {"file": "cost-of-living", "series": "CUUR0000SA0", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Motor fuel", "12-month change · {date}", {"file": "cost-of-living", "series": "CUURS49GSETB", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True})],
        body=[section("Inflation over time", "Percent change from a year earlier.",
                      chart("Consumer prices, change from a year earlier", "line",
                            [{"file": "cost-of-living", "id": "CUURS49GSA0", "label": "Urban Alaska", "transform": "yoy_pct"}, {"file": "cost-of-living", "id": "CUUR0000SA0", "label": "U.S.", "transform": "yoy_pct"}],
                            "Urban Alaska is published every two months; U.S. monthly. Latest: {date}.", dec=1, suffix="%", zero=False, **{"from": "2018-01-01"})),
              section("What's driving prices", f"12-month change by category, {month(d1) if d1 else ''}.",
                      hbar("Price change by category", cat, "Source: BLS, Urban Alaska CPI-U.", dec=1, suffix="%", lw=270) if cat else ""),
              section("Inflation by year", "Annual average change.",
                      vbars("Annual inflation", ai.get("years", []), [("Urban Alaska", ai.get("urban_alaska", [])), ("U.S. city average", ai.get("us_city_average", []))],
                            f"Source: {ai.get('source', '')}. Next: {ai.get('next_update', '')}.", dec=1, suffix="%") if ai.get("years") else "")],
        notes=["The CPI measures change over time, not the price level: a lower inflation rate does not mean Alaska is cheaper.",
               "October 2025 prices were not collected during the federal shutdown, so some year-over-year comparisons are missing."],
        sources=[src("BLS, Consumer Price Index, Anchorage area", "https://www.bls.gov/regions/west/news-release/consumerpriceindex_anchorage.htm"),
                 src("Alaska DOLWD, CPI tables", "https://live.laborstats.alaska.gov/cpi/table")],
        tile=tile({"file": "cost-of-living", "series": "CUURS49GSA0", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}, {"file": "cost-of-living", "series": "CUUR0000SA0", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " U.S."}, unit="all items, y/y",
                  period="12 months to {date}", cadence="Every 2 months", source="BLS")))

    P.append(rent_page(G, m_hou, tile))
    yw = young_worker_page(G, tile)
    if yw:
        P.append(yw)

    anc = m_hou.get("anchorage", {})
    P.append(dict(slug="home-prices", group=G, title="Home prices", row="Local cost of living", status="live",
        lead="How fast home values are rising, from the Federal Housing Finance Agency's house price index, along with Anchorage listing prices and new homes permitted.",
        stats=[stat("Home prices, change from a year earlier", "FHFA index, Alaska · {date}", {"file": "housing", "series": "AKSTHPI", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("U.S.", "Same measure · {date}", {"file": "housing", "series": "USSTHPI", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("30-year mortgage rate", "U.S. average · {date}", {"file": "housing", "series": "MORTGAGE30US", "dec": 2, "suffix": "%"}),
               stat("Anchorage median December listing", anc.get("as_of", ""), value=fnum((anc.get("median_december_listing_price") or [None])[-1], prefix="$")),
               stat("Homes permitted, {year} so far", "Units authorized, through {date}", {"file": "housing", "series": "AKBPPRIV", "calc": "ytd_sum"})],
        body=[section("Home prices over time", "Percent change in the FHFA all-transactions index from a year earlier.",
                      chart("House price index, change from a year earlier", "line",
                            [{"file": "housing", "id": "AKSTHPI", "label": "Alaska", "transform": "yoy_pct"}, {"file": "housing", "id": "USSTHPI", "label": "U.S.", "transform": "yoy_pct"}],
                            "Quarterly. Latest: {date}. Source: FHFA via FRED.", dec=0, suffix="%", zero=False, **{"from": "2010-01-01"})),
              section("Anchorage listings", "Median December listing price.",
                      vbars("Median December listing price, Anchorage", anc.get("years", []), anc.get("median_december_listing_price", []),
                            f"Source: {anc.get('source', '')}.", prefix="$") if anc.get("years") else ""),
              section("New homes", "Housing units authorized by building permits.",
                      chart("Units authorized by permits", "bars", [{"file": "housing", "id": "AKBPPRIV", "label": "Alaska"}],
                            "Annual totals. Faded bar: year to date through {date}. Source: Census via FRED.", agg="sum", **{"from": "2010-01-01"}))],
        notes=["The FHFA all-transactions index includes refinance appraisals as well as sales.",
               "The mortgage rate is a national average; Alaska rates track it closely."],
        sources=[src("FHFA, House Price Index", "https://www.fhfa.gov/data/hpi"),
                 src("FRED, AKSTHPI", "https://fred.stlouisfed.org/series/AKSTHPI"),
                 src("FRED, AKBPPRIV", "https://fred.stlouisfed.org/series/AKBPPRIV"),
                 src("Municipality of Anchorage, Housing Action Plan 2026 progress report", "https://www.muni.org/Departments/Assembly/Documents/Assembly%20Housing%20Action%20Plan_2026%20Progress%20Report.pdf")],
        tile=tile({"file": "housing", "series": "AKSTHPI", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}, {"file": "housing", "series": "USSTHPI", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True, "after": " U.S."}, unit="home values, y/y",
                  period="Year to {date}", cadence="Quarterly", source="FHFA")))

    hs = housing_supply_page(G, tile)
    if hs:
        P.append(hs)

    P.append(dict(slug="grocery-basket", group=G, title="Grocery basket", row="Local cost of living", status="partial",
        lead="What groceries cost in Anchorage compared with rural hubs. Until the community survey is added, this page tracks food price inflation for urban Alaska.",
        stats=[stat("Food at home, 12-month change", "Urban Alaska CPI · {date}", {"file": "cost-of-living", "series": "CUURS49GSAF11", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
               stat("Food away from home", "12-month change · {date}", {"file": "cost-of-living", "series": "CUURS49GSEFV", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True})],
        body=[section("Food prices", "Percent change from a year earlier, urban Alaska.",
                      chart("Food prices, change from a year earlier", "line",
                            [{"file": "cost-of-living", "id": "CUURS49GSAF11", "label": "Groceries", "transform": "yoy_pct"}, {"file": "cost-of-living", "id": "CUURS49GSEFV", "label": "Restaurants", "transform": "yoy_pct"}],
                            "Latest: {date}. Source: BLS, Urban Alaska CPI.", dec=0, suffix="%", zero=False, **{"from": "2018-01-01"})),
              plan(["The weekly cost of a standard grocery basket by community from the UAF Cooperative Extension Service food cost survey, Anchorage vs. Bethel, Nome, Kotzebue and other hubs.",
                    "The gap between Anchorage and rural communities over time."])],
        sources=[src("BLS, Urban Alaska CPI", "https://www.bls.gov/regions/west/news-release/consumerpriceindex_anchorage.htm"),
                 src("UAF Cooperative Extension Service, food cost survey", "https://www.uaf.edu/ces/")],
        tile=tile({"file": "cost-of-living", "series": "CUURS49GSAF11", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}, None, unit="food at home, y/y",
                  period="12 months to {date}", cadence="Every 2 months", source="BLS")))

    # ======================= MACRO =======================
    G = "Macro"
    P.append(dict(slug="gdp", group=G, title="Gross domestic product", row="Macro", status="live",
        lead="The value of everything produced in Alaska, from the Bureau of Economic Analysis. Real GDP, adjusted for inflation, is the headline; nominal GDP, in each year's own prices, is shown beside it. Oil and gas swing the total, so non-oil GDP is shown too. Quarterly state figures are often revised by several points.",
        body=gdp_body(),
        notes=["State GDP comes out about three months after each quarter. Every September, BEA revises several years at once.",
               "Quarterly figures are seasonally adjusted annual rates: a quarter's output multiplied up to a yearly pace. Growth rates are annualized, so a 1% rise in one quarter shows as about 4%. The annual figures are separate BEA estimates, not averages of the quarters, and both are revised.",
               "Real GDP is in chained 2017 dollars: BEA measures the change in volume from year to year, weighting each industry by its current prices, and links those changes into an index expressed in 2017 dollars. That is why real and nominal GDP are equal in 2017 and why chained figures for industries don't add up to the total.",
               "The price index on this page is nominal GDP divided by real GDP, times 100 (BEA calls it the implicit price deflator). It covers the prices of what Alaska produces, including crude oil sold outside the state, not the prices Alaskans pay, which the consumer price index measures. The non-oil index divides nominal GDP minus mining, oil and gas by the chain-subtracted real non-oil figure.",
               "GDP counts output produced in Alaska. Permanent Fund earnings and dividends are income to Alaskans but are not part of state GDP.",
               "Mining in BEA's figures is mining, quarrying, and oil and gas extraction, which in Alaska is mostly oil and gas.",
               "Non-oil GDP is real GDP minus that whole mining sector. Hard-rock mines such as Red Dog and Fort Knox come out along with oil and gas, because BEA's quarterly state figures don't separate them; they were about a quarter of the sector's output in 2024.",
               "Chained dollars don't add up, so simply subtracting mining from the total would distort non-oil GDP whenever oil prices moved sharply (it would show a jump of about 5% in 2009, for example). Instead, non-oil GDP is rebuilt as a chain index from BEA's current-dollar and real figures, a method called chain subtraction, and stated in 2017 dollars."],
        sources=[src("BEA, GDP by State", "https://www.bea.gov/data/gdp/gdp-state"),
                 src("FRED, AKRGSP (real GDP, annual)", "https://fred.stlouisfed.org/series/AKRGSP"),
                 src("FRED, AKRQGSP (real GDP, quarterly)", "https://fred.stlouisfed.org/series/AKRQGSP"),
                 src("FRED, AKMINRGSP (real mining GDP, annual)", "https://fred.stlouisfed.org/series/AKMINRGSP"),
                 src("FRED, AKMINRQGSP (real mining GDP, quarterly)", "https://fred.stlouisfed.org/series/AKMINRQGSP"),
                 src("FRED, AKNGSP and AKMINNGSP (current-dollar GDP and mining, annual)", "https://fred.stlouisfed.org/series/AKMINNGSP"),
                 src("FRED, AKNQGSP and AKMINNQGSP (current-dollar GDP and mining, quarterly)", "https://fred.stlouisfed.org/series/AKMINNQGSP")],
        tile=tile({"file": "gdp", "series": "AKRQGSP", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True}, None, unit="real GDP, annual rate",
                  period="{date}", cadence="Quarterly", source="BEA")))

    P.append(personal_income_page(tile))
    P.append(current_account_page(tile))

    return P


# ---------------------------------------------------------------- personal income

PI_SPEC = {"file": "personal-income", "series": "AKOTOT", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True}


def pi_facts():
    """Figures the personal income page quotes in its text, read at build time."""
    d, nr = load("personal-income"), load("nonresident-workers")
    S = d.get("series") or {}
    f = {}
    rpp = {k: last(d, k) for k in ("AKRPPALL", "AKRPPGOOD", "AKRPPSERVERENT", "AKRPPSERVEOTH")}
    if rpp["AKRPPALL"][0]:
        f["rpp_year"] = rpp["AKRPPALL"][0][:4]
        f["rpp"] = [(lab, rpp[k][1] - 100) for lab, k in (("All items", "AKRPPALL"), ("Goods", "AKRPPGOOD"),
                                                          ("Housing", "AKRPPSERVERENT"), ("Other services", "AKRPPSERVEOTH")) if rpp[k][1] is not None]
    pc, us = last(d, "AKPCPI"), last(d, "A792RC0A052NBEA")
    rpc, rus = last(d, "AKRPIPC"), last(d, "RPIPCUS")
    if pc[0] and us[0] == pc[0] and rpc[0] == pc[0] and rus[0] == pc[0]:
        f.update(pc_year=pc[0][:4], pc=pc[1], us=us[1], rpc=rpc[1], rus=rus[1])
    adj = S.get("AKEADJ")
    if adj:  # annual average of the quarterly SAAR figures, thousands -> billions
        by = {}
        for dt, v in zip(adj["dates"], adj["values"]):
            by.setdefault(dt[:4], []).append(v)
        f["adj"] = {y: sum(v) / len(v) / 1e6 for y, v in by.items() if len(v) == 4}
    tot = nr.get("totals") or {}
    if tot:
        y = max(tot)
        if tot[y].get("nonres_wages") and str(y) in f.get("adj", {}):
            f.update(nr_year=str(y), nr_wages=tot[y]["nonres_wages"] / 1e9, adj_nr=f["adj"][str(y)])
    tr = S.get("AK_TRANSFERS")
    if tr and "2022-10-01" in tr["dates"] and "2023-01-01" in tr["dates"]:
        i = tr["dates"].index("2023-01-01")
        f["pfd_drop"] = (tr["values"][i - 1] - tr["values"][i]) / 1000
    return f


def personal_income_page(tile):
    f = pi_facts()
    PI = "personal-income"
    q = lambda sid, **k: {"file": PI, "series": sid, **k}
    share = q("AK_TRANSFERS", calc="ratio", over=q("AKOTOT"), scale=100, dec=1, suffix="%")
    rpp_note = ""
    if f.get("rpp"):
        hs = dict(f["rpp"]).get("Housing")
        rpp_note = (f"BEA's regional price parities put Alaska's overall price level {fnum(dict(f['rpp'])['All items'], 1, sign=True)}% from the U.S. average in {f['rpp_year']}. "
                    + (f"Goods cost more than average, while housing costs, which BEA measures from rents, came out {fnum(hs, 1, sign=True)}% from average." if hs is not None else ""))
    resid = ""
    if f.get("nr_year"):
        fl = load("bea-residence-flows") or {}
        fy, y = fl.get("years") or [], int(f["nr_year"])
        out = fl["outflows"][fy.index(y)] / 1e6 if y in fy and fl["outflows"][fy.index(y)] is not None else None
        resid = para(f"For comparison, Alaska DOLWD counts ${f['nr_wages']:.1f}B in {f['nr_year']} wages paid to workers who were not Alaska residents, "
                     f"while BEA's net residence adjustment for the same year was {bn(f['adj_nr'], sign=True, dec=2)}"
                     + (f" (it takes out {bn(out, dec=2)} earned by people living elsewhere and adds back what Alaskans earn in other states)" if out is not None else "")
                     + ". BEA estimates the flow mostly from Census commuting data, which may miss short seasonal stays, so most of the wages DOLWD counts as nonresident remain in BEA's resident income. See ",
                     ("Where the paychecks go", "/nonresident-workers/"), ".")
    pfd = ""
    if f.get("pfd_drop"):
        pfd = (f"Transfer receipts fell by about ${f['pfd_drop']:.1f}B at an annual rate from the fourth quarter of 2022 to the first quarter of 2023, "
               "when the dividend dropped from $3,284 (including a $662 energy relief payment) to $1,312.")
    body = [
        section("Where the income comes from", "Billions of dollars per year. BEA splits personal income into earnings (after social insurance contributions, counted where workers live), investment income, and transfers such as Social Security, Medicare, Medicaid and the Permanent Fund dividend.",
                chart("Personal income by source", "line", [{"file": PI, "id": "AK_NETEARN", "label": "Earnings", "scale": 0.001},
                                                            {"file": PI, "id": "AKODIV", "label": "Dividends", "scale": 0.001},
                                                            {"file": PI, "id": "AK_TRANSFERS", "label": "Transfers", "scale": 0.001}],
                      "Annual averages of quarterly figures; dividends include interest and rent, and transfers include the PFD. Latest year shown may be partial. Source: BEA via FRED; transfers worked out from BEA figures (see Data notes).", agg="mean", dec=0, prefix="$", suffix="B", **{"from": "1998-01-01"})),
        section("Workers who live outside Alaska", "BEA counts earnings where workers live. Its residence adjustment takes out pay earned in Alaska by people who live elsewhere, net of what Alaskans earn in other states.",
                chart("Residence adjustment", "line", [{"file": PI, "id": "AKEADJ", "label": "Adjustment", "scale": 0.001}],
                      "Millions of dollars, seasonally adjusted annual rate. Negative means more earnings leave than come in. Shown from 2008: BEA's series shrinks by almost half between 2007 and 2008 and steps again in 2016, likely from updates to the commuting data behind it rather than changes in who works here. Latest: {date}. Source: BEA via FRED.", dec=0, prefix="$", suffix="M", zero=False, **{"from": "2008-01-01"}),
                textlinks("How it compares", [resid]) if resid else ""),
        plan(["Disposable personal income (income after taxes; Alaska has no state income tax).",
              "Earnings by industry: oil and gas, federal civilian, military, seafood, construction and health care.",
              "Borough and census area figures: income per person and the share from transfers."],
             title="What this page could add with a BEA data key"),
    ]
    notes = [
        "Personal income is income received by people who live in Alaska: earnings from work, dividends, interest and rent, and transfer receipts, minus contributions for social insurance. It is not the same as GDP, which counts what is produced in the state, wherever the income goes.",
        "The Permanent Fund dividend is counted in transfer receipts, alongside Social Security, Medicare, Medicaid and veterans' benefits. It is not in GDP.",
        "In BEA's seasonally adjusted quarterly figures, the October dividend payment doesn't show up as a fourth-quarter spike. A change in the dividend shifts transfer receipts for the whole year instead. " + pfd,
        "FRED doesn't carry Alaska's transfer receipts as a series, so this page works them out from BEA's own definition: personal income minus net earnings by place of residence and dividends, interest and rent.",
        "Quarterly figures are seasonally adjusted annual rates in current dollars. Real (price-adjusted) personal income is published only once a year, and BEA adjusts it for both national inflation and Alaska's price level.",
        rpp_note,
        "Regional price parities are a statewide average. Prices in rural Alaska, where much of the food and fuel is flown or barged in, are higher than the statewide figure suggests.",
        "State personal income comes out about three months after each quarter, on the same day as state GDP. Every September, BEA revises several years at once.",
    ]
    sources = [src("BEA, State Personal Income", "https://www.bea.gov/data/income-saving/personal-income-by-state"),
               src("BEA, Regional Price Parities by State and Metro Area", "https://www.bea.gov/data/prices-inflation/regional-price-parities-state-and-metro-area"),
               src("FRED, AKOTOT (personal income, quarterly)", "https://fred.stlouisfed.org/series/AKOTOT"),
               src("FRED, AKENET (net earnings by place of residence)", "https://fred.stlouisfed.org/series/AKENET"),
               src("FRED, AKODIV (dividends, interest and rent)", "https://fred.stlouisfed.org/series/AKODIV"),
               src("FRED, AKEADJ (residence adjustment)", "https://fred.stlouisfed.org/series/AKEADJ"),
               src("FRED, AKPCPI (per capita personal income)", "https://fred.stlouisfed.org/series/AKPCPI"),
               src("FRED, A792RC0A052NBEA (U.S. per capita personal income)", "https://fred.stlouisfed.org/series/A792RC0A052NBEA"),
               src("FRED, AKRPI and AKRPIPC (real personal income)", "https://fred.stlouisfed.org/series/AKRPIPC"),
               src("FRED, RPIPCUS (U.S. real per capita personal income)", "https://fred.stlouisfed.org/series/RPIPCUS"),
               src("FRED, AKRPPALL (regional price parity, all items)", "https://fred.stlouisfed.org/series/AKRPPALL"),
               src("Alaska DOLWD, worker residency data", "https://live.laborstats.alaska.gov/data-pages/alaska-worker-residency-information")]
    return dict(slug="personal-income", group="Macro", title="Personal income", row="Macro", status="live",
        lead="What Alaskans earn and receive, from the Bureau of Economic Analysis: pay from work, investment income, and transfers, including the Permanent Fund dividend. Unlike GDP, it counts income where people live, so it includes the dividend and leaves out pay that goes to workers living outside the state.",
        body=body, notes=[n for n in notes if n], sources=sources,
        tile=tile(PI_SPEC, None, unit="personal income, annual rate", period="{date}", cadence="Quarterly", source="BEA"))


# ---------------------------------------------------------------- current account

def ca_auto(d):
    """Fill the current account's measured lines from fetched data, for the estimate's year:
    GDP, PCE, dividends-interest-rent and the residence adjustment from FRED (data/current-account.json,
    refreshed by fetch_data.py), nonresident wages from data/nonresident-workers.json, and North Slope
    volume from TAPS throughput (data/oil.json). Lines keep their hand values when data are missing.
    Returns the ids of lines that were filled."""
    yr = str(d["year"])
    fr, oil, nr = load("current-account"), load("oil"), load("nonresident-workers")
    a, line, done = d["absorption"], {l["id"]: l for l in d["lines"]}, []

    def annual(f, sid):
        s = (f.get("series") or {}).get(sid) or {}
        vs = [v for dt, v in zip(s.get("dates", []), s.get("values", [])) if dt.startswith(yr)]
        if not vs or (s.get("freq") or "").startswith("q") and len(vs) < 4:
            return None
        return sum(vs) / len(vs)

    def scale(x, v):   # set a new central value, keeping the hand-set range proportional
        r = v / x["value"] if x["value"] else 1
        x["value"], x["low"], x["high"] = round(v, 3), round(x["low"] * r, 3), round(x["high"] * r, 3)

    gdp, pce = annual(fr, "AKNGSP"), annual(fr, "AKPCE")
    if gdp:
        a["gdp"].update(value=round(gdp / 1000, 3), low=round(gdp / 1000, 3), high=round(gdp / 1000, 3),
                        basis=f"BEA current-dollar GDP for {yr}, latest release.")
        done.append("gdp")
    if pce:
        a["pce"].update(value=round(pce / 1000, 3), low=round(pce / 1000, 3), high=round(pce / 1000, 3),
                        basis=f"BEA personal consumption expenditures by state of residence, {yr}, latest release. Includes what Alaskans spend while traveling outside.")
        done.append("pce")
    odiv = annual(fr, "AKODIV")
    hh = line.get("households")
    if odiv and hh and hh.get("share"):
        sh, lo, hi = hh["share"], hh.get("share_low", hh["share"]), hh.get("share_high", hh["share"])
        b = odiv / 1000
        hh.update(value=round(b * sh, 2), low=round(b * lo, 2), high=round(b * hi, 2),
                  basis=f"BEA counts {bn(b)} of dividends, interest and rent received by Alaskans in {yr}, including income credited through pension funds. About {sh * 100:.0f}% (range {lo * 100:.0f} to {hi * 100:.0f}%) is assumed to come from outside the state, after removing rent and interest paid within Alaska.")
        d["memo"]["bea_dir"] = round(b, 2)
        done.append("households")
    eadj = annual(fr, "AKEADJ")
    if eadj:
        d["memo"]["bea_residence_adjustment"] = round(eadj / 1e6, 3)
    t = (nr.get("totals") or {}).get(yr) or {}
    nw = line.get("nonres_wages")
    if nw and t.get("nonres_wages"):
        scale(nw, t["nonres_wages"] / 1e9)
        nw["basis"] = (f"Nonresidents held {t['nonresidents'] / t['workers'] * 100:.1f}% of non-federal jobs in {yr} and earned {bn(t['nonres_wages'] / 1e9)}, "
                       f"{t['pct_wages']:.1f}% of non-federal wages.")
        nw["source"] = f"DOLWD, Nonresidents Working in Alaska {yr}"
        done.append("nonres_wages")
    ol = line.get("oil")
    taps = (oil.get("series") or {}).get("TAPS-A") or {}
    bpd = dict(zip(taps.get("dates", []), taps.get("values", []))).get(f"{yr}-01-01")
    if ol and ol.get("price") and bpd:
        days = 366 if calendar.isleap(int(yr)) else 365
        scale(ol, bpd * ol["price"] * days / 1e9)
        ol["basis"] = (f"North Slope output of {bpd:,.0f} barrels a day in {yr} (Alyeska pipeline throughput) times an ANS West Coast price of about ${ol['price']:.0f} "
                       f"({ol.get('price_basis', 'DOR')}), for {days} days. Valued at the delivered price; tanker shipping is on the import side.")
        d["memo"]["oil_barrels_m"] = round(bpd * days / 1e6, 1)
        done.append("oil")
    return done


def ca_model():
    """Add up site/data/manual/current-account.json, with measured lines filled by ca_auto(). Billions of dollars."""
    d = manual("current-account")
    auto = ca_auto(d)
    a, L = d["absorption"], d["lines"]
    v = lambda k: a[k]["value"]
    half = lambda x: (x["high"] - x["low"]) / 2
    absorb = v("pce") + v("investment") + v("state_local")
    tb = v("gdp") - absorb
    tb_sd = (half(a["investment"]) ** 2 + half(a["state_local"]) ** 2) ** 0.5
    tot = lambda acc, side, fed=None: sum(l["value"] for l in L if l["account"] == acc and l["side"] == side and (fed is None or l["federal"] == fed))
    X = tot("trade", "credit")
    pc, pd = tot("primary", "credit"), tot("primary", "debit")
    sc, sd = tot("secondary", "credit"), tot("secondary", "debit")
    ca = tb + (pc - pd) + (sc - sd)
    sd_all = (tb_sd ** 2 + sum(half(l) ** 2 for l in L if l["account"] != "trade")) ** 0.5
    fed_in = sum(l["value"] for l in L if l["federal"] and l["side"] == "credit")
    fed_out = sum(l["value"] for l in L if l["federal"] and l["side"] == "debit")
    return dict(d=d, a=a, L=L, auto=auto, absorb=absorb, tb=tb, tb_sd=tb_sd, X=X, M=X - tb, pc=pc, pd=pd, sc=sc, sd=sd,
                primary=pc - pd, secondary=sc - sd, ca=ca, lo=ca - sd_all, hi=ca + sd_all, gdp=v("gdp"),
                fed_in=fed_in, fed_out=fed_out, fed_net=fed_in - fed_out, ex_fed=ca - (fed_in - fed_out),
                gains=d["memo"]["apf_realized_gains"]["value"])


def bn(v, sign=False, dec=1):
    if v is not None and round(v, dec) == 0:
        v = 0.0   # no "−$0.0B"
    return fnum(v, dec, "$", "B", sign=sign)


def current_account_page(tile):
    m = ca_model()
    d, L, a, mm = m["d"], m["L"], m["a"], m["d"]["memo"]
    yr = d["year"]
    pct = lambda v: f"{v / m['gdp'] * 100:.0f}%"
    line = {l["id"]: l for l in L}
    val = lambda k: line[k]["value"]
    rng = lambda l: f"{bn(l['low'])}–{bn(l['high'])}" if l["low"] != l["high"] else "—"
    auto = set(m["auto"])
    rows = lambda ls: [(l["label"], bn(l["value"]), rng(l), l["confidence"], l["basis"], l["source"] + (" · updates automatically" if l["id"] in auto else "")) for l in ls]
    cols = ["Line", "$ billions", "Range", "Confidence", "How it is estimated", "Source"]
    credits = sorted([l for l in L if l["side"] == "credit"], key=lambda l: -l["value"])
    debits = sorted([l for l in L if l["side"] == "debit"], key=lambda l: -l["value"])
    debits_rows = [("Imports (derived)", m["M"])] + [(l.get("short", l["label"]), l["value"]) for l in debits]
    debits_rows.sort(key=lambda r: -r[1])
    fed = [l for l in L if l["federal"]]
    oil_per10 = mm["oil_barrels_m"] * 10 / 1000
    oil_ca10 = oil_per10 * mm["marginal_state_take"]
    big4 = val("oil") + val("metals") + val("seafood") + val("visitors")

    body = [
        text("The short version", [
            f"In {yr}, Alaskans earned more from the rest of the world than they paid out: a surplus of roughly {bn(m['ca'])}, about {pct(m['ca'])} of the state's GDP. The likely range runs from {bn(m['lo'], dec=0)} to {bn(m['hi'], dec=0)}, because several lines have to be estimated.",
            f"The surplus does not come from trade. Alaska sells about {bn(m['X'], dec=0)} of goods and services to the outside each year and buys about {bn(m['M'], dec=0)}, so trade roughly balances ({bn(m['tb'], sign=True)}). Income going out to nonresident workers, out-of-state owners and lenders ({bn(m['pd'])}) also roughly cancels investment income coming in ({bn(m['pc'])}).",
            f"What tips the balance is the federal government. Counting its payroll, purchases, grants and benefits against the federal taxes Alaskans pay, about {bn(m['fed_net'])} more arrives from Washington than leaves for it. Without that, Alaska would run a deficit of about {bn(abs(m['ex_fed']))}.",
        ]),
        section("The account in detail", "A current account adds up every payment between a place and the rest of the world that is not a loan, an investment or a sale of assets. Countries publish one; states do not, so this is an estimate.",
                table("Summary", ["", f"$ billions, {yr}", "Share of GDP"], [
                    ("Exports of goods and services", bn(m["X"]), pct(m["X"])),
                    ("Imports of goods and services (derived)", bn(-m["M"]), pct(m["M"])),
                    ("Goods and services balance", bn(m["tb"], sign=True), pct(m["tb"])),
                    ("Primary income received", bn(m["pc"]), pct(m["pc"])),
                    ("Primary income paid", bn(-m["pd"]), pct(m["pd"])),
                    ("Primary income balance", bn(m["primary"], sign=True), pct(m["primary"])),
                    ("Transfers received", bn(m["sc"]), pct(m["sc"])),
                    ("Transfers paid", bn(-m["sd"]), pct(m["sd"])),
                    ("Transfers balance", bn(m["secondary"], sign=True), pct(m["secondary"])),
                    ("Current account balance", bn(m["ca"], sign=True), pct(m["ca"])),
                    ("Likely range", f"{bn(m['lo'], sign=True)} to {bn(m['hi'], sign=True)}", ""),
                ], f"GDP {bn(m['gdp'])} (BEA). Shares are of GDP. Imports are worked out as exports minus the goods-and-services balance; see How the estimate is built.", right=(1, 2))),
        section("Money coming in", f"Every payment from outside Alaska to Alaskans, largest first. Federal flows total {bn(m['fed_in'])}, more than crude oil ({bn(val('oil'))}).",
                hbar("Money coming in", [(l.get("short", l["label"]), l["value"]) for l in credits], f"Billions of dollars, {yr}. Federal lines in red.", dec=1, prefix="$", suffix="B", highlight=r"^(Federal)", lw=290),
                table("Each incoming line", cols, rows(credits), "Confidence: High means taken directly from an official figure; Medium means an official figure adjusted or combined with others; Low means an estimate built from partial information.", right=(1,))),
        section("Money going out", f"Every payment from Alaskans to the outside. Imports are by far the largest, at about {bn(m['M'], dec=0)}.",
                hbar("Money going out", debits_rows, f"Billions of dollars, {yr}. Imports are derived, not measured.", dec=1, prefix="$", suffix="B", highlight=r"^(Federal)", lw=290),
                table("Each outgoing line", cols, [("Imports of goods and services (derived)", bn(m["M"]), f"{bn(m['M'] - m['tb_sd'])}–{bn(m['M'] + m['tb_sd'])}", "Low",
                                                   "Exports minus the goods-and-services balance. The balance itself is GDP minus household consumption, private investment and state and local government spending. Includes freight, tanker shipping, fuel brought in for air cargo, and what Alaskans spend while traveling.", "Derived; BEA")] + rows(debits), "", right=(1,))),
        section("The federal government's part", f"Federal money arrives four ways and leaves one way. On balance about {bn(m['fed_net'])} a year comes in, roughly {pct(m['fed_net'])} of GDP.",
                table("Federal flows", ["Flow", "Direction", "$ billions", "Counted as"],
                      [(l["label"], "In" if l["side"] == "credit" else "Out", bn(l["value"]),
                        {"trade": "Export of goods and services", "secondary": "Transfer"}.get(l["account"], "Income")) for l in fed]
                      + [("Net federal flows", "", bn(m["fed_net"], sign=True), "")], "", right=(2,)),
                text("Why federal payroll and purchases count as exports", [
                    "A national current account treats a foreign embassy's spending like any other export: the customer sits outside the country. The same logic applies here. When the Defense Department pays a soldier at JBER or a contractor building a hangar at Eielson, the customer is in Washington, so the payment is a sale of services to the outside.",
                    "Grants and benefits are different. The federal government gets nothing in return, so they are counted as transfers, like foreign aid or remittances. Federal income and payroll taxes paid by Alaskans are the matching transfers going out.",
                    f"For comparison, a 2026 ISER presentation put federal spending in Alaska at just under $20 billion in 2023, or about $18 billion without temporary pandemic money. This page's gross figure for {yr}, {bn(m['fed_in'])}, is in that range. An earlier ISER estimate of $13 billion to $14 billion a year counted fewer streams."])),
        section("Oil's part", f"Crude oil is the largest single export, but much of its value leaves again as profit for out-of-state owners.",
                table("Where a year of North Slope oil goes", ["Piece", "$ billions", "Stays in Alaska?"], [
                    ("Crude oil sold outside Alaska", bn(val("oil")), "Comes in"),
                    ("State petroleum revenue (FY2024)", bn(mm["state_petroleum_revenue_fy24"]), "Yes"),
                    ("Local oil and gas property taxes (FY2024)", bn(mm["municipal_oil_property_tax_fy24"]), "Yes"),
                    ("Producers' profit before federal income tax", bn(val("oil_profits")), "No"),
                    ("Operating, drilling and transport costs, depreciation", "the rest", "Partly: Alaska wages and suppliers stay, imported equipment and nonresident workers do not"),
                ], "State revenue includes royalties, production tax, property tax and corporate income tax, restricted and unrestricted. Sources: DOR, AOGA.", right=(1,)),
                text("How oil prices move the balance", [
                    f"North Slope fields produce about {mm['oil_barrels_m']:.0f} million barrels a year, so every $10 change in the price changes the value of oil exports by about {bn(oil_per10)}.",
                    f"Most of that change ends up with the producers, whose owners are outside Alaska, so it leaves again as profit. What stays is mainly the state's share. At recent prices, royalties and production tax take roughly {mm['marginal_state_take'] * 100:.0f}% of an extra dollar, so a $10 rise in the price improves Alaska's current account by only about {bn(oil_ca10)}. That share is an approximation; the production tax's sliding scale makes it shift with price.",
                    "This is why oil price swings shake the state budget more than they shake the current account."])),
        section("Investment income: the Permanent Fund and household savings", "Alaskans own large savings invested outside the state, publicly through the Permanent Fund and privately through retirement accounts and pensions.",
                table("Permanent Fund income", ["", "FY2024", "FY2025"], [
                    ("Interest, dividends and real estate income", bn(mm["apf_cash_fy24"], dec=2), bn(mm["apf_cash_fy25"], dec=2)),
                    ("Statutory net income (adds realized gains)", bn(mm["apf_sni_fy24"], dec=2), bn(mm["apf_sni_fy25"], dec=2)),
                ], "State fiscal years ending June 30. Source: APFC 2025 Annual Report.", right=(1, 2)),
                text("Which Permanent Fund number belongs in the account", [
                    f"National accounts count interest, dividends and rent as income, and leave out capital gains, which are treated as a change in the value of assets. Following that rule, this page counts {bn(val('apf'), dec=2)} of Permanent Fund income for {yr}.",
                    f"The Legislature budgets from a broader measure. Adding the Fund's realized gains, about {bn(m['gains'])} for {yr}, would raise the current account to about {bn(m['ca'] + m['gains'], sign=True)}.",
                    f"The dividend is not in the account at all. The {yr} dividend and energy relief payment, about {bn(mm['pfd_2024'], dec=2)}, moved money from one Alaska account to Alaskans, so it is neither income from outside nor a payment to it.",
                    f"Household investment income is the larger and less certain piece. BEA counts {bn(mm['bea_dir'])} of dividends, interest and rent received by Alaskans, including returns credited through pension funds such as the state retirement systems. This page assumes about 70% comes from outside Alaska. Each 10 percentage points on that assumption moves the balance by about {bn(mm['bea_dir'] * 0.1)}."])),
        section("How the estimate is built", "",
                text("The goods-and-services balance", [
                    "No agency counts what Alaska buys from the Lower 48, because there are no customs records between states. Instead, the balance is worked out from the national accounts identity: what a place produces, minus what it spends, equals what it sells to the outside on balance.",
                    f"Alaska's GDP in {yr} was {bn(m['gdp'])}. Alaskans spent {bn(a['pce']['value'])} on household consumption (BEA), about {bn(a['investment']['value'])} on private investment and about {bn(a['state_local']['value'])} through state and local government, for a total of {bn(m['absorb'])}. The difference, {bn(m['tb'], sign=True)}, is the goods-and-services balance. Federal spending in Alaska is left out of the spending total because it is counted as an export.",
                    "The export lines are measured directly where possible. Imports are then whatever is needed to produce the balance. The split between goods and services is not reliable, so the page shows them together."]),
                text("Three choices that had to be made", [
                    "Federal payroll and purchases count as exports of services, for the reasons in the federal section.",
                    "Seafood is valued at first wholesale, the price processors get when the fish leaves their hands. Ex-vessel value, what fishermen are paid, would understate what Alaska sells.",
                    "Out-of-state owners' profits are counted after state taxes and royalties but before federal income tax. All of that profit leaves Alaska, whoever ends up with it."]),
                text("What is not in the estimate", [
                    "Capital gains and losses on investments, realized or not.",
                    "Pension payments to retirees who have left Alaska, and to those who have moved in. BEA's investment income figure partly captures these.",
                    "Loans, new investment and asset sales. Those belong to the financial account, which shows how a surplus or deficit is financed. Oil companies' spending on Willow and Pikka, for example, is an investment flowing in, not part of the current account; only its future profits will be."])),
        section("Cross-checks", "Places where two independent sources can be compared.",
                table("Cross-checks", ["Item", "This page", "Other source", "What it shows"], [
                    ("Nonresident earnings", bn(val("nonres_wages")), f"{bn(mm['bea_residence_adjustment'], sign=True, dec=2)} (BEA residence adjustment)",
                     "BEA's adjustment relies on commuting surveys that miss most seasonal workers, so it badly understates money leaving with nonresidents. The state labor department's payroll-based count is used here."),
                    ("Oil producers' profits", bn(val("oil_profits")), "About $2.9B (DOR barrel economics, FY2024); about $3.5B (scaled from ConocoPhillips)", "Two methods within $0.6B of each other."),
                    ("Federal benefits", bn(val("fed_payments")), "About $6.4B of federally funded transfers in BEA's personal income for 2024", "Close agreement."),
                    ("Federal money coming in", bn(m["fed_in"]), "Just under $20B in 2023; about $18B without temporary pandemic money (ISER, 2026)", "Close agreement."),
                    ("Imports", bn(m["M"]), "Roughly $32B by adding up likely imported shares of consumption, oil and mining inputs, construction and government purchases", "The derived figure is plausible."),
                ], "")),
        plan([f"Extend the estimate back to 2019 and forward to 2025, using the same lines, so the balance can be followed over time.",
              "Show a three-year average alongside each year to smooth swings in oil prices.",
              "Replace estimated lines with measured ones where data allow: BEA's split of dividends, interest and rent, mortgage servicing data for interest paid out, and at-sea versus shore-based seafood value.",
              "Update once a year, after BEA's September release of state GDP, personal income and consumption."], "What comes next"),
    ]
    notes = [
        f"All figures are for calendar {yr} unless marked. Where a source uses the state fiscal year (July to June) or the federal fiscal year (October to September), the closest year or an average of two years is used, as described in each line.",
        "The likely range combines each line's low-to-high range as if the errors were independent, which is a standard way to add up uncertain pieces. It is a guide, not a statistical confidence interval.",
        "Seafood value includes fish processed at sea by Seattle-based catcher-processors, which BEA does not count in Alaska's GDP. Because imports are derived, this raises both exports and imports by the same amount and does not change the balance.",
        "Crude oil exports count all North Slope production, including oil refined in Alaska. Refined products used in Alaska therefore show up in derived imports, and the balance is unaffected.",
        "Spending in Alaska by nonresident workers is an export, like visitor spending, but is not measured separately. It is captured in the goods-and-services balance through the GDP identity.",
        "No official statistic measures a state's current account. These are this site's estimates and will be revised as better data are found.",
        ("Lines marked “updates automatically” follow their sources when new figures or revisions are published: "
         + ", ".join(n for k, n in (("gdp", "GDP"), ("pce", "household consumption"), ("households", "household investment income"),
                                    ("nonres_wages", "nonresident wages"), ("oil", "crude oil volume")) if k in auto)
         + ". GDP and consumption come from BEA via FRED, checked twice a month; nonresident wages from the labor department's data page, checked weekly. "
           "The other lines are estimates, reviewed by hand once a year after BEA's fall release of state GDP and consumption.") if auto else "",
    ]
    sources = [
        src("BEA via FRED, Alaska GDP (AKNGSP)", "https://fred.stlouisfed.org/series/AKNGSP"),
        src("BEA via FRED, Alaska personal consumption expenditures (AKPCE)", "https://fred.stlouisfed.org/data/AKPCE"),
        src("BEA via FRED, Alaska dividends, interest and rent (AKODIV)", "https://fred.stlouisfed.org/series/AKODIV"),
        src("BEA via FRED, Alaska residence adjustment (AKEADJ)", "https://fred.stlouisfed.org/series/AKEADJ"),
        src("BEA SAINC35, personal current transfer receipts, via ArcticStat", "https://www.arcticstat.org/doc/document/2023-06-07-07.pdf"),
        src("Alaska DOR, Revenue Sources Book, Fall 2024", "https://tax.alaska.gov/programs/programs/reports/RSB.aspx?Type=Fall&Year=2024"),
        src("Alaska DOR, Spring 2025 Revenue Forecast", "https://dor.alaska.gov/docs/default-source/homepage-documents/revenue-spring-2025-forecast.pdf?sfvrsn=c1a81c75_1"),
        src("ConocoPhillips, 2024 Form 10-K", "https://www.sec.gov/Archives/edgar/data/1163165/000116316525000012/cop-20241231.htm"),
        src("ConocoPhillips Alaska, 2024 earnings review", "https://alaska.conocophillips.com/newsroom/story/2024-conocophillips-alaska-earnings-review/"),
        src("AOGA, Economic Impacts of the Oil and Gas Industry in Alaska (2025)", "https://www.aoga.org/wp-content/uploads/2026/02/AOGA-Economic-Impact-Report-2025-Final-Report.pdf"),
        src("ASMI, Economic Value of Alaska's Seafood Industry (2026)", "https://www.alaskaseafood.org/wp-content/uploads/2026-Economic-Value-of-AK-Seafood-Industry-2023-2024-data-final.pdf"),
        src("DGGS, Alaska's Mineral Industry", "https://dggs.alaska.gov/pubs/minerals"),
        src("ATIA, FY2024-25 Marketing Plan (visitor spending)", "https://www.alaskatia.org/sites/default/files/2024-09/AKFY24-25_Marketing%20Plan%20Final%20Optimized.pdf"),
        src("AIAS 2024 Annual Report", "https://dot.alaska.gov/aias/assets/2024-AIAS-Annual-Report.pdf"),
        src("Alaska Beacon via Alaska's News Source, nonresident workers in 2024", "https://www.alaskasnewssource.com/2026/02/06/almost-one-four-alaska-workers-doesnt-live-state-new-report-concludes/"),
        src("Wrangell Sentinel, nonresident fishermen's share of earnings", "https://www.wrangellsentinel.com/stories/nonresidents-held-almost-23-of-alaska-jobs-in-2024-second-highest-since-1992,50172"),
        src("APFC, 2025 Annual Report", "https://fliphtml5.com/weyac/yojf/APFC_2025_Annual_Report_(old)/"),
        src("Alaska DOR, 2024 Permanent Fund Dividend Annual Report", "https://dor.alaska.gov/docs/permanentfunddividendlibraries/annual-reports/2024-pfd-annual-report.pdf?sfvrsn=214f2751_1"),
        src("Commonwealth North, Half of Alaska's Recent Growth Came From Washington (ISER)", "https://www.commonwealthnorth.org/half-of-alaskas-recent-growth-came-from-washington/"),
        src("Commonwealth North, Federal Spending Shifts Reshape Alaska's Economic Outlook", "https://www.commonwealthnorth.org/federal-spending-shifts-reshape-alaskas-economic-outlook/"),
        src("DOLWD, Alaska Economic Trends, May 2025 (federal employment)", "https://live.laborstats.alaska.gov/sites/default/files/trends/may25art1_0.pdf"),
        src("IRS Data Book 2025, Table 5", "https://www.irs.gov/pub/irs-pdf/p55b.pdf"),
        src("IRS Data Book 2023, Table 5", "https://www.irs.gov/pub/irs-prior/p55b--2024.pdf"),
        src("AGC of Alaska, 2024 Construction Spending Forecast", "https://rdc.memberclicks.net/assets/Breakfasts/2024/Info%20Sheet%20%202024%20Construction%20Spending%20Forecast.pdf"),
        src("Alaska Business, 2025 Top 49ers", "https://digital.akbizmag.com/issue/october-2025/2025-top-49ers/"),
    ]
    return dict(slug="current-account", group="Macro", title="Current account", row="Macro", status="partial" if m["auto"] else "static",
        lead=f"Alaska is a small open economy: most of what it consumes is shipped in and most of what it produces is sold outside the state. A current account adds up what Alaskans earn from the rest of the world and what they pay out, using the framework countries use for their balance of payments. No official statistic does this for a state, so the balance here is an estimate for {yr}, built line by line, with a range and a confidence grade for each line.",
        body=body, notes=notes, sources=sources,
        tile=tile(value=bn(m["ca"], sign=True), unit=f"annual balance, {yr} estimate",
                  period=f"Jan–Dec {yr} (estimate)", cadence="Yearly", source="Site estimate from BEA, IRS and state data"))


# ---------------------------------------------------------------- front page

ROW_INTRO = {
    "Input costs": "What every business has to buy",
    "Physical volumes": "Throughput that leads official data",
    "Business dynamism": "New firms and who survives",
    "Labor market": "Who is working, and for what",
    "Local cost of living": "Prices where people actually live",
}

# How often a tile's headline figure is published decides its front-page section.
# Real-Time Pulse: at least every two months. Slower-Moving Data: quarterly, yearly
# or irregular figures, which often describe a period a year or more back. The cadence
# shows on the tile, so a tile can't say "Yearly" and sit in the Pulse.
PULSE_CADENCES = ("Daily", "Weekly", "Monthly", "Every 2 months")
BENCH_CADENCES = ("Quarterly", "Twice a year", "Yearly", "Irregular", "Not yet tracked")
MACRO_SLUGS = ("gdp", "personal-income", "current-account")

NAV = ('<nav aria-label="Sections"><a href="/#macro">The Big Picture</a><a href="/#benchmarks">Slower-Moving Data</a><a href="/#pulse">Pulse</a>'
       '<a href="/calendar/">Calendar</a><a href="/sources/">Sources</a></nav>')
FRONT_NAV = NAV.replace('href="/#', 'href="#')
FRONT_START = "<!-- FRONT PAGE (built by scripts/build_pages.py): Real-Time Pulse, then Structural Benchmarks with Macro -->"  # marker only (the order it names is out of date): keep as is, build_front() finds the block by it
FRONT_END = "<!-- /FRONT PAGE -->"


def front_tiles(P):
    """Front-page tiles in topic order."""
    return [p for row in ROW_INTRO for p in P if p.get("row") == row and p.get("front", True)]


def check_vintage(P):
    """Every front-page tile and Macro panel must say what period its number covers, how
    often it's published and where it comes from. The build stops if one doesn't."""
    bad = []
    for p in front_tiles(P) + [p for p in P if p["slug"] in MACRO_SLUGS]:
        t = p.get("tile") or {}
        miss = [k for k in ("period", "cadence", "source") if not t.get(k)]
        if miss:
            bad.append(f"{p['slug']}: no {', '.join(miss)}")
        elif t["cadence"] not in PULSE_CADENCES + BENCH_CADENCES:
            bad.append(f"{p['slug']}: cadence {t['cadence']!r} isn't one of {', '.join(PULSE_CADENCES + BENCH_CADENCES)}")
        elif "{" in t["period"] and not t.get("main"):
            bad.append(f"{p['slug']}: period {t['period']!r} needs a live main series")
    if bad:
        sys.exit("build_pages: every front-page tile needs tile(period=..., cadence=..., source=...):\n  " + "\n  ".join(bad))


def vintage_html(t):
    """The Period / Updates / Source tags. A live tile's period is refilled in the browser
    from its main series (site/js/ind.js, data-pspec + data-pt)."""
    per, live = t["period"], ""
    if "{" in per:
        d, f = spec_date(t["main"])
        live = f' data-pspec="{spec_attr(t["main"])}" data-pt="{E(per)}"'
        per = fill_period(per, d, f)
    return ('<span class="vint">'
            f'<span class="vr"><span class="vk">Period</span> <span class="vv vp"{live}>{E(per or "—")}</span></span>'
            f'<span class="vr"><span class="vk">Updates</span> <span class="vv">{E(t["cadence"])}</span></span>'
            f'<span class="vr"><span class="vk">Source</span> <span class="vv">{E(t["source"])}</span></span></span>')


def tile_html(p, it=None, order=0, now=None):
    """One front-page tile. data-at is when its data last changed (from whats_new);
    site/js/feed.js uses it, with the visitor's own history, to order and light tiles."""
    t = p["tile"]
    data = {k: t[k] for k in ("main", "chg") if t.get(k)}
    attr = f' data-tile="{spec_attr(data)}"' if t.get("main") else ""
    val = E(t["value"]) if t.get("value") else "—"
    na = "" if t.get("value") else " na"
    at_ = it["at"] if it else ""
    means = ""
    if it:
        means = it["means"] if it["title"] == p["title"] else f'{it["title"]}: {it["means"]}'
    fresh, when = "", ""
    if at_ and now:
        t_at = datetime.strptime(at_, "%Y-%m-%dT%H:%MZ").replace(tzinfo=timezone.utc)
        if now - t_at < timedelta(days=7):
            fresh, when = " fresh", f"Updated {t_at.strftime('%b')} {t_at.day}"
    return (f'<a class="tile{fresh}" href="/{p["slug"]}/"{attr} data-slug="{E(p["slug"])}" data-at="{E(at_)}" data-ord="{order}">'
            f'<span class="top"><span class="topic">{E(p.get("kick") or p["row"])}</span><span class="when" data-when>{E(when)}</span></span>'
            f'<span class="lbl">{E(p["title"])}</span>'
            f'<span class="val{na}" data-v>{val}</span><span class="cmp" data-c>{E(t.get("change") or "")}</span>'
            + (f'<span class="means">{E(means)}</span>' if means else "")
            + (f'<span class="unit">{E(t["unit"])}</span>' if t.get("unit") else "")
            + vintage_html(t) + "</a>")


def tile_item(p, items):
    """The newest whats_new item that counts as new data for this tile: any item on its
    page, or only the keys in its track list. track keeps a tile's "Updated" label and
    takeaway on the figure its Period tag describes: AMHS's daily fleet status doesn't
    light up its 2025 ridership, and a quarterly QCEW release doesn't light up monthly
    wage growth. Items arrive newest first; a tie goes to the item named like the tile."""
    track, best = p["tile"].get("track"), None
    for it in items:
        if it["slug"] != p["slug"] or (track and it["key"] not in track):
            continue
        if best is None:
            best = it
        elif it["at"] == best["at"] and best["title"] != p["title"] and it["title"] == p["title"]:
            best = it
    return best


def feed_html(tiles, items, now, fid):
    """One section's tiles in a filled grid, built with this week's updates first, then
    topic order. feed.js reorders each grid per visitor: new since their last visit, then
    the past seven days newest first, then the rest in topic order."""
    newest = {p["slug"]: tile_item(p, items) for p in tiles}
    week = lambda p: (newest.get(p["slug"]) or {}).get("at", "")
    cut = (now - timedelta(days=7)).strftime("%Y-%m-%dT%H:%MZ")
    order = {p["slug"]: i for i, p in enumerate(tiles)}
    recent = sorted([p for p in tiles if week(p) > cut], key=week, reverse=True)
    rest = [p for p in tiles if week(p) <= cut]
    body = "".join(tile_html(p, newest.get(p["slug"]), order[p["slug"]], now) for p in recent + rest)
    return f'<div class="feed" id="{fid}">{body}</div>'


def front_html(P):
    now = datetime.now(timezone.utc)
    items = whats_new.build()
    tiles = front_tiles(P)
    pulse = [p for p in tiles if p["tile"]["cadence"] in PULSE_CADENCES]
    bench = [p for p in tiles if p["tile"]["cadence"] in BENCH_CADENCES]
    return f"""{FRONT_START}
{macro_html(P)}

<section id="benchmarks" class="zone bench" aria-labelledby="h-bench">
  <div class="zone-head">
    <span class="zone-kick">Bigger picture</span>
    <h2 id="h-bench">Slower-Moving Data</h2>
  </div>
  {feed_html(bench, items, now, "feed-bench")}
</section>

<section id="pulse" class="zone pulse" aria-labelledby="h-pulse">
  <span id="latest" class="anchor"></span>
  <div class="zone-head">
    <span class="zone-kick"><i class="dot" aria-hidden="true"></i>Live flow</span>
    <h2 id="h-pulse">Real-Time Pulse</h2>
    <p>Figures that come out daily, weekly, monthly or every two months: how Alaska's economy is moving now.</p>
  </div>
  {feed_html(pulse, items, now, "feed-pulse")}
</section>
{FRONT_END}"""


def macro_panel(slug, P, big=False):
    """One Macro panel: the homepage's version, or (big=True) the larger one that opens
    the panel's own page, with a taller chart, the stats beside it, and no link back to itself."""
    T = {p["slug"]: p["tile"] for p in P if p["slug"] in MACRO_SLUGS}
    h = 300 if big else 200
    sub = lambda label, spec: f'<div class="stat" data-spec="{spec_attr(spec)}"><b>—</b><span data-t="{E(label)}">{E(label)}</span></div>'
    fixed = lambda value, label: f'<div class="stat"><b>{E(value)}</b><span>{E(label)}</span></div>'
    if slug == "gdp":
        kick, title = "Output", "Gross domestic product"
        head = f"""<div class="headline stat" data-spec="{spec_attr(T["gdp"]["main"])}"><b>—</b><span data-t="Real GDP growth, {{date}}, annual rate">Real GDP growth, annual rate</span></div>
      <div class="split">
        <div class="stat" data-spec="{spec_attr({"file": "gdp", "series": "AK_NONOIL_RQGSP", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True})}"><b>—</b><span data-t="Non-oil GDP growth, {{date}}">Non-oil GDP growth</span></div>
        <div class="stat" data-spec="{spec_attr({"file": "gdp", "series": "AKMINRQGSP", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True})}"><b>—</b><span data-t="Oil &amp; gas GDP growth, {{date}}">Oil &amp; gas GDP growth</span></div>
      </div>"""
        fig = chart("Real GDP, Alaska: total, non-oil and oil & gas", "line",
                    [{"file": "gdp", "id": "AKRGSP", "label": "Total", "scale": 0.001},
                     {"file": "gdp", "id": "AK_NONOIL_RGSP", "label": "Non-oil", "scale": 0.001},
                     {"file": "gdp", "id": "AKMINRGSP", "label": "Oil & gas", "scale": 0.001}],
                    "Billions of chained 2017 dollars. Oil & gas is BEA's whole mining sector, so it includes hard-rock mines; non-oil is everything else. Source: BEA.", dec=0, prefix="$", suffix="B", zero=False, height=h)
        subs = [sub("Real GDP, {year}", {"file": "gdp", "series": "AKRGSP", "scale": 0.001, "dec": 1, "prefix": "$", "suffix": "B"}),
                sub("Nominal GDP, {year}", {"file": "gdp", "series": "AKNGSP", "scale": 0.001, "dec": 1, "prefix": "$", "suffix": "B"}),
                sub("Non-oil GDP, {year}", {"file": "gdp", "series": "AK_NONOIL_RGSP", "scale": 0.001, "dec": 1, "prefix": "$", "suffix": "B"}),
                sub("Oil & gas GDP, {year}", {"file": "gdp", "series": "AKMINRGSP", "scale": 0.001, "dec": 1, "prefix": "$", "suffix": "B"}),
                sub("Real growth, {year}", {"file": "gdp", "series": "AKRGSP", "calc": "yoy_pct", "dec": 1, "suffix": "%", "sign": True}),
                sub("Nominal growth, {date}", {"file": "gdp", "series": "AKNQGSP", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True}),
                sub("Oil & gas share", {"file": "gdp", "series": "AKMINRQGSP", "calc": "ratio", "over": {"file": "gdp", "series": "AKRQGSP"}, "scale": 100, "dec": 1, "suffix": "%"}),
                sub("Government share", {"file": "gdp", "series": "AKGOVRQGSP", "calc": "ratio", "over": {"file": "gdp", "series": "AKRQGSP"}, "scale": 100, "dec": 1, "suffix": "%"})]
        more = "GDP page →"
    elif slug == "personal-income":
        kick, title = "Income", "Personal income"
        head = f"""<div class="headline stat" data-spec="{spec_attr(T["personal-income"]["main"])}"><b>—</b><span data-t="Personal income growth, {{date}}, annual rate">Personal income growth, annual rate</span></div>
      <div class="split">
        <div class="stat" data-spec="{spec_attr({"file": "personal-income", "series": "AK_PI_EX_TRANSFERS", "calc": "qgrowth", "dec": 1, "suffix": "%", "sign": True})}"><b>—</b><span data-t="Excluding transfers, {{date}}">Excluding transfers</span></div>
        <div class="stat" data-spec="{spec_attr({"file": "personal-income", "series": "AK_TRANSFERS", "calc": "ratio", "over": {"file": "personal-income", "series": "AKOTOT"}, "scale": 100, "dec": 1, "suffix": "%"})}"><b>—</b><span data-t="Transfers share, incl. PFD, {{date}}">Transfers share, incl. PFD</span></div>
      </div>"""
        fig = chart("Personal income, Alaska: total, market income and transfers", "line",
                    [{"file": "personal-income", "id": "AKOTOT", "label": "Total", "scale": 0.001},
                     {"file": "personal-income", "id": "AK_PI_EX_TRANSFERS", "label": "Market", "scale": 0.001},
                     {"file": "personal-income", "id": "AK_TRANSFERS", "label": "Transfers", "scale": 0.001}],
                    "Billions of dollars, yearly averages of quarterly figures. Market is income excluding transfers: earnings plus dividends, interest and rent. Transfers include the Permanent Fund dividend, Social Security, Medicare and Medicaid. Source: BEA.", agg="mean", dec=0, prefix="$", suffix="B", height=h, **{"from": "1998-01-01"})
        subs = [sub("Personal income, {date}", {"file": "personal-income", "series": "AKOTOT", "scale": 0.001, "dec": 1, "prefix": "$", "suffix": "B"}),
                sub("Per capita, {year}", {"file": "personal-income", "series": "AKPCPI", "prefix": "$"}),
                sub("U.S. per capita, {year}", {"file": "personal-income", "series": "A792RC0A052NBEA", "prefix": "$"}),
                sub("Real per capita, {year}", {"file": "personal-income", "series": "AKRPIPC", "prefix": "$"}),
                sub("Residence adjustment, {date}", {"file": "personal-income", "series": "AKEADJ", "scale": 0.001, "dec": 0, "prefix": "$", "suffix": "M"})]
        more = "Personal income page →"
    else:
        kick, title = "External balance", "Current account"
        ca = ca_model()
        head = f'<div class="headline"><b>{bn(ca["ca"], sign=True)}</b><span>Annual balance, {ca["d"]["year"]} estimate · likely range {bn(ca["lo"], sign=True, dec=0)} to {bn(ca["hi"], sign=True, dec=0)}</span></div>'
        fig = hbar("Current account", [("Goods and services", ca["tb"]), ("Primary income", ca["primary"]), ("Transfers", ca["secondary"]), ("Current account", ca["ca"]), ("Without federal flows", ca["ex_fed"])],
                   f"Billions of dollars, {ca['d']['year']}. Estimate. Bars right of the line are money coming in on balance; bars to the left, money going out.", dec=1, prefix="$", suffix="B", highlight=r"^Current account$")
        subs = [fixed(bn(ca["tb"], sign=True), "Goods & services"), fixed(bn(ca["primary"], sign=True), "Primary income"),
                fixed(bn(ca["secondary"], sign=True), "Transfers"), fixed(bn(ca["ex_fed"], sign=True), "Without federal flows")]
        if big:  # the page's own stat row had this one too, so it moves up here rather than being lost
            subs.append(fixed(bn(ca["fed_net"], sign=True), "Net federal flows"))
        more = "Current account page →"
    sub_html = "\n        ".join(subs)
    if big:
        return f"""<article class="panel big" aria-label="{E(title)} at a glance">
  <div class="big-stats">
      <span class="kick">{E(kick)} · at a glance</span>
      {head}
      {vintage_html(T[slug])}
  </div>
  <div class="big-chart">{fig}</div>
  <div class="sub">
        {sub_html}
  </div>
</article>"""
    return f"""<article class="panel">
      <span class="kick">{E(kick)}</span>
      <h4><a href="/{slug}/">{E(title)}</a></h4>
      {head}
      {vintage_html(T[slug])}
      {fig}
      <div class="sub">
        {sub_html}
      </div>
      <a class="more" href="/{slug}/">{more}</a>
    </article>"""


# Which visual opens a page, when it isn't the first chart in the body. A title picks that
# chart; LEAD_SECTION moves a whole body section up instead, for pages whose main visual
# isn't a chart (the railroad's tonnage-mix bar, the live weather-alert grid).
LEAD_CHART = {"amhs": "Passengers since 1995"}
LEAD_SECTION = {"railroad-freight", "disruptions"}
FIG_RE = re.compile(r'<figure class="chart"[^>]*>.*?</figure>', re.S)


def lead_panel(p):
    """The visual that opens every page outside the Big Picture, ahead of The read: the
    page's homepage tile, larger, beside its main chart, with the page's headline stats in
    a row beneath (the same layout as macro_panel(big=True)). The chart and stats move up
    rather than being repeated. Hand-built pages (custom=True) already open with one."""
    body = [b for b in p.get("body", []) if b]
    if p["slug"] in LEAD_SECTION and body:
        p["body"] = body[1:]
        return f'<div class="lead-sec">{body[0]}</div>'
    want = LEAD_CHART.get(p["slug"])
    fig, at = "", None
    for i, b in enumerate(body):
        for m in FIG_RE.finditer(b):
            if not want or f"<h3>{E(want)}" in m.group(0):
                fig, at = m.group(0), (i, m)
                break
        if fig:
            break
    if at:
        i, m = at
        rest = body[i][:m.start()] + body[i][m.end():]
        # a section left with only its heading goes too: its chart is now at the top
        body[i] = "" if re.fullmatch(r'<section class="sec"><div class="sech">.*?</div></section>', rest, re.S) else rest
        p["body"] = [b for b in body if b]
    t = p["tile"]
    if t.get("main"):
        data = {k: t[k] for k in ("main", "chg") if t.get(k)}
        head = (f'<div class="headline" data-tile="{spec_attr(data)}"><b class="na" data-v>—</b>'
                f'<span class="hchg" data-c>{E(t.get("change") or "")}</span><span>{E(t["unit"])}</span></div>')
        main_attr = f'data-spec="{spec_attr(t["main"])}"'
        subs = [x for x in p.get("stats", []) if main_attr not in x]  # the headline already shows it
    else:
        head = (f'<div class="headline"><b>{E(t.get("value") or "—")}</b>'
                f'<span class="hchg">{E(t.get("change") or "")}</span><span>{E(t["unit"])}</span></div>')
        subs = [x for x in p.get("stats", []) if f"<b>{E(t.get('value') or '')}</b>" not in x]
    p["stats"] = []
    sub = f'<div class="sub">{"".join(subs)}</div>' if subs else ""
    if not fig:  # no chart on the page: the stats go beside the headline instead
        fig, sub = sub, ""
    return f"""<article class="panel big lead" aria-label="{E(p['title'])} at a glance">
  <div class="big-stats">
      <span class="kick">{E(p.get("row") or p["group"])} · at a glance</span>
      {head}
      {vintage_html(t) if t.get("period") else ""}
  </div>
  <div class="big-chart">{fig}</div>
  {sub}
</article>"""


def macro_html(P):
    panels = "\n    ".join(macro_panel(s, P) for s in MACRO_SLUGS)
    return f"""<section id="macro" class="zone macro-zone" aria-labelledby="h-macro">
  <div class="zone-head">
    <span class="zone-kick">The whole state</span>
    <h2 id="h-macro">The Big Picture</h2>
    <p>The state as a whole: what it produces, what its residents earn, and what it earns from and pays to the outside world.</p>
  </div>
  <div class="macro-block">
    <div class="macro">
    {panels}
    </div>
  </div>
</section>"""


FRONT_CSS = """
a.tile{text-decoration:none;color:inherit}
.panel h3 a{color:var(--ink);text-decoration:none} .panel h3 a:hover{text-decoration:underline}
.headline.stat{display:flex;flex-wrap:wrap;align-items:baseline;gap:6px 14px}
.headline b.na,.sub b.na,.split b.na{color:var(--rule)}
.split{display:grid;grid-template-columns:1fr 1fr;gap:12px;margin-top:4px}
.split .stat{display:flex;flex-direction:column;gap:2px}
.split .stat b{font-family:var(--display);font-size:28px;line-height:1.1;font-variant-numeric:tabular-nums;color:var(--ink)}
.split .stat span{font-size:12.5px;color:var(--muted)}
.panel .legend{display:flex;flex-wrap:wrap;gap:14px;font-size:12.5px;color:var(--muted);margin-top:4px}
.panel .legend i{display:inline-block;width:14px;height:3px;vertical-align:middle;margin-right:6px}
.sub .stat{padding:10px 12px 10px 0;border-bottom:1px solid var(--rule);display:flex;flex-direction:column}
.sub .stat b{font-family:var(--display);font-size:20px;font-variant-numeric:tabular-nums}
.sub .stat span{font-size:12.5px;color:var(--muted)}
.chartph{height:200px;border:1px dashed var(--rule);border-radius:4px;display:flex;align-items:center;justify-content:center;color:var(--muted);font-size:13px;background:var(--tile)}
.panel figure.chart{margin:0;height:auto;border:0;background:none;display:block} figure.chart h3{display:none} figure.chart svg{width:100%;height:auto;display:block}
.sub .stat b{color:var(--ink)}
figure.chart figcaption{font-size:12px;color:var(--muted)}
.feed{display:grid;grid-template-columns:repeat(auto-fill,minmax(170px,1fr));grid-auto-flow:row dense;gap:10px;margin-top:14px}
.feed .tile{background:rgba(255,255,255,.38);border-color:#D6DDE6;transition:background .2s,border-color .2s}
.feed .tile .lbl{color:var(--muted)} .feed .tile .val{color:#6B7690} .feed .tile .cmp,.feed .tile .meta{color:#8A93A8}
.feed .tile.fresh{background:var(--tile);border-color:#AEB9C8}
.feed .tile.fresh .lbl{color:var(--ink)} .feed .tile.fresh .val{color:var(--ink)} .feed .tile.fresh .cmp,.feed .tile.fresh .meta{color:var(--muted)}
.feed .tile.opened{background:rgba(255,255,255,.38);border-color:#D6DDE6}
.feed .tile.opened .lbl,.feed .tile.opened .val{color:#6B7690}
.tile .top{display:flex;flex-wrap:wrap;justify-content:space-between;align-items:baseline;gap:0 8px;font-size:11px;line-height:1.4;color:#8A93A8;margin-bottom:2px}
.tile .topic{letter-spacing:.06em;text-transform:uppercase;white-space:nowrap;overflow:hidden;text-overflow:ellipsis;max-width:100%}
.tile .when{white-space:nowrap}
.feed .tile.fresh .when{color:var(--ink)}
.tile .means{display:none;font-size:14px;line-height:1.45;color:var(--body);margin:4px 0 2px}
.feed .tile.new{border:2px solid var(--accent);background:var(--tile);padding:11px 13px}
.feed .tile.new .means{display:block}
.feed .tile.new .when{background:var(--accent);color:#fff;font-weight:600;letter-spacing:.04em;padding:1px 7px;border-radius:3px}
.feed .tile.new.opened{border:1px solid #D6DDE6;padding:12px 14px;background:rgba(255,255,255,.38)}
.feed .tile.new.opened .when{background:none;color:#8A93A8}
@media (min-width:600px){.feed .tile.new{grid-column:span 2}}
@media (max-width:599px){.feed .tile.new{grid-column:1/-1}}
.feed-key{display:flex;flex-wrap:wrap;align-items:center;gap:6px 8px;margin:12px 0 0;font-size:12.5px;color:var(--muted)}
/* zones: Macro, then Slower-Moving Data, then Real-Time Pulse */
.zone{display:flex;flex-direction:column;scroll-margin-top:16px}
.anchor{display:block;height:0;overflow:hidden}
.zone-head{display:flex;flex-direction:column;gap:6px;border-bottom:2px solid var(--ink);padding-bottom:12px}
.zone-kick{display:inline-flex;align-items:center;gap:8px;font-size:12px;font-weight:600;letter-spacing:.1em;text-transform:uppercase;color:var(--muted)}
.zone-head h2{font-size:clamp(30px,4.4vw,42px);line-height:1.05}
.zone-head p{margin:0;color:var(--body);font-size:15px;max-width:66ch}
.dot{display:inline-block;width:9px;height:9px;border-radius:50%;background:var(--accent);box-shadow:0 0 0 3px rgba(180,35,24,.16)}
.bench{background:#E1E7EE;border:1px solid #C9D2DE;border-radius:6px;padding:26px clamp(10px,3vw,28px) 30px}
.bench .zone-head{border-bottom-color:#5A6580}
.bench .feed{margin-top:16px}
.macro-block{display:flex;flex-direction:column;gap:16px;margin-top:16px}
.sub-head{display:flex;flex-wrap:wrap;align-items:baseline;justify-content:space-between;gap:4px 24px}
.sub-head h3{font-size:26px;line-height:1.1}
.sub-head p{margin:0;color:var(--body);font-size:14.5px;max-width:60ch}
.macro{grid-template-columns:repeat(auto-fit,minmax(min(100%,340px),1fr))}
.panel h4{font-family:var(--display);font-weight:700;font-size:24px;line-height:1.15;margin:0;text-wrap:balance}
.panel h4 a{color:var(--ink);text-decoration:none} .panel h4 a:hover{text-decoration:underline}
/* period / updates / source tags */
.vk{font-size:9.5px;font-weight:600;letter-spacing:.08em;text-transform:uppercase;color:#6B7690;margin-right:2px}
.tile .unit{font-size:12px;line-height:1.35;color:var(--muted)}
.tile .vint{display:flex;flex-direction:column;gap:1px;margin-top:8px;padding-top:7px;border-top:1px solid #D6DDE6;font-size:11.5px;line-height:1.35}
.tile .vv{color:var(--body)} .tile .vp{font-weight:600;color:var(--ink)}
.feed .tile .unit{color:#8A93A8} .feed .tile .vv{color:#5A6580} .feed .tile .vp{color:#3D4862}
.feed .tile.fresh .unit{color:var(--muted)} .feed .tile.fresh .vv{color:var(--body)} .feed .tile.fresh .vp{color:var(--ink)}
.feed .tile.opened .unit{color:#8A93A8} .feed .tile.opened .vv{color:#5A6580} .feed .tile.opened .vp{color:#3D4862}
.panel .vint{display:flex;flex-wrap:wrap;gap:2px 18px;font-size:13px;line-height:1.45;padding:7px 0;border-top:1px solid var(--rule);border-bottom:1px solid var(--rule)}
.panel .vv{color:var(--ink)} .panel .vp{font-weight:600}
@media (max-width:599px){.feed{grid-template-columns:repeat(2,minmax(0,1fr))}}
"""


def issue_line(today=None):
    """The masthead's date line: the day of the build in Alaska time, so the daily
    refresh moves it forward every morning."""
    today = today or datetime.now(ZoneInfo("America/Anchorage")).date()
    return f'<span class="issue">{today:%A}, {today:%B} {today.day}, {today.year}</span>'


def build_front(P):
    p = SITE / "index.html"
    s = p.read_text()
    s = re.sub(r'<span class="issue">.*?</span>', lambda m: issue_line(), s, count=1, flags=re.S)
    # the separate "What's new" list is gone: its job is done by the tile feeds
    s = re.sub(r'<!-- WHATS NEW[^>]*-->\s*', "", s)
    s = re.sub(r'<section id="new".*?</section>\s*', "", s, count=1, flags=re.S)
    front = front_html(P)
    if FRONT_START in s:
        s = re.sub(re.escape(FRONT_START) + r".*?" + re.escape(FRONT_END), lambda m: front, s, count=1, flags=re.S)
    else:  # older layout: one feed (Latest, or the Micro matrix before it) and then Macro
        s, k = re.subn(r'(?:<!-- (?:LATEST|MICRO)[^>]*-->\s*)?<section id="(?:micro|latest)".*?</section>\s*(?:<!-- MACRO -->\s*)?<section id="macro".*?</section>',
                       lambda m: front, s, count=1, flags=re.S)
        if not k:
            sys.exit("build_pages: can't find the front page's tile sections in site/index.html")
    s = re.sub(r'<nav aria-label="Sections">.*?</nav>', FRONT_NAV, s, count=1, flags=re.S)
    s = re.sub(r"<script>\s*/\* Electricity tile.*?</script>\s*", "", s, flags=re.S)
    if "/js/ind.js" not in s:
        s = s.replace("</body>", '<script src="/js/ind.js"></script>\n</body>')
    if 'src="/js/feed.js"' not in s:
        s = s.replace('<script src="/js/ind.js"></script>', '<script src="/js/ind.js"></script>\n<script src="/js/feed.js"></script>', 1)
    block = "/* front-page tiles (build_pages) */" + FRONT_CSS + "/* end build_pages */"
    if "/* front-page tiles (build_pages) */" in s:
        s = re.sub(r"/\* front-page tiles \(build_pages\) \*/.*?(/\* end build_pages \*/|(?=</style>))", lambda m: block, s, count=1, flags=re.S)
    else:
        s = s.replace("</style>", block + "</style>", 1)
    p.write_text(s)


def build_sources(P):
    """Per-page source lists on /sources/, between PAGE-SOURCES markers."""
    p = SITE / "sources" / "index.html"
    s = p.read_text()
    groups = {}
    for pg in P:
        if pg.get("custom"):
            continue
        groups.setdefault(pg["group"], []).append(pg)
    out = '<!-- PAGE-SOURCES (built by scripts/build_pages.py) -->\n'
    for g, items in groups.items():
        out += f'<section aria-label="{E(g)}"><h2>{E(g)}</h2>'
        for pg in items:
            links = "".join(f'<li><a href="{E(u)}" target="_blank" rel="noopener">{E(n)}</a></li>' for n, u in pg.get("sources", []))
            out += (f'<div class="src" id="{pg["slug"]}"><h3><a href="/{pg["slug"]}/" style="color:inherit">{E(pg["title"])}</a></h3><dl>'
                    f'<dt>Status</dt><dd>{E(status_label(pg))}</dd>'
                    + (f'<dt>Sources</dt><dd><ul style="margin:0;padding-left:18px">{links}</ul></dd>' if links else '<dt>Sources</dt><dd>To be chosen; see the page for what is planned.</dd>')
                    + "</dl></div>")
        out += "</section>"
    out += "\n<!-- /PAGE-SOURCES -->"
    if "<!-- PAGE-SOURCES" in s:
        s = re.sub(r"<!-- PAGE-SOURCES.*?<!-- /PAGE-SOURCES -->", lambda m: out, s, flags=re.S)
    else:
        s = s.replace("<footer>", out + "\n\n<footer>", 1)
    p.write_text(s)


# ---------------------------------------------------------------- terms and privacy
# /terms/: plain-language terms of use and privacy notice. Keep it true to what the site
# does: if you add an analytics script, a cookie, a sign-up form or another outside
# service, update this page in the same change and move TERMS_UPDATED.

TERMS_UPDATED = "December 12, 2026"

TERMS = [
    ("The short version", [
        "Two Cents for Alaska is a free site that collects public data on Alaska's economy. You don't need an account, it sets no cookies, and it runs no advertising or tracking scripts of its own.",
        "The numbers come from public sources and can contain errors, go out of date or be revised. Short summaries labeled “The read” are drafted by an AI model. Nothing here is financial, investment, legal or tax advice. Check the original source before you rely on a figure.",
    ]),
    ("What the site keeps about you", [
        "Nothing on a server. There are no accounts, no comment forms and no cookies.",
        "Your own browser remembers a few things in its local storage so the front page can show what is new since your last visit: when you last visited, and which pages you have opened and when. That information stays on your device and is never sent to the site or anyone else. Clearing your browser's site data removes it.",
    ]),
    ("Outside services your browser connects to", [
        ["Cloudflare hosts the site. Like any web host, it receives the standard details of each request, such as your IP address, browser type and the page you asked for, and it may give the site owner traffic totals (for example, how many visits a page had), not information about you personally. See ",
         ("Cloudflare's privacy policy", "https://www.cloudflare.com/privacypolicy/"), "."],
        ["Google Fonts supplies the typefaces. Loading them sends your IP address and browser details to Google. See ",
         ("Google's privacy notes for Google Fonts", "https://developers.google.com/fonts/faq/privacy"), "."],
        ["The Disruptions page asks the National Weather Service (api.weather.gov) for the weather alerts in effect right now, directly from your browser."],
        ["Pages link to many outside sites, mostly government agencies. Those sites have their own terms and privacy practices."],
    ]),
    ("The daily email brief", [
        ["The site has a daily email brief, sent through Buttondown, an email newsletter service. If you are on the list, Buttondown stores your email address and sends the brief on the site's behalf. Your address is used only to send the brief. It is not sold or shared with anyone else. Every email has an unsubscribe link. Buttondown may record whether an email was opened or a link was clicked; see ",
         ("Buttondown's privacy policy", "https://buttondown.com/legal/privacy"), "."],
        ["The brief is drafted by Claude, an AI model, from the figures on the site, and says so at the bottom of each email."],
    ]),
    ("AI-drafted summaries", [
        "AI tools help gather the data, write the code and draft the text on this site. The short summaries labeled “The read” are drafted by Claude, an AI model made by Anthropic, from each page's own figures, and each one is labeled with the date it was drafted.",
        "Before a summary is published, a script checks that every number in it matches the page's data. The wording is not reviewed by a person each day, so a summary can still describe a figure imprecisely, leave out context or emphasize the wrong thing. The charts, tables and source links on each page are the reference; the summary is a reading aid.",
    ]),
    ("About the data", [
        ["Every figure comes from public sources, listed on each page and on the ",
         ("Sources", "/sources/"), " page with how it is calculated and how often it updates."],
        ["Agencies revise their numbers, sometimes by a lot, and this site may show a figure before or after a revision. Some figures are entered by hand from reports and update only when someone gets to them. Some measures, such as indexes and per-person figures, are this site's own calculations from public data. Data feeds also break: a page can show stale numbers if a source changes its format or goes offline."],
        ["If you spot an error, the original source is the authority. Corrections are welcome; see ",
         ("About this site", "/sources/#about"), " for who runs the site."],
    ]),
    ("No advice, no warranty", [
        "This site is for general information only. It is not financial, investment, legal, tax or professional advice, and it is not a recommendation to buy, sell or do anything. Make your own decisions and talk to a qualified professional where it matters.",
        "The site is provided as is, without warranties of any kind, including accuracy, completeness, timeliness or fitness for a particular purpose. To the extent the law allows, the site's owner is not liable for any loss or damage that comes from using it or relying on it.",
    ]),
    ("Using what you find here", [
        "You are welcome to quote, link to and share what you find here. When you use a figure, please cite the original public source it comes from; a mention of Two Cents for Alaska is appreciated. Don't present the site's text as your own or imply that the site endorses you.",
        "Please don't overload the site with automated requests. The data files are small and update at most daily.",
    ]),
    ("Children", [
        "The site is not directed at children and does not knowingly collect information from anyone, children included.",
    ]),
    ("Changes", [
        "If the site starts doing something new with information, such as adding analytics or a sign-up form, this page will be updated first, and the date at the top will change.",
    ]),
]

TERMS_CSS = """
.terms{display:flex;flex-direction:column;gap:30px;max-width:76ch}
.terms section{display:flex;flex-direction:column;gap:10px}
.terms h2{font-size:24px;border-bottom:2px solid var(--ink);padding-bottom:6px}
.terms p{margin:0;color:var(--body)}
.terms ul{margin:0;padding-left:20px;display:flex;flex-direction:column;gap:8px;color:var(--body)}
"""


def terms_text(part):
    if isinstance(part, str):
        return E(part)
    out = ""
    for x in part:
        out += f'<a href="{E(x[1])}"' + ('' if x[1].startswith("/") else ' target="_blank" rel="noopener"') + f">{E(x[0])}</a>" if isinstance(x, tuple) else E(x)
    return out


def build_terms():
    secs = ""
    for title, paras in TERMS:
        lists = any(isinstance(x, list) for x in paras) and title.startswith("Outside")
        body = ("<ul>" + "".join(f"<li>{terms_text(x)}</li>" for x in paras) + "</ul>") if lists else "".join(f"<p>{terms_text(x)}</p>" for x in paras)
        secs += f"<section><h2>{E(title)}</h2>{body}</section>\n"
    html_ = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Terms and privacy · Two Cents for Alaska</title>
<meta name="description" content="What Two Cents for Alaska collects (almost nothing), the outside services it uses, how AI-drafted summaries are made, and the limits of the data.">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Instrument+Sans:wght@400;500;600&display=swap">
<style>{CSS}{TERMS_CSS}</style>
</head>
<body>
<!-- Built by scripts/build_pages.py (TERMS). Edit it there, not this file. -->
<div class="wrap">
<header class="mast">
  {NAV}
  <a class="name" href="/">Two Cents for Alaska</a>
</header>
<div class="head">
  <span class="kick">About this site</span>
  <h1>Terms and privacy</h1>
  <p class="lead">What this site collects, which outside services it uses, how its AI-drafted text is made and what you can and can't rely on. Last updated {E(TERMS_UPDATED)}.</p>
</div>
<div class="terms">
{secs}</div>
<footer>Built from public data. <a href="/sources/">All sources</a> · <a href="/terms/">Terms and privacy</a> · <a href="/">Front page</a></footer>
</div>
</body>
</html>
"""
    out = SITE / "terms" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_)


# ---------------------------------------------------------------- release calendar
# /calendar/: the big releases coming up for the Slower-Moving Data section (state GDP,
# home prices, population and migration), modeled on Econvitals' release calendar but
# forward-looking only and with nothing from the Real-Time Pulse. Dates are hand-kept in
# data/manual/calendar.json. Which rows are past is decided in the browser (Alaska time),
# since a build can be a day or more old, so past releases drop off by themselves.
# Every dated release also goes to calendar/releases.ics.

AK_TZ = ZoneInfo("America/Anchorage")
ET_TZ = ZoneInfo("America/New_York")
WEEKDAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]

CAL_CSS = """
.cal-tools{display:flex;flex-wrap:wrap;gap:6px 22px;font-size:14px}
table.cal{font-size:15px}
table.cal td{vertical-align:top;padding:10px 12px}
table.cal td.dt{white-space:nowrap;font-weight:600;color:var(--ink);width:1%}
table.cal td.dt .tm{display:block;font-weight:400;font-size:12px;color:var(--muted)}
table.cal td.dt.nd{font-weight:500;color:var(--muted);white-space:normal;min-width:120px}
table.cal td.rn b{display:block;color:var(--ink)}
table.cal td.rn .pub{display:block;font-size:12.5px;color:var(--muted)}
table.cal td.rn .nt{display:block;font-size:12.5px;color:var(--body);margin-top:2px}
table.cal td.per{white-space:nowrap;color:var(--body)}
table.cal td.ms a{color:var(--ink);text-decoration:none;border-bottom:1px solid var(--rule)} table.cal td.ms a:hover{border-color:var(--accent)}
table.cal td.lst{white-space:nowrap;color:var(--body)} table.cal td.lst b{color:var(--ink)} table.cal td.lst small{display:block;color:var(--muted);font-size:12px}
table.cal sup{color:var(--accent);font-weight:700}
table.cal tbody.mh td{padding:22px 12px 6px;border-bottom:1px solid var(--ink);font-family:var(--display);font-size:20px;font-weight:700;color:var(--ink)}
table.cal tbody.mh:first-of-type td{padding-top:10px}
table.cal tbody.rel.is-today td{background:#FFFFFF} table.cal tbody.rel.is-today td.dt:after{content:"Today";display:block;font-size:11px;letter-spacing:.1em;text-transform:uppercase;color:var(--accent)}
table.cal .gone{display:none}
@media (max-width:699px){
.tbl:has(table.cal){border-top:none}
table.cal thead{display:none}
table.cal,table.cal tbody,table.cal tr,table.cal td{display:block}
table.cal td{padding:0;border:none!important}
table.cal tbody.rel{border-bottom:1px solid var(--rule);padding:12px 0}
table.cal tbody.rel tr{display:grid;grid-template-columns:1fr auto;grid-template-areas:"dt dt" "rn rn" "ms lst" "per lst";column-gap:12px;row-gap:2px}
table.cal td.dt{grid-area:dt;width:auto} table.cal td.dt .tm{display:inline;margin-left:8px}
table.cal td.rn{grid-area:rn;margin-bottom:4px}
table.cal td.ms{grid-area:ms;font-size:13.5px} table.cal td.per{grid-area:per;font-size:12.5px;color:var(--muted)}
table.cal td.per:before{content:"Covers "} table.cal td.lst{grid-area:lst;text-align:right;font-size:13.5px}
table.cal tbody.mh td{padding:20px 0 6px;border-bottom:1px solid var(--ink)!important}
table.cal .gone{display:none}
}
"""


def cal_series(line):
    s = (load(line["file"]).get("series") or {}).get(line["series"]) or {}
    return s.get("dates", []), s.get("values", [])


def cal_figure(line, idx, values, d):
    """The line's figure for data date d, or None when the file can't give it."""
    i = idx.get(d)
    if i is None or values[i] is None:
        return None
    v, calc = values[i], line.get("calc")
    if calc == "yoy_pct":
        j = idx.get(year_ago(d))
        return (v / values[j] - 1) * 100 if j is not None and values[j] else None
    if calc == "qgrowth":
        return ((v / values[i - 1]) ** 4 - 1) * 100 if i > 0 and values[i - 1] else None
    return v * line.get("scale", 1)


def cal_period(d, freq):
    if not d:
        return ""
    if freq == "quarter":
        return f"Q{(int(d[5:7]) - 1) // 3 + 1} {d[:4]}"
    if freq == "year":
        return "July " + d[:4]
    return month(d)


def cal_last(line, freq):
    """(value, period) of the newest reading the data file holds for a line."""
    dates, values = cal_series(line)
    idx = {d: i for i, d in enumerate(dates)}
    for d in reversed(dates):
        v = cal_figure(line, idx, values, d)
        if v is not None:
            return fnum(v, line.get("dec", 0), line.get("prefix", ""), line.get("suffix", ""), line.get("sign", False)), cal_period(d, line.get("freq", freq))
    return "", ""


def ak_time(day, et):
    """'4:30 a.m.' Alaska time for a release at hh:mm Eastern on that day."""
    h, m = (int(p) for p in et.split(":"))
    t = datetime(*(int(p) for p in day.split("-")), h, m, tzinfo=ET_TZ).astimezone(AK_TZ)
    return f"{t.hour % 12 or 12}:{t.minute:02d} {'a.m.' if t.hour < 12 else 'p.m.'}"


def cal_items(C, P):
    """Every release in calendar.json, dated or not, in calendar order."""
    tiles = {p["slug"]: p.get("tile") or {} for p in P}

    def last_for(x, freq="quarter"):
        if x.get("line"):
            return cal_last(x["line"], freq)
        t = tiles.get(x["slug"], {})
        return (t.get("value") or "", t.get("period") or "") if t.get("value") else ("", "")

    items = []
    for r in C.get("releases", []):
        lv, lp = last_for(r, r["freq"])
        for x in r["dates"]:
            items.append(dict(date=x["date"], month=x["date"][:7], expected=x.get("expected", False), when="",
                              name=r["name"], publisher=r["publisher"], url=r["url"], time_et=r.get("time_et"),
                              covers=cal_period(x["period"], r["freq"]), note=x.get("note", ""), slug=r["slug"],
                              what=r["what"], last=lv, last_per=lp, period=x["period"], rid=r["id"]))
    for u in C.get("undated", []):
        lv, lp = last_for(u)
        items.append(dict(date=None, month=u["month"], expected=False, when=u["when"], name=u["name"],
                          publisher=u["publisher"], url=u["url"], time_et=None, covers=u.get("covers", ""),
                          note=u.get("note", ""), slug=u["slug"], what=u["what"], last=lv, last_per=lp, rid=u["name"]))
    items.sort(key=lambda x: (x["month"], x["date"] or "9999", x["time_et"] or "99:99", x["name"]))
    return items


def cal_row(x):
    if x["date"]:
        dt = Date.fromisoformat(x["date"])
        star = '<sup title="Expected date, not yet confirmed by the publisher">*</sup>' if x["expected"] else ""
        tm = f'<span class="tm">{ak_time(x["date"], x["time_et"])}</span>' if x["time_et"] else ""
        dcell = f'<td class="dt">{WEEKDAY[dt.weekday()]} {MON[dt.month - 1]} {dt.day}{star}{tm}</td>'
        attrs = f'data-date="{x["date"]}" data-month="{x["month"]}"'
    else:
        dcell = f'<td class="dt nd">{E(x["when"])}</td>'
        attrs = f'data-month="{x["month"]}"'
    note = f'<span class="nt">{E(x["note"])}</span>' if x["note"] else ""
    last = (f'<b>{E(x["last"])}</b><small>{E(x["last_per"])}</small>') if x["last"] else ""
    return (f'<tbody class="rel" {attrs} data-rid="{E(x["rid"])}"><tr>{dcell}'
            f'<td class="rn"><b>{E(x["name"])}</b><span class="pub">{E(x["publisher"])}</span>{note}</td>'
            f'<td class="per">{E(x["covers"])}</td>'
            f'<td class="ms"><a href="/{x["slug"]}/">{E(x["what"])}</a></td>'
            f'<td class="lst">{last}</td></tr></tbody>')


def cal_ics(items):
    """Every dated release as an iCalendar feed."""
    def esc(s):
        return s.replace("\\", "\\\\").replace(";", "\\;").replace(",", "\\,").replace("\n", "\\n")
    out = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//Two Cents for Alaska//Release calendar//EN",
           "CALSCALE:GREGORIAN", "METHOD:PUBLISH", "X-WR-CALNAME:Big Alaska data releases (Two Cents for Alaska)",
           "X-WR-TIMEZONE:America/Anchorage"]
    for x in items:
        if not x["date"]:
            continue
        d = x["date"].replace("-", "")
        ev = ["BEGIN:VEVENT", f"UID:{x['rid']}-{d}@twocentsforalaska.org", f"DTSTAMP:{d}T000000Z"]
        if x["time_et"]:
            h, m = (int(p) for p in x["time_et"].split(":"))
            t = datetime(*(int(p) for p in x["date"].split("-")), h, m, tzinfo=ET_TZ).astimezone(timezone.utc)
            ev += [f"DTSTART:{t:%Y%m%dT%H%M%SZ}", "DURATION:PT30M"]
        else:
            nxt = (Date.fromisoformat(x["date"]) + timedelta(days=1)).isoformat().replace("-", "")
            ev += [f"DTSTART;VALUE=DATE:{d}", f"DTEND;VALUE=DATE:{nxt}", "TRANSP:TRANSPARENT"]
        desc = x["publisher"] + ". " + (x["note"] + ". " if x["note"] else "") + "https://twocentsforalaska.org/calendar/"
        ev += [f"SUMMARY:{esc(x['name'] + ': ' + x['covers'] + (' (expected date)' if x['expected'] else ''))}",
               f"DESCRIPTION:{esc(desc)}", f"URL:{x['url']}", "END:VEVENT"]
        out += ev
    out.append("END:VCALENDAR")
    return "\r\n".join(out) + "\r\n"


def build_calendar(P):
    C = manual("calendar")
    if not C:
        return
    items = cal_items(C, P)
    today = datetime.now(AK_TZ).date().isoformat()
    body, cur = [], None
    for x in items:
        if x["month"] < today[:7] or (x["date"] and x["date"] < today):
            continue  # already past at build time; the browser drops later ones too
        if x["month"] != cur:
            cur = x["month"]
            body.append(f'<tbody class="mh" data-month="{cur}"><tr><td colspan="5">{MONTHS_FULL[int(cur[5:7]) - 1]} {cur[:4]}</td></tr></tbody>')
        body.append(cal_row(x))
    srcs, seen = [], set()
    for r in C.get("releases", []) + C.get("undated", []):
        if r["url"] not in seen:
            seen.add(r["url"])
            srcs.append(f'<li><a href="{E(r["url"])}" target="_blank" rel="noopener">{E(r["publisher"])}</a></li>')
    notes = [
        "This calendar lists only the big releases behind the Slower-Moving Data section. The monthly, weekly and daily figures in the Real-Time Pulse are left off.",
        "Where a release has no date yet, the timing shown is based on past years. It changes here once the publisher posts a day.",
        "Census and the state each estimate Alaska's population, and the two differ a little: for July 2025, 737,270 from Census and 738,737 from the state. The site's migration figures use the state's numbers.",
        "Last reading is the newest figure on the site, shown beside the next release of each series. Times are Alaska time.",
    ]
    if any(x["expected"] for x in items):
        notes.insert(1, "<sup>*</sup> The date follows the publisher's usual schedule and is not yet confirmed.")
    html_ = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width,initial-scale=1,viewport-fit=cover">
<title>Release calendar · Two Cents for Alaska</title>
<meta name="description" content="The big Alaska data releases coming up: state GDP, home prices, population and migration, with dates and Alaska times.">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="alternate" type="text/calendar" title="Big Alaska data releases" href="/calendar/releases.ics">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="stylesheet" href="https://fonts.googleapis.com/css2?family=Fraunces:opsz,wght@9..144,500;9..144,700&family=Instrument+Sans:wght@400;500;600&display=swap">
<style>{CSS}{CAL_CSS}</style>
</head>
<body>
<!-- Built by scripts/build_pages.py from data/manual/calendar.json. Edit those, not this file. -->
<div class="wrap">
<header class="mast">
  {NAV}
  <a class="name" href="/">Two Cents for Alaska</a>
</header>
<div class="head">
  <span class="kick">Calendar</span>
  <h1>Release calendar</h1>
  <p class="lead">The big releases coming up for Alaska's economy over the next year: state GDP, home prices, and population and migration.</p>
  <div class="cal-tools"><a href="/calendar/releases.ics">Add these dates to your calendar (.ics)</a></div>
</div>
<section class="sec" aria-label="Upcoming releases">
  <div class="tbl"><table class="cal">
    <thead><tr><th>Date</th><th>Release</th><th>Covers</th><th>Updates</th><th>Last reading</th></tr></thead>
    {"".join(body)}
  </table></div>
</section>
<section class="sec notes"><div class="sech"><h2>Notes</h2></div><ul>{"".join(f"<li>{n}</li>" for n in notes)}</ul></section>
<section class="sec sources"><div class="sech"><h2>Release schedules</h2></div><ul>{"".join(srcs)}</ul></section>
<footer>Built from public data. <a href="/sources/">All sources</a> · <a href="/terms/">Terms and privacy</a> · <a href="/">Front page</a></footer>
</div>
<script>
(function(){{
  var today;
  try {{ today = new Intl.DateTimeFormat("en-CA", {{timeZone: "America/Anchorage"}}).format(new Date()); }}
  catch (e) {{ today = new Date().toISOString().slice(0, 10); }}
  var end = (parseInt(today.slice(0, 4), 10) + 1) + today.slice(4, 7);   // same month next year
  var rows = document.querySelectorAll("table.cal tbody.rel"), seen = {{}}, shown = {{}};
  for (var i = 0; i < rows.length; i++) {{
    var r = rows[i], d = r.getAttribute("data-date"), m = r.getAttribute("data-month");
    if ((d && d < today) || m < today.slice(0, 7) || m > end) {{ r.classList.add("gone"); continue; }}
    if (d === today) r.classList.add("is-today");
    var id = r.getAttribute("data-rid");
    if (shown[id]) {{ var c = r.querySelector("td.lst"); if (c) c.innerHTML = ""; }}
    shown[id] = true;
    seen[m] = true;
  }}
  var heads = document.querySelectorAll("table.cal tbody.mh");
  for (var k = 0; k < heads.length; k++) if (!seen[heads[k].getAttribute("data-month")]) heads[k].classList.add("gone");
}})();
</script>
</body>
</html>
"""
    out = SITE / "calendar" / "index.html"
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(html_)
    (SITE / "calendar" / "releases.ics").write_text(cal_ics(items), newline="")


def sync_footer():
    """Every page's footer links to /terms/. Hand-written pages (front page, Sources,
    Electricity, Railbelt natural gas) keep their own footers; add the link if missing."""
    for p in [SITE / "index.html"] + [SITE / s / "index.html" for s in ("sources", "electricity", "natural-gas")]:
        if p.exists():
            s = p.read_text()
            if 'href="/terms/"' not in s:
                t = s.replace("</footer>", ' · <a href="/terms/">Terms and privacy</a></footer>', 1)
                if t != s:
                    p.write_text(t)


def sync_nav():
    """Hand-written pages (Electricity, Railbelt natural gas, Sources) carry their own copy of
    the masthead nav; keep it the same as the built pages'."""
    for p in [SITE / "sources" / "index.html"] + [SITE / s / "index.html" for s in ("electricity", "natural-gas")]:
        if p.exists():
            s = p.read_text()
            t = re.sub(r'<nav aria-label="Sections">.*?</nav>', NAV, s, count=1, flags=re.S)
            if t != s:
                p.write_text(t)


def main():
    P = pages()
    for p in P:  # every page opens with a visual: a larger copy of its homepage panel or tile
        if p["slug"] in MACRO_SLUGS:
            p["panel"] = macro_panel(p["slug"], P, big=True)
        elif not p.get("custom") and not p.get("panel"):
            p["panel"] = lead_panel(p)
    check_vintage(P)
    mark_health(P)
    n = 0
    for p in P:
        if p.get("custom"):
            continue
        out = SITE / p["slug"] / "index.html"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(page_html(p))
        n += 1
    build_front(P)
    build_sources(P)
    build_calendar(P)
    build_terms()
    sync_footer()
    sync_nav()
    print(f"built {n} pages, the front page and the release calendar")


if __name__ == "__main__":
    main()
