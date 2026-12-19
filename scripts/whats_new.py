"""When each front-page tile last changed, and a sentence on what its newest number
means. The front page orders its tiles by this (see site/js/feed.js).

How "new" is decided
  Every item below watches one series (or one hand-kept figure). The script keeps
  a log in site/data/updates.json of the latest period it has seen for each item
  and the day that period first appeared. When a refresh brings a newer period,
  that moment becomes the item's "updated" time. A tile's updated time is that of
  the newest item pointing at its page (items carry the page's slug), unless the tile
  lists the items that count for it (build_pages.py, tile(track=...)), so a tile only
  lights up when the figure its Period tag describes changes: the AMHS and Railbelt
  natural gas tiles show yearly figures, so their pages' daily items (fleet status,
  heating demand) don't light them up. Daily items (oil, weather alerts, AMHS fleet,
  Anchorage heating demand) update every day.

  On the first run there is no log, so the updated date is taken from the date
  the data file last changed (its "fetched" field), or the hand-kept file's
  as_of date.

The "what it means" sentences are written here from the numbers themselves
(direction, size, comparison with the U.S. or with inflation), so they change
with the data and never need hand-editing. They describe; they don't advise.

Called by build_pages.py, which reruns after every data refresh.
"""
import html
import json
import subprocess
from datetime import date, datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA = ROOT / "site" / "data"
LOG = DATA / "updates.json"
E = html.escape
MON = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
FULL = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"]

_cache = {}


def load(name):
    if name not in _cache:
        p = DATA / f"{name}.json"
        _cache[name] = json.loads(p.read_text()) if p.exists() else {}
    return _cache[name]


def ser(file, sid):
    s = (load(file).get("series") or {}).get(sid)
    return s if s and s.get("dates") else None


def yago(d):
    return str(int(d[:4]) - 1) + d[4:]


def at(s, d):
    try:
        return s["values"][s["dates"].index(d)]
    except (ValueError, TypeError, KeyError):
        return None


def latest_yoy(s, back=6):
    """(date, value, value a year earlier) for the latest period that has one,
    skipping back over gaps such as October 2025 (shutdown)."""
    n = len(s["dates"])
    for i in range(n - 1, max(-1, n - 1 - back), -1):
        p = at(s, yago(s["dates"][i]))
        if p not in (None, 0):
            return s["dates"][i], s["values"][i], p
    return s["dates"][-1], s["values"][-1], None


def period(d, freq):
    if freq == "annual":
        return d[:4]
    if freq == "fiscal":  # Alaska state fiscal year, dated by the June it ends
        return f"FY{d[:4]}"
    if freq == "quarterly":
        return f"Q{(int(d[5:7]) - 1) // 3 + 1} {d[:4]}"
    if freq in ("weekly", "daily"):
        return f"{MON[int(d[5:7]) - 1]} {int(d[8:10])}, {d[:4]}"
    return f"{MON[int(d[5:7]) - 1]} {d[:4]}"


def n(v, dec=0, prefix="", suffix="", sign=False):
    s = ("+" if v > 0 else "−" if v < 0 else "") if sign else ("−" if v < 0 else "")
    return f"{s}{prefix}{abs(v):,.{dec}f}{suffix}"


def pct(a, b):
    return (a / b - 1) * 100


def word(v, up="up", down="down", flat="unchanged", tol=0.05):
    return flat if abs(v) < tol else up if v > 0 else down


# ---------------------------------------------------------------- items
# Each returns None (data missing) or a dict:
#   key, slug, title, date (ISO, the data's period), freq, value, change, means

def payroll():
    s = ser("key-sectors", "Total Nonfarm")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    if p is None:
        return None
    diff, g = v - p, pct(v, p)
    # which industries drove the change
    moves = []
    for sid, x in load("key-sectors")["series"].items():
        if sid in ("Total Nonfarm", "Mining and Logging", "Government", "Trans/Warehouse/Utilities") or not x.get("dates"):
            continue
        a, b = at(x, d), at(x, yago(d))
        if a is not None and b is not None:
            moves.append((a - b, sid))
    moves.sort()
    if diff >= 0 and moves and moves[-1][0] > 0:
        lead = f"{moves[-1][1].lower()} added the most ({n(moves[-1][0], sign=True)})"
    elif moves and moves[0][0] < 0:
        lead = f"{moves[0][1].lower()} lost the most ({n(moves[0][0], sign=True)})"
    else:
        lead = ""
    means = (f"Alaska has {n(abs(diff))} {'more' if diff >= 0 else 'fewer'} payroll jobs than a year earlier, "
             f"a {n(abs(g), 1)}% {'gain' if diff >= 0 else 'drop'}" + (f"; {lead}." if lead else "."))
    return dict(key="payroll", slug="payroll-jobs", title="Payroll jobs", date=d, freq="monthly",
                value=f"{v / 1000:,.1f}k", change=f"{n(diff, sign=True)} y/y", means=means)


def cpi():
    s, us = ser("cost-of-living", "CUURS49GSA0"), ser("cost-of-living", "CUUR0000SA0")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    if p is None:
        return None
    g = pct(v, p)
    u = at(us, d) if us else None
    up = at(us, yago(d)) if us else None
    gu = pct(u, up) if u and up else None
    cats = []
    for sid, x in load("cost-of-living")["series"].items():
        if sid in ("CUURS49GSA0", "CUUR0000SA0", "CUURS49GSA0L1E"):
            continue
        a, b = at(x, d), at(x, yago(d))
        if a and b:
            cats.append((pct(a, b), x["label"].replace("CPI, ", "").replace(", Urban Alaska", "")))
    cats.sort()
    cmp = ""
    if gu is not None:
        gap = g - gu
        cmp = (f", {'faster than' if gap > 0.15 else 'slower than' if gap < -0.15 else 'about the same as'} the U.S. ({n(gu, 1)}%)")
    top = f" The biggest increase was in {cats[-1][1]} ({n(cats[-1][0], 1, sign=True, suffix='%')})." if cats and cats[-1][0] > 0 else ""
    means = f"Prices in Anchorage and the Mat-Su rose {n(g, 1)}% over the year{cmp}.{top}"
    return dict(key="cpi", slug="cpi", title="Urban Alaska CPI", date=d, freq="monthly",
                value=n(g, 1, sign=True, suffix="%"), change="12-month change", means=means)


def wages():
    w, c = ser("labor", "SMU02000000500000003"), ser("cost-of-living", "CUURS49GSA0")
    if not w:
        return None
    d, v, p = latest_yoy(w)
    if p is None:
        return None
    g = pct(v, p)
    real = ""
    if c:
        # latest month with both a wage and a CPI reading, and year-earlier values for both
        for dd in reversed(w["dates"]):
            a, b, ca, cb = at(w, dd), at(w, yago(dd)), at(c, dd), at(c, yago(dd))
            if None not in (a, b, ca, cb):
                r = ((a / b) / (ca / cb) - 1) * 100
                real = (f" After Urban Alaska inflation, real pay was {word(r, 'up', 'down', 'flat', 0.1)}"
                        + (f" {n(abs(r), 1)}%" if abs(r) >= 0.1 else "") + f" in {period(dd, 'monthly')}"
                        + (", so paychecks are gaining buying power." if r >= 0.1 else ", so paychecks are losing buying power." if r <= -0.1 else "."))
                break
    means = f"Average hourly pay for private-sector workers is {word(g)} {n(abs(g), 1)}% from a year earlier, to {n(v, 2, '$')}.{real}"
    return dict(key="wages", slug="wage-growth", title="Wage growth", date=d, freq="monthly",
                value=n(g, 1, sign=True, suffix="%"), change=f"{n(v, 2, '$')}/hr", means=means)


def participation():
    s, us = ser("labor", "LBSSA02"), ser("labor", "CIVPART")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    u = at(us, d) if us else None
    ch = f"{n(v - p, 1, sign=True)} pts y/y" if p is not None else ""
    vs = f"{'above' if v > u else 'below' if v < u else 'equal to'} the U.S. rate of {u:.1f}%" if u else ""
    trend = (f"{'up' if v - p > 0.05 else 'down' if v - p < -0.05 else 'unchanged'} from {p:.1f}% a year earlier" if p is not None else "")
    means = f"{v:.1f}% of Alaskans 16 and older are working or looking for work, " + ", ".join(x for x in (trend, vs) if x) + "."
    return dict(key="lfp", slug="labor-force-participation", title="Labor force participation", date=d, freq="monthly",
                value=f"{v:.1f}%", change=ch, means=means)


def unemployment():
    s, us = ser("labor", "AKUR"), ser("labor", "UNRATE")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    u = at(us, d) if us else None
    gap = f", {abs(v - u):.1f} points {'above' if v > u else 'below'} the U.S." if u is not None and abs(v - u) >= 0.05 else (", the same as the U.S." if u is not None else "")
    move = f"{'up' if v > p else 'down' if v < p else 'unchanged'} from {p:.1f}% a year earlier" if p is not None else ""
    means = f"Alaska's unemployment rate is {v:.1f}%{gap}" + (f", {move}." if move else ".")
    return dict(key="unemp", slug="labor-force-participation", title="Unemployment rate", date=d, freq="monthly",
                value=f"{v:.1f}%", change=f"{n(v - p, 1, sign=True)} pts y/y" if p is not None else "", means=means)


def business_apps():
    s, us = ser("business-formation", "BABATOTALNSAAK"), ser("business-formation", "BABATOTALNSAUS")
    if not s:
        return None
    d = s["dates"][-1]
    y, mm = d[:4], d[5:7]

    def ytd(x, yr):
        return sum(v for dd, v in zip(x["dates"], x["values"]) if dd[:4] == yr and dd[5:7] <= mm)
    a, b = ytd(s, y), ytd(s, str(int(y) - 1))
    if not b:
        return None
    g = pct(a, b)
    cmp = ""
    if us:
        ua, ub = ytd(us, y), ytd(us, str(int(y) - 1))
        if ub:
            gu = pct(ua, ub)
            cmp = f" Nationally, filings are {word(gu)} {n(abs(gu), 1)}%."
    means = (f"Alaskans filed {n(a)} applications to start businesses through {FULL[int(mm) - 1]}, "
             f"{n(abs(g), 1)}% {'more' if g >= 0 else 'fewer'} than a year earlier.{cmp} Applications are an early read on the firms that will open over the next year or two.")
    return dict(key="bizapps", slug="business-applications", title="Business applications", date=d, freq="monthly",
                value=n(a), change=f"{n(g, 1, sign=True, suffix='%')} YTD", means=means)


def electricity():
    s, us = ser("energy", "AK-ALL"), ser("energy", "US-ALL")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    u = at(us, d) if us else None
    ratio = f" That is {v / u:.1f} times the U.S. average of {u:.1f}¢." if u else ""
    ch = f"{word(pct(v, p))} {n(abs(pct(v, p)), 1)}% from a year earlier" if p else ""
    means = f"Alaska's average retail power price was {v:.1f}¢ per kilowatt-hour" + (f", {ch}." if ch else ".") + ratio
    return dict(key="elec", slug="electricity", title="Electricity price", date=d, freq="monthly",
                value=f"{v:.1f}¢", change=f"{n(pct(v, p), 1, sign=True, suffix='%')} y/y" if p else "", means=means)


def gas():
    s, us = ser("natural-gas", "AK-CITYGATE"), ser("natural-gas", "US-CITYGATE")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    u = at(us, d) if us else None
    rel = f" The U.S. city gate price was {n(u, 2, '$')}." if u else ""
    means = (f"Gas utilities in Alaska paid {n(v, 2, '$')} per thousand cubic feet at the city gate"
             + (f", {word(pct(v, p))} {n(abs(pct(v, p)), 1)}% from a year earlier." if p else ".") + rel
             + " The city gate price feeds through to home heating and power bills.")
    return dict(key="gas", slug="natural-gas", title="Natural gas (city gate)", date=d, freq="monthly",
                value=n(v, 2, "$"), change=f"{n(pct(v, p), 1, sign=True, suffix='%')} y/y" if p else "", means=means)


def freight():
    s, idx = ser("freight", "ocean:container"), ser("freight", "idx:total")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    extra = ""
    if idx:
        di, vi, pi = latest_yoy(idx)
        if pi:
            extra = f" The site's all-mode Alaska freight index is {word(pct(vi, pi))} {n(abs(pct(vi, pi)), 1)}% over the same span."
    means = (f"Shipping a groceries trailer from Tacoma to Anchorage costs {n(v, 0, '$')}"
             + (f", {word(pct(v, p))} {n(abs(pct(v, p)), 1)}% from a year earlier." if p else ".")
             + extra + " Freight is built into the shelf price of most goods in the state.")
    return dict(key="freight", slug="freight", title="Freight costs", date=d, freq="monthly",
                value=n(v, 0, "$"), change=f"{n(pct(v, p), 1, sign=True, suffix='%')} y/y" if p else "", means=means)


def home_prices():
    s, us = ser("housing", "AKSTHPI"), ser("housing", "USSTHPI")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    if not p:
        return None
    g = pct(v, p)
    u, up = (at(us, d), at(us, yago(d))) if us else (None, None)
    cmp = f", compared with {n(pct(u, up), 1)}% for the U.S." if u and up else "."
    means = f"Alaska home values rose {n(g, 1)}% over the year on the FHFA index{cmp}" if g >= 0 else f"Alaska home values fell {n(abs(g), 1)}% over the year on the FHFA index{cmp}"
    return dict(key="hpi", slug="home-prices", title="Home prices", date=d, freq="quarterly",
                value=n(g, 1, sign=True, suffix="%"), change="FHFA index, y/y", means=means)


def permits():
    s = ser("housing", "AKBPPRIV")
    if not s:
        return None
    d = s["dates"][-1]
    y, mm = d[:4], d[5:7]
    a = sum(v for dd, v in zip(s["dates"], s["values"]) if dd[:4] == y and dd[5:7] <= mm)
    b = sum(v for dd, v in zip(s["dates"], s["values"]) if dd[:4] == str(int(y) - 1) and dd[5:7] <= mm)
    if not b:
        return None
    g = pct(a, b)
    means = (f"Builders were authorized to start {n(a)} new housing units through {FULL[int(mm) - 1]}, "
             f"{n(abs(g), 1)}% {'more' if g >= 0 else 'fewer'} than the same months last year. Permits are the earliest sign of how much new housing supply is coming.")
    return dict(key="permits", slug="new-housing", title="New housing supply", date=d, freq="monthly",
                value=n(a), change=f"{n(g, 1, sign=True, suffix='%')} YTD", means=means)


def gdp():
    s = ser("gdp", "AKRQGSP")
    if not s or len(s["values"]) < 2:
        return None
    d, v, p = s["dates"][-1], s["values"][-1], s["values"][-2]
    g = ((v / p) ** 4 - 1) * 100
    mining = ser("gdp", "AKMINRQGSP")
    share = ""
    if mining and at(mining, d):
        share = f" Mining, oil and gas made up {at(mining, d) / v * 100:.0f}% of real output."
    means = f"Alaska's real economy {'grew' if g >= 0 else 'shrank'} at a {n(abs(g), 1)}% annual rate in {period(d, 'quarterly')}.{share}"
    return dict(key="gdp", slug="gdp", title="Real GDP", date=d, freq="quarterly",
                value=n(g, 1, sign=True, suffix="%"), change="annual rate", means=means)


def personal_income():
    s = ser("personal-income", "AKOTOT")
    if not s or len(s["values"]) < 2:
        return None
    d, v, p = s["dates"][-1], s["values"][-1], s["values"][-2]
    g = ((v / p) ** 4 - 1) * 100
    tr = ser("personal-income", "AK_TRANSFERS")
    share = ""
    if tr and at(tr, d):
        share = f" Transfers, including the Permanent Fund dividend, were {at(tr, d) / v * 100:.0f}% of the total."
    means = (f"Alaskans' personal income {'grew' if g >= 0 else 'shrank'} at a {n(abs(g), 1)}% annual rate in {period(d, 'quarterly')}, "
             f"to ${v / 1000:,.1f} billion a year.{share}")
    return dict(key="pi", slug="personal-income", title="Personal income", date=d, freq="quarterly",
                value=n(g, 1, sign=True, suffix="%"), change="annual rate", means=means)


def air_freight_price():
    s = ser("air-cargo", "IC1312")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    if not p:
        return None
    g = pct(v, p)
    means = (f"The price of air freight from Asia to the U.S. is {word(g)} {n(abs(g), 1)}% from a year earlier. "
             "Much of that freight stops at Anchorage, so the price is a gauge of demand for ANC's transpacific cargo business.")
    return dict(key="airprice", slug="air-cargo", title="Asia air freight prices", date=d, freq="monthly",
                value=n(g, 1, sign=True, suffix="%"), change="BLS price index, y/y", means=means)


def productivity():
    s = ser("productivity", "IPUZNL000020000")
    if not s or len(s["values"]) < 2:
        return None
    d, v, p = s["dates"][-1], s["values"][-1], s["values"][-2]
    g = pct(v, p)
    o, h = ser("productivity", "IPUZNT010020000"), ser("productivity", "IPUZNL010020000")
    why = ""
    if o and h and at(o, d) and at(o, yago(d)) and at(h, d) and at(h, yago(d)):
        go, gh = pct(at(o, d), at(o, yago(d))), pct(at(h, d), at(h, yago(d)))
        why = f" Output {word(go, 'rose', 'fell', 'held steady')} {n(abs(go), 1)}% while hours worked {word(gh, 'rose', 'fell', 'held steady')} {n(abs(gh), 1)}%."
    means = f"Output per hour in Alaska's private economy {word(g, 'rose', 'fell', 'held steady')} {n(abs(g), 1)}% in {d[:4]}.{why}"
    return dict(key="prod", slug="gdp", title="Labor productivity", date=d, freq="annual",
                value=n(g, 1, sign=True, suffix="%"), change=d[:4], means=means)


def firm_entry():
    s, us = ser("firm-dynamics", "FIRM_ENTRY_RATE-AK"), ser("firm-dynamics", "FIRM_ENTRY_RATE-US")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    u = at(us, d) if us else None
    cmp = f", {'above' if v > u else 'below'} the U.S. rate of {u:.1f}%" if u else ""
    means = f"New employer firms were {v:.1f}% of all Alaska firms in {d[:4]}{cmp}. A higher entry rate means more new competitors and more turnover."
    return dict(key="entry", slug="firm-entry", title="Firm entry rate", date=d, freq="annual",
                value=f"{v:.1f}%", change=f"{n(v - u, 1, sign=True)} pts vs U.S." if u else "", means=means)


def business_licenses():
    a = (load("business-licenses") or load("manual/business-licenses")).get("annual") or {}
    fy, new = a.get("fy") or [], a.get("new") or []
    if len(new) < 2:
        return None
    v, p = new[-1], new[-2]
    g = pct(v, p)
    pre = [x for f, x in zip(fy, new) if f in ("FY2017", "FY2018", "FY2019")]
    vs_pre = ""
    if pre:
        gp = pct(v, sum(pre) / len(pre))
        vs_pre = f" That is {n(abs(gp), 0)}% {'above' if gp > 0 else 'below'} the FY2017–FY2019 average, before the pandemic fee waiver."
    means = f"Alaska issued {n(v)} new business licenses in {fy[-1]}, {word(g, 'up', 'down')} {n(abs(g), 1)}% from {fy[-2]}.{vs_pre}"
    return dict(key="licenses", slug="business-licenses", title="New business licenses", date=f"{fy[-1][2:]}-06-30", freq="fiscal",
                value=n(v), change=f"{n(g, 1, sign=True, suffix='%')} vs {fy[-2]}", means=means)


def firm_exit():
    s, us, en = ser("firm-dynamics", "FIRM_EXIT_RATE-AK"), ser("firm-dynamics", "FIRM_EXIT_RATE-US"), ser("firm-dynamics", "FIRM_ENTRY_RATE-AK")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    u, e = (at(us, d) if us else None), (at(en, d) if en else None)
    cmp = f", against {u:.1f}% nationally" if u else ""
    net = ""
    if e is not None:
        net = f" New firms were {e:.1f}%, so {'more firms closed than opened' if e < v else 'openings outnumbered closings'}."
    means = f"{v:.1f}% of Alaska employer firms closed for good in {d[:4]}{cmp}.{net}"
    return dict(key="exit", slug="firm-exit", title="Firm exit rate", date=d, freq="annual",
                value=f"{v:.1f}%", change=f"{n(v - u, 1, sign=True)} pts vs U.S." if u else "", means=means)


def young_firms():
    s, us = ser("firm-dynamics", "YOUNG_EMP_SHARE-AK"), ser("firm-dynamics", "YOUNG_EMP_SHARE-US")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    u = at(us, d) if us else None
    cmp = f", {'above' if v > u else 'below'} the U.S. share of {u:.1f}%" if u else ""
    means = f"Firms five years old or younger employed {v:.1f}% of Alaska workers in {d[:4]}{cmp}. Young firms account for most net job creation."
    return dict(key="young", slug="young-firms", title="Jobs at young firms", date=d, freq="annual",
                value=f"{v:.1f}%", change=f"{n(v - u, 1, sign=True)} pts vs U.S." if u else "", means=means)


def population():
    s = ser("population", "AKPOP")
    if not s or len(s["values"]) < 2:
        return None
    d, v, p = s["dates"][-1], s["values"][-1] * 1000, s["values"][-2] * 1000
    means = f"The Census Bureau puts Alaska's population at {n(v)} as of July {d[:4]}, {'up' if v >= p else 'down'} {n(abs(v - p))} from a year earlier."
    return dict(key="pop", slug="net-migration", title="Population", date=d, freq="annual",
                value=f"{v / 1000:,.1f}k", change=f"{n(v - p, sign=True)} y/y", means=means)


def postings():
    s, us = ser("job-postings", "AK"), ser("job-postings", "US")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    u = at(us, d) if us else None
    g = pct(v, p) if p else None
    means = (f"Indeed job postings in Alaska are at {v:.0f}% of their February 2020 level"
             + (f", {word(g)} {n(abs(g), 1)}% from a year earlier" if g is not None else "")
             + (f"; nationally the index is {u:.0f}." if u else ".")
             + " Postings move ahead of hiring, so they hint at where payroll jobs are heading.")
    return dict(key="postings", slug="job-postings", title="Job postings", date=d, freq="monthly",
                value=f"{v:.0f}", change=f"{n(g, 1, sign=True, suffix='%')} y/y" if g is not None else "", means=means)


def net_migration():
    rows = (load("migration").get("components") or {}).get("rows") or []
    if not rows:
        return None
    last = rows[-1]
    end = int(last[0][:4]) + 1
    net, nat = last[7], last[4]
    streak = 0
    for r in reversed(rows):
        if r[7] is not None and r[7] < 0:
            streak += 1
        else:
            break
    suf = "th" if 10 <= streak % 100 <= 20 else {1: "st", 2: "nd", 3: "rd"}.get(streak % 10, "th")
    if net < 0:
        means = (f"{n(abs(net))} more people left Alaska than moved in during the year to July {end}, "
                 f"the {streak}{suf} straight year of net out-migration.")
    else:
        means = f"{n(net)} more people moved to Alaska than left during the year to July {end}."
    if nat and net < 0 and nat > abs(net):
        means += f" Births minus deaths ({n(nat, sign=True)}) more than made up for it, so the population still grew."
    return dict(key="netmig", slug="net-migration", title="Net migration", date=f"{end}-01-01", freq="annual",
                value=n(net, sign=True), change=f"year to Jul {end}", means=means)


def weekly_wages():
    q = load("qcew").get("quarter")
    if not q or not q.get("total"):
        return None
    t = q["total"]
    d = f"{q['year']}-{(q['qtr'] - 1) * 3 + 1:02d}-01"
    top = max(q.get("sectors") or [{}], key=lambda x: x.get("wage", 0))
    means = (f"The average job in Alaska paid {n(t['wage'], 0, '$')} a week in Q{q['qtr']} {q['year']}"
             + (f", {word(t['chg_pct'])} {n(abs(t['chg_pct']), 1)}% from a year earlier" if t.get("chg_pct") is not None else "")
             + (f". {top['name']} paid the most among industries BLS reports ({n(top['wage'], 0, '$')})." if top.get("name") else "."))
    return dict(key="qcew", slug="wage-growth", title="Weekly wages (QCEW)", date=d, freq="quarterly",
                value=n(t["wage"], 0, "$"), change=f"{n(t['chg_pct'], 1, sign=True, suffix='%')} y/y" if t.get("chg_pct") is not None else "", means=means)


# ---- tiles that were not tracked before the front page became a feed (Dec 2026).
# Daily tiles (oil, weather alerts, AMHS fleet, Anchorage heating demand) count as
# updated whenever a new day's data lands.

def day_before(s, d, days):
    """Value of the latest observation at least `days` before d."""
    t = date.fromisoformat(d)
    for dd, vv in zip(reversed(s["dates"]), reversed(s["values"])):
        if (t - date.fromisoformat(dd)).days >= days:
            return vv
    return None


def oil():
    s, b = ser("oil", "ANS-WC"), ser("oil", "ANS-BRENT")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    wk = day_before(s, d, 7)
    sp = b["values"][-1] if b else None
    means = (f"Alaska North Slope crude sold for {n(v, 2, '$')} a barrel on {period(d, 'daily')[:-6]}"
             + (f", {word(v - wk, tol=0.005)} {n(abs(v - wk), 2, '$')} from a week earlier" if wk else "")
             + (f", and {n(abs(sp), 2, '$')} {'above' if sp >= 0 else 'below'} Brent." if sp is not None else ".")
             + " The ANS price sets the value of the state's oil royalties and production taxes.")
    return dict(key="oil", slug="north-slope-oil", title="North Slope oil", date=d, freq="daily",
                value=n(v, 2, "$"), change=f"{n(sp, 2, '$', sign=True)} vs. Brent" if sp is not None else "", means=means)


def weather_alerts():
    d = load("disruptions")
    act, s7 = (d.get("active") or {}).get("alerts"), ser("disruptions", "issued7:all")
    if act is None or not s7:
        return None
    k, w = len(act), s7["values"][-1]
    rank = {"Extreme": 0, "Severe": 1, "Moderate": 2}
    worst = sorted(act, key=lambda a: rank.get(a.get("severity"), 3))[:1]
    means = (f"{k} weather alert{'' if k == 1 else 's'} {'is' if k == 1 else 'are'} active at Alaska freight hubs, "
             f"and {w:.0f} {'was' if w == 1 else 'were'} issued in the past seven days."
             + (f" The most serious is a {worst[0]['event'].lower()} for {worst[0]['area']}." if worst and worst[0].get("area") else ""))
    return dict(key="alerts", slug="disruptions", title="Weather and port disruptions", date=s7["dates"][-1], freq="daily",
                value=str(k), change=f"{w:.0f} new in 7 days", means=means)


def amhs_fleet():
    op, ins, act = ser("amhs-fleet", "operating"), ser("amhs-fleet", "in_service"), ser("amhs-fleet", "active_fleet")
    if not op or not act:
        return None
    d, o, a = op["dates"][-1], op["values"][-1], act["values"][-1]
    i = ins["values"][-1] if ins else None
    hit = f" {i - o:.0f} in-service ferr{'y has' if i - o == 1 else 'ies have'} an active disruption notice." if i and i > o else ""
    means = (f"{o:.0f} of the {a:.0f} Alaska Marine Highway ferries that aren't laid up are running today; "
             f"the rest are in the shipyard or out of service." + hit)
    return dict(key="amhs", slug="amhs", title="AMHS fleet", date=d, freq="daily",
                value=f"{o:.0f} of {a:.0f}", change="vessels operating", means=means)


def heating():
    h = load("anchorage-hdd")
    ds, hdd, nm, start = h.get("dates"), h.get("hdd"), h.get("normal"), h.get("season_start")
    if not ds or not hdd or not start:
        return None
    got = [(x, y) for d, x, y in zip(ds, hdd, nm or [None] * len(ds)) if d >= start and x is not None]
    tot = sum(x for x, _ in got)
    norm = sum(y for _, y in got if y is not None)
    rel = pct(tot, norm) if norm else None
    means = (f"Anchorage has logged {n(tot)} heating degree days since July 1"
             + (f", {n(abs(rel), 0)}% {'more' if rel >= 0 else 'fewer'} than normal." if rel is not None else ".")
             + " Colder weather draws more Cook Inlet gas for heat and power.")
    return dict(key="hdd", slug="natural-gas", title="Anchorage heating demand", date=ds[-1], freq="daily",
                value=n(tot), change=f"{n(rel, 0, sign=True, suffix='%')} vs. normal" if rel is not None else "", means=means)


def jobless_claims():
    s = ser("claims", "AKICLAIMS")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    p = day_before(s, d, 364)
    means = (f"Alaskans filed {n(v)} initial unemployment claims in the week ending {period(d, 'weekly')[:-6]}"
             + (f", {word(pct(v, p), tol=0.5)} {n(abs(pct(v, p)), 0)}% from the same week a year earlier." if p else ".")
             + " New claims are the quickest read on layoffs.")
    return dict(key="claims", slug="jobless-claims", title="Jobless claims", date=d, freq="weekly",
                value=n(v), change=f"{n(pct(v, p), 0, sign=True, suffix='%')} y/y" if p else "", means=means)


def rent():
    s, ms = ser("rent", "apt2:anchorage"), ser("rent", "apt2:mat-su")
    if not s:
        return None
    d, v = s["dates"][-1], s["values"][-1]
    p = at(s, yago(d))
    m = at(ms, d) if ms else None
    means = (f"The median two-bedroom apartment in Anchorage rented for {n(v, 0, '$')} in the {d[:4]} survey"
             + (f", {word(pct(v, p))} {n(abs(pct(v, p)), 1)}% from a year earlier." if p else ".")
             + (f" In Mat-Su it was {n(m, 0, '$')}." if m else ""))
    return dict(key="rent", slug="rent", title="Median rent", date=d, freq="annual",
                value=n(v, 0, "$"), change=f"{n(pct(v, p), 1, sign=True, suffix='%')} y/y" if p else "", means=means)


def port_tonnage():
    y = load("port").get("ytd") or {}
    rows, yrs, asof = y.get("rows"), y.get("years"), y.get("as_of")
    if not rows or not yrs or not asof or len(yrs) < 2:
        return None
    cur, prv = sum(r[-1] or 0 for r in rows.values()), sum(r[-2] or 0 for r in rows.values())
    mon = int(asof[5:7])
    span = FULL[0] if mon == 1 else f"January to {FULL[mon - 1]}"
    means = (f"The Port of Alaska handled {n(cur / 1000, 0)} thousand tons in {span} {yrs[-1]}"
             + (f", {word(pct(cur, prv))} {n(abs(pct(cur, prv)), 1)}% from the same months of {yrs[-2]}." if prv else ".")
             + " Most of the state's groceries and goods cross this dock.")
    return dict(key="port", slug="port-tonnage", title="Port of Alaska tonnage", date=asof, freq="monthly",
                value=f"{cur / 1000:,.0f}k", change=f"{n(pct(cur, prv), 1, sign=True, suffix='%')} y/y" if prv else "", means=means)


def railroad():
    r = load("manual/railroad")
    yrs, tons = r.get("years"), r.get("tons")
    if not yrs or not tons:
        return None
    v, p = tons[-1], tons[-2] if len(tons) > 1 else None
    means = (f"The Alaska Railroad hauled {v / 1000:.1f} million tons of freight in {yrs[-1]}"
             + (f", {word(pct(v, p))} {n(abs(pct(v, p)), 0)}% from {yrs[-2]}." if p else "."))
    return dict(key="rail", slug="railroad-freight", title="Alaska Railroad freight", date=f"{yrs[-1]}-01-01", freq="annual",
                value=f"{v / 1000:.1f}M", change=f"{n(pct(v, p), 0, sign=True, suffix='%')} y/y" if p else "", means=means)


def grocery():
    s, al = ser("cost-of-living", "CUURS49GSAF11"), ser("cost-of-living", "CUURS49GSA0")
    if not s:
        return None
    d, v, p = latest_yoy(s)
    if p is None:
        return None
    g = pct(v, p)
    a, ap = (at(al, d), at(al, yago(d))) if al else (None, None)
    means = (f"Grocery prices in urban Alaska were {word(g, 'up', 'down')} {n(abs(g), 1)}% over the 12 months to {period(d, 'monthly')}"
             + (f", against {n(pct(a, ap), 1, sign=True)}% for all prices." if a and ap else "."))
    return dict(key="grocery", slug="grocery-basket", title="Grocery basket", date=d, freq="monthly",
                value=n(g, 1, sign=True, suffix="%"), change="12 months", means=means)


def month_label(s):
    """'Jul 2026' -> '2026-07-01'."""
    try:
        m, y = s.split()[-2:]
        return f"{int(y)}-{MON.index(m[:3]) + 1:02d}-01"
    except (ValueError, AttributeError):
        return None


def anc_cargo():
    h = load("manual/air-cargo").get("half_year") or {}
    per, anc = h.get("periods"), h.get("anc")
    if not per or not anc or len(anc) < 2:
        return None
    v, p, lab = anc[-1], anc[-2], per[-1]
    end = month_label(lab.replace("–", " ").split()[-2] + " " + lab.split()[-1])
    if not end:
        return None
    means = (f"Anchorage's airport handled {v / 1e6:.2f} million metric tons of cargo in {lab}, "
             f"{word(pct(v, p))} {n(abs(pct(v, p)), 1)}% from a year earlier.")
    return dict(key="anccargo", slug="air-cargo", title="ANC air cargo", date=end, freq="monthly",
                value=f"{v / 1e6:.2f}M", change=f"{n(pct(v, p), 1, sign=True, suffix='%')} y/y", means=means)


def airfare():
    m = load("airfare")
    q = m.get("latest_quarter") or {}
    f = q.get("fares") or {}
    anc, us = f.get("ANC"), f.get("US")
    if not anc or not us or not q.get("date"):
        return None
    g = pct(anc, us)
    means = (f"The average domestic trip starting in Anchorage cost {n(anc, 0, '$')} in {q['period']}, "
             f"{n(abs(g), 0)}% {'more' if g >= 0 else 'less'} than the U.S. average of {n(us, 0, '$')}."
             + (f" From Seattle it was {n(f['SEA'], 0, '$')}." if f.get("SEA") else ""))
    return dict(key="airfare", slug="airfare", title="Anchorage airfare", date=q["date"], freq="quarterly",
                value=n(anc, 0, "$"), change=f"{n(g, 0, sign=True, suffix='%')} vs U.S.", means=means)


def nonresident():
    m = load("nonresident-workers") or load("manual/nonresident-workers")
    h = m.get("history") or {}
    ys, ps = h.get("years") or [], h.get("pct_workers") or []
    if len(ps) < 2:
        return None
    v, p = ps[-1], ps[-2]
    tot = m.get("totals") or {}
    t, tp = tot.get(str(ys[-1])) or {}, tot.get(str(ys[-2])) or {}
    if not t.get("nonres_wages"):
        return None
    w, wp = t["nonres_wages"] / 1e9, (tp.get("nonres_wages") or 0) / 1e9
    means = (f"Employers paid ${w:.1f}B in wages to workers who don't live in Alaska in {ys[-1]}"
             + (f", up from ${wp:.1f}B the year before" if wp and w > wp else f", down from ${wp:.1f}B the year before" if wp else "")
             + f", {t['pct_wages']:.1f}% of all wages.")
    fl = load("bea-residence-flows") or {}
    fy = fl.get("years") or []
    if ys[-1] in fy and fl["outflows"][fy.index(ys[-1])] is not None:
        means += (f" BEA's income statistics take out only ${fl['outflows'][fy.index(ys[-1])] / 1e6:.2f}B for people living elsewhere,"
                  " so most of that pay is counted as Alaska residents' income.")
    return dict(key="nonres", slug="nonresident-workers", title="Where the paychecks go", date=f"{ys[-1]}-01-01", freq="annual",
                value=f"${w:.1f}B", change=f"{n(t['pct_wages'], 1)}% of wages", means=means)


def young_costs():
    """Monthly cost for a young worker by area: one-bedroom rent (data/rent.json) + toddler care
    + two trips home a year (data/airfare.json, latest full year), with average pay (QCEW).
    Shared with build_pages.py. Returns (rows, info); rows is empty if an input is missing."""
    m, r, af, qc = load("manual/young-worker"), load("rent"), load("airfare"), load("qcew")
    ly = str(r.get("latest_year") or "")
    det = (r.get("detail") or {}).get(ly) or {}
    a = af.get("annual") or {}
    yrs, nom = a.get("years") or [], a.get("nominal") or {}
    cc = (m.get("childcare") or {}).get("price") or {}
    k = m.get("flights_per_year", 2)
    wages = {b["fips"]: b["wage"] for b in ((qc.get("annual") or {}).get("boroughs") or [])}
    rows = []
    for ar in m.get("areas") or []:
        rent = (((det.get(ar["rent_area"]) or {}).get("Apartment") or {}).get("1") or [None])[0]
        fare = (nom.get(ar["airport"]) or [None])[-1] if yrs else None
        care = cc.get(ar["slug"])
        if not rent or not fare or not care:
            continue
        fl = k * fare / 12
        pay = wages.get(ar["fips"])
        pay_m = pay * 52 / 12 if pay else None
        tot = rent + care + fl
        rows.append(dict(slug=ar["slug"], name=ar["name"], fips=ar["fips"], airport=ar["airport"], rent=rent, care=care, fare=fare, flights=fl,
                         total=tot, no_care=rent + fl, pay=pay_m, share=tot / pay_m * 100 if pay_m else None))
    info = dict(rent_year=ly, fare_year=yrs[-1] if yrs else None, care_year=(m.get("childcare") or {}).get("year"),
                pay_year=(qc.get("annual") or {}).get("year"), flights=k)
    return rows, info



def young_compare():
    """The ten-area comparison on the Young-worker page: the five Alaska areas from young_costs()
    plus the five counties outside Alaska that the most Alaskans move to (manual 'outside').
    Rent here is the ACS one-bedroom median gross rent for every area (data/outside-costs.json),
    because the Alaska rental survey has no national equivalent; childcare for the outside areas
    is each state's own market rate survey (manual 'outside_childcare', None where there is no
    comparable figure, which leaves total and share empty). Returns (rows, info)."""
    home, info = young_costs()
    m, oc = load("manual/young-worker"), load("outside-costs")
    acs = (oc.get("rent") or {}).get("areas") or {}
    fares = (oc.get("fares") or {}).get("airports") or {}
    wages = (oc.get("wages") or {}).get("counties") or {}
    occ = m.get("outside_childcare") or {}
    k = info.get("flights") or m.get("flights_per_year", 2)
    rows = []
    for r in home:
        rent = (acs.get(r["fips"]) or {}).get("rent")
        if not rent:
            continue
        tot = rent + r["care"] + r["flights"]
        rows.append({**r, "rent": rent, "total": tot, "no_care": rent + r["flights"], "outside": False,
                     "share": tot / r["pay"] * 100 if r.get("pay") else None})
    for ar in m.get("outside") or []:
        rent = (acs.get(ar["fips"]) or {}).get("rent")
        fare = fares.get(ar["airport"])
        if not rent or not fare:
            continue
        care = (occ.get(ar["slug"]) or {}).get("price")
        fl = k * fare / 12
        pay = (wages.get(ar["fips"]) or {}).get("wage")
        pay_m = pay * 52 / 12 if pay else None
        tot = rent + care + fl if care else None
        rows.append(dict(slug=ar["slug"], name=ar["name"], county=ar.get("county"), fips=ar["fips"], airport=ar["airport"],
                         rent=rent, care=care, fare=fare, flights=fl, total=tot, no_care=rent + fl, pay=pay_m,
                         share=tot / pay_m * 100 if tot and pay_m else None, outside=True))
    mig = oc.get("migration") or {}
    yrs = mig.get("years") or []
    picked = {a["fips"] for a in m.get("outside") or []}
    skipped = m.get("outside_skipped") or {}
    top = [t["fips"] for t in (mig.get("top") or []) if t["fips"] not in skipped][:len(picked)]
    info = {**info, "acs_year": (oc.get("rent") or {}).get("year"), "out_fare_year": (oc.get("fares") or {}).get("year"),
            "out_pay_year": (oc.get("wages") or {}).get("year"),
            "mig_years": f"{yrs[0]} to {yrs[-1]}" if yrs else "", "mig_top": mig.get("top") or [],
            "mig_changed": bool(top) and set(top) != picked, "mig_picked": picked, "mig_skipped": skipped}
    return rows, info

def young_worker():
    rows, info = young_costs()
    a = next((x for x in rows if x["slug"] == "anchorage"), None)
    if not a:
        return None
    ms = next((x for x in rows if x["slug"] == "mat-su"), None)
    means = (f"A one-bedroom apartment, full-time toddler care and two trips home a year add up to about {n(a['total'], 0, '$')} a month in Anchorage"
             + (f", or {n(a['share'], 0)}% of the area's average pay" if a.get("share") else "")
             + (f". In Mat-Su it's about {n(ms['total'], 0, '$')}." if ms else "."))
    return dict(key="youngcost", slug="young-worker-costs", title="Young-worker cost of living", date=f"{info['rent_year']}-01-01", freq="annual",
                value=n(a["total"], 0, "$"), change=f"{n(a['no_care'], 0, '$')} without childcare", means=means)


def gas_cost():
    """Enstar's gas cost adjustment, the Railbelt natural gas tile's headline; resets each July."""
    rows = (load("manual/natural-gas").get("gca") or {}).get("rows") or []
    if len(rows) < 2:
        return None
    a, b = rows[-1], rows[-2]
    g, y = pct(a["value"], b["value"]), int(a["start"][:4])
    means = (f"Enstar's cost of gas for July {y} to June {y + 1} is {n(a['value'], 2, '$')} per Mcf, "
             f"{word(g)} {n(abs(g), 1)}% from the year before. Enstar passes it through to customers at cost.")
    return dict(key="gca", slug="natural-gas", title="Railbelt natural gas", date=f"{a['start']}-01", freq="annual",
                value=n(a["value"], 2, "$"), change=f"{n(g, 1, sign=True, suffix='%')} from {b['period']}", means=means)


def amhs_traffic():
    """AMHS passengers by calendar year, the AMHS tile's headline."""
    m = load("manual/amhs")
    ys, ps = m.get("years") or [], m.get("passengers") or []
    if len(ps) < 2:
        return None
    v, p = ps[-1], ps[-2]
    g = pct(v, p)
    means = f"Alaska Marine Highway ferries carried {n(v)} passengers in {ys[-1]}, {word(g)} {n(abs(g), 1)}% from {ys[-2]}."
    return dict(key="amhs_traffic", slug="amhs", title="Alaska Marine Highway System", date=f"{ys[-1]}-01-01", freq="annual",
                value=f"{v / 1000:,.0f}K", change=f"{n(g, 1, sign=True, suffix='%')} y/y", means=means)


ITEMS = [payroll, cpi, wages, participation, unemployment, business_apps, electricity, gas, freight,
         home_prices, permits, gdp, personal_income, air_freight_price, firm_entry, business_licenses, firm_exit, young_firms, population, postings, net_migration, weekly_wages,
         oil, weather_alerts, amhs_fleet, heating, jobless_claims, rent, port_tonnage, railroad, grocery, anc_cargo,
         airfare, nonresident, young_worker, gas_cost, amhs_traffic]

# data file behind each item, for the first-run "updated" date
FILE_OF = {"payroll": "key-sectors", "cpi": "cost-of-living", "wages": "labor", "lfp": "labor", "unemp": "labor",
           "bizapps": "business-formation", "elec": "energy", "gas": "natural-gas", "freight": "freight",
           "hpi": "housing", "permits": "housing", "gdp": "gdp", "pi": "personal-income", "airprice": "air-cargo", "prod": "productivity",
           "entry": "firm-dynamics", "licenses": "business-licenses", "pop": "population", "postings": "job-postings",
           "netmig": "migration", "qcew": "qcew",
           "oil": "oil", "alerts": "disruptions", "amhs": "amhs-fleet", "hdd": "anchorage-hdd", "claims": "claims",
           "rent": "rent", "port": "port", "rail": "manual/railroad", "grocery": "cost-of-living",
           "anccargo": "manual/air-cargo",
           "airfare": "airfare", "nonres": "nonresident-workers", "youngcost": "manual/young-worker",
           "gca": "manual/natural-gas", "amhs_traffic": "manual/amhs"}


def first_seen(key, today):
    f = load(FILE_OF.get(key, ""))
    for k in ("fetched", "updated", "checked", "as_of"):
        v = f.get(k)
        if isinstance(v, str) and len(v) >= 10 and v[:4].isdigit():
            return v[:10]
    try:  # hand-kept files carry no fetch date: use the day the file last changed
        out = subprocess.run(["git", "log", "-1", "--format=%cs", "--", f"site/data/{FILE_OF.get(key, '')}.json"],
                             cwd=ROOT, capture_output=True, text=True, timeout=20).stdout.strip()
        if len(out) == 10:
            return out
    except (OSError, subprocess.SubprocessError):
        pass
    return today


def build(now=None, write=True):
    """Every item, newest first, updating the log.

    The log keeps, per item, the data period last seen ("period"), the UTC day it
    first appeared ("seen") and the moment the build noticed it ("at", ISO UTC).
    The front page uses "at" to order tiles and to tell a returning visitor what
    changed since they were last here."""
    now = now or datetime.now(timezone.utc)
    today, stamp = now.date().isoformat(), now.strftime("%Y-%m-%dT%H:%MZ")
    log = json.loads(LOG.read_text()) if LOG.exists() else {}
    items = []
    for f in ITEMS:
        try:
            it = f()
        except Exception as e:  # one broken item shouldn't take down the front page
            print(f"  updates: {f.__name__} skipped ({e})")
            it = None
        if not it:
            continue
        prev = log.get(it["key"])
        if prev and prev.get("period") == it["date"]:
            seen, at_ = prev["seen"], prev.get("at") or f"{prev['seen']}T12:00Z"
        elif prev:
            seen, at_ = today, stamp
        else:
            seen = first_seen(it["key"], today)
            at_ = stamp if seen == today else f"{seen}T12:00Z"
        log[it["key"]] = {"period": it["date"], "seen": seen, "at": at_}
        it["seen"], it["at"] = seen, at_
        items.append(it)
    if write:
        new = json.dumps(dict(sorted(log.items())), indent=1) + "\n"
        if not LOG.exists() or LOG.read_text() != new:
            LOG.write_text(new)
    items.sort(key=lambda x: (x["at"], x["date"]), reverse=True)
    return items


def by_tile(items):
    """slug -> the newest item on that tile's page (items arrive newest first)."""
    out = {}
    for it in items:
        out.setdefault(it["slug"], it)
    return out


if __name__ == "__main__":
    for it in build(write=False):
        print(it["at"], it["slug"], "|", it["title"], it["value"], it["change"])
        print("   ", it["means"])
