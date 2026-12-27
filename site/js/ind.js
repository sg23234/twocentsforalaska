/* Two Cents for Alaska: shared code for indicator pages and front-page tiles.
 *
 * Pages are written by scripts/build_pages.py. Anything that comes from a live
 * data file is described by a small JSON spec in a data-* attribute and filled
 * in here, so the numbers update whenever the refresh job commits new data:
 *
 *   <div class="stat" data-spec='{"file":"labor","series":"AKUR","calc":"latest","dec":1,"suffix":"%"}'>
 *   <figure class="chart" data-chart='{"kind":"line","series":[...]}'>
 *   <a class="tile" data-tile='{"main":{...},"chg":{...}}'>   (front page)
 *   <span data-pspec='{"file":...,"series":...}' data-pt="12 months to {date}">   (period tags)
 *
 * Any stat spec or chart series can carry "div": {"file","series"|"id","scale"} to divide
 * it by another series at matching dates first (e.g. wages / CPI x 100 = real wages).
 *
 * Text in labels can use {date} (latest period of that series) and {year}; period tags
 * also take {prev_year}.
 */
(function () {
  const IND = (window.IND = {});
  const MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
  const cache = {};

  IND.get = file => cache[file] || (cache[file] = fetch(`/data/${file}.json`, { cache: 'no-cache' })
    .then(r => (r.ok ? r.json() : Promise.reject(r.status)))
    .catch(() => (window.SNAPSHOT && window.SNAPSHOT[file]) || null));

  const series = (d, id) => {
    const s = d && d.series && d.series[id];
    return s && s.dates && s.dates.length ? s : null;
  };

  /* ---------- dates ---------- */
  function fdate(d, freq) {
    const y = d.slice(0, 4), m = +d.slice(5, 7);
    if (freq === 'annual') return y;
    if (freq === 'quarterly') return 'Q' + (Math.floor((m - 1) / 3) + 1) + ' ' + y;
    if (freq === 'weekly' || freq === 'daily') return MON[m - 1] + ' ' + +d.slice(8, 10) + ', ' + y;
    return MON[m - 1] + ' ' + y;
  }
  const yearAgo = d => (+d.slice(0, 4) - 1) + d.slice(4);
  // x position in years; the day matters for weekly and daily series
  const xOf = d => +d.slice(0, 4) + (+d.slice(5, 7) - 1) / 12 + ((+d.slice(8, 10) || 1) - 1) / 365;
  // value a year before `d`: the same date, or for weekly/daily series the nearest
  // date within 3 days of it (weeks don't land on the same calendar date each year)
  const shiftDays = (d, n) => { const t = new Date(Date.UTC(+d.slice(0, 4), +d.slice(5, 7) - 1, +d.slice(8, 10) + n)); return t.toISOString().slice(0, 10); };
  function yearBefore(get, d, freq) {
    const y = yearAgo(d), v = get(y);
    if (v != null || (freq !== 'weekly' && freq !== 'daily')) return v;
    for (const k of [-1, 1, -2, 2, -3, 3]) { const w = get(shiftDays(y, k)); if (w != null) return w; }
    return null;
  }

  /* ---------- numbers ---------- */
  function fmt(v, o = {}) {
    if (v == null || !isFinite(v)) return '—';
    const x = v * (o.scale || 1), dec = o.dec == null ? 0 : o.dec;
    const sign = o.sign ? (x > 0 ? '+' : x < 0 ? '−' : '') : x < 0 ? '−' : '';
    return sign + (o.prefix || '') + Math.abs(x).toLocaleString('en-US', { minimumFractionDigits: dec, maximumFractionDigits: dec }) + (o.suffix || '');
  }
  IND.fmt = fmt;

  function annual(s, agg) {
    const by = {};
    s.dates.forEach((d, i) => (by[d.slice(0, 4)] = by[d.slice(0, 4)] || []).push(s.values[i]));
    const per = { monthly: 12, bimonthly: 6, quarterly: 4, annual: 1, weekly: 52 }[s.freq] || 12;
    const out = [];
    for (const y of Object.keys(by).sort()) {
      const v = by[y], full = s.freq === 'weekly' ? v.length >= 50 : v.length >= per;
      out.push({ year: y, value: agg === 'sum' ? v.reduce((a, b) => a + b, 0) : v.reduce((a, b) => a + b, 0) / v.length, full, n: v.length });
    }
    return out;
  }

  /* calc: returns {value, date, freq} */
  function calc(spec, s, other) {
    const n = s.dates.length - 1, d = s.dates[n], v = s.values[n], f = s.freq;
    const at = date => { const i = s.dates.indexOf(date); return i < 0 ? null : s.values[i]; };
    switch (spec.calc || 'latest') {
      case 'latest': return { value: v, date: d, freq: f };
      case 'yoy_pct': case 'yoy_diff': {
        // Latest period that has a value a year earlier (a missing month, such as
        // October 2025 during the federal shutdown, falls back to the one before).
        for (let i = n; i >= Math.max(0, n - 6); i--) {
          const p = yearBefore(at, s.dates[i], f);
          if (p != null && p !== 0) return { value: spec.calc === 'yoy_pct' ? (s.values[i] / p - 1) * 100 : s.values[i] - p, date: s.dates[i], freq: f };
        }
        return { value: null, date: d, freq: f };
      }
      case 'prev_pct': { const p = s.values[n - 1]; return { value: p ? (v / p - 1) * 100 : null, date: d, freq: f }; }
      case 'qgrowth': { const p = s.values[n - 1]; return { value: p ? (Math.pow(v / p, 4) - 1) * 100 : null, date: d, freq: f }; }
      case 'ytd_sum': {
        const y = d.slice(0, 4); let t = 0;
        s.dates.forEach((x, i) => { if (x.slice(0, 4) === y) t += s.values[i]; });
        return { value: t, date: d, freq: f, ytd: true };
      }
      case 'ytd_yoy_pct': {
        const y = d.slice(0, 4), py = String(+y - 1), mm = d.slice(5); let a = 0, b = 0;
        s.dates.forEach((x, i) => { if (x.slice(0, 4) === y) a += s.values[i]; if (x.slice(0, 4) === py && x.slice(5) <= mm) b += s.values[i]; });
        return { value: b ? (a / b - 1) * 100 : null, date: d, freq: f };
      }
      case 'annual_last': case 'annual_yoy_pct': {
        const a = annual(s, spec.agg).filter(r => r.full), L = a[a.length - 1], P = a[a.length - 2];
        if (!L) return { value: null, date: d, freq: 'annual' };
        const val = spec.calc === 'annual_last' ? L.value : P ? (L.value / P.value - 1) * 100 : null;
        return { value: val, date: L.year + '-01-01', freq: 'annual' };
      }
      case 'ratio': case 'diff_vs': {
        if (!other) return { value: null, date: d, freq: f };
        const i = other.dates.indexOf(d), o = i < 0 ? other.values[other.values.length - 1] : other.values[i];
        return { value: spec.calc === 'ratio' ? v / o : v - o, date: d, freq: f };
      }
      default: return { value: v, date: d, freq: f };
    }
  }

  /* divide one series by another at matching dates: real wages (div by CPI, scale 100),
     openings per unemployed person, and similar ratios */
  function divide(s, o, scale) {
    const by = new Map(o.dates.map((d, i) => [d, o.values[i]])), d = [], v = [];
    s.dates.forEach((x, i) => { const q = by.get(x); if (q) { d.push(x); v.push(s.values[i] / q * (scale || 1)); } });
    return { ...s, dates: d, values: v };
  }
  async function withDiv(s, div) {
    if (!s || !div) return s;
    const od = await IND.get(div.file), o = series(od, div.series || div.id);
    if (!o) return null;
    const r = divide(s, o, div.scale);
    return r.dates.length ? r : null;
  }

  async function evaluate(spec) {
    const d = await IND.get(spec.file), s = await withDiv(series(d, spec.series), spec.div);
    if (!s) return null;
    let other = null;
    if (spec.over) { const od = await IND.get(spec.over.file); other = series(od, spec.over.series); }
    return calc(spec, s, other);
  }
  IND.evaluate = evaluate;

  const fill = (txt, r) => txt.replace(/\{date\}/g, r ? fdate(r.date, r.freq) : '').replace(/\{year\}/g, r ? r.date.slice(0, 4) : '');

  /* ---------- stats ---------- */
  async function stat(el) {
    let spec; try { spec = JSON.parse(el.dataset.spec); } catch (e) { return; }
    const r = await evaluate(spec);
    const b = el.querySelector('b');
    if (!r || r.value == null) { b.textContent = '—'; b.classList.add('na'); return; }
    b.textContent = fmt(r.value, spec);
    el.querySelectorAll('[data-t]').forEach(x => (x.textContent = fill(x.dataset.t, r)));
  }

  /* ---------- charts ---------- */
  function ticks(lo, hi, n = 4) {
    const span = hi - lo || Math.abs(hi) || 1, raw = span / n, mag = Math.pow(10, Math.floor(Math.log10(raw)));
    const step = [1, 2, 2.5, 5, 10].map(k => k * mag).find(k => span / k <= n + 0.5) || 10 * mag;
    const a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, out = [];
    for (let t = a; t <= b + step / 1e6; t += step) out.push(+t.toFixed(10));
    return out;
  }
  const PALETTE = ['#1F5FA8', '#C2610C', '#5A6580', '#2E7D5B'];
  const esc = s => String(s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));

  function transform(s, t) {
    if (!t) return s;
    const by = new Map(s.dates.map((d, i) => [d, s.values[i]])), d = [], v = [];
    s.dates.forEach((x, i) => {
      let y = null;
      const g = k => (by.has(k) ? by.get(k) : null);
      if (t === 'yoy_pct') { const p = yearBefore(g, x, s.freq); if (p) y = (s.values[i] / p - 1) * 100; }
      if (t === 'qgrowth' && i > 0) y = (Math.pow(s.values[i] / s.values[i - 1], 4) - 1) * 100;
      if (t === 'yoy_diff') { const p = yearBefore(g, x, s.freq); if (p != null) y = s.values[i] - p; }
      if (y != null) { d.push(x); v.push(y); }
    });
    return { ...s, dates: d, values: v };
  }

  async function chart(fig) {
    let c; try { c = JSON.parse(fig.dataset.chart); } catch (e) { return; }
    const plot = fig.querySelector('.plot');
    const got = [];
    for (const [k, sp] of c.series.entries()) {
      const d = await IND.get(sp.file), s0 = await withDiv(series(d, sp.id), sp.div);
      if (!s0) continue;
      let s = transform(s0, sp.transform);
      if (c.agg) { const a = annual(s, c.agg); s = { ...s, dates: a.map(r => r.year + '-01-01'), values: a.map(r => r.value), partial: a.map(r => !r.full), freq: 'annual' }; }
      const from = c.from || '0000';
      const keep = s.dates.map((x, i) => i).filter(i => s.dates[i] >= from);
      got.push({ label: sp.label, color: sp.color || PALETTE[k % PALETTE.length], dates: keep.map(i => s.dates[i]), values: keep.map(i => s.values[i]), partial: s.partial && keep.map(i => s.partial[i]), freq: s.freq, scale: sp.scale || 1, rawDate: s0.dates[s0.dates.length - 1], rawFreq: s0.freq });
    }
    if (!got.length) { plot.innerHTML = '<p class="note">Data not available yet.</p>'; return; }
    got.forEach(g => (g.values = g.values.map(v => v * g.scale)));
    const o = { dec: c.dec || 0, prefix: c.prefix || '', suffix: c.suffix || '' };
    plot.innerHTML = c.kind === 'bars' ? bars(got, o, c) : line(got, o, c);
    const last = got[0];
    fig.querySelectorAll('[data-t]').forEach(x => (x.textContent = fill(x.dataset.t, { date: last.rawDate, freq: last.rawFreq })));
  }

  /* x-axis labels for a line chart, scaled to its span: years for two years or more,
     months for two months to two years, days for anything shorter (a new daily log). */
  function xAxis(G, x0, x1, X, H) {
    const lab = (x, t) => `<text x="${X(x).toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#5A6580">${esc(t)}</text>`;
    const span = x1 - x0;
    let s = '';
    if (span >= 2) {
      const yr0 = Math.ceil(x0), yr1 = Math.floor(x1), stepY = Math.max(1, Math.ceil((yr1 - yr0) / 6));
      for (let y = yr0; y <= yr1; y += stepY) s += lab(y, y);
      return s;
    }
    const all = G.flatMap(g => g.dates).sort(), d0 = all[0], d1 = all[all.length - 1];
    if (span >= 2 / 12) {
      const n = Math.ceil(span * 12), step = [1, 2, 3, 6].find(k => n / k <= 7) || 6;
      let y = +d0.slice(0, 4), m = +d0.slice(5, 7) - 1, first = true;
      if (+d0.slice(8, 10) > 1) m += 1;
      while (m % step) m += 1;
      for (; ; m += step) {
        const yy = y + Math.floor(m / 12), mm = ((m % 12) + 12) % 12, x = yy + mm / 12;
        if (x > x1 + 1e-9) break;
        s += lab(x, mm === 0 || first ? MON[mm] + ' ' + yy : MON[mm]);
        first = false;
      }
      return s;
    }
    const days = Math.round(span * 365) + 1, step = [1, 2, 3, 7, 14].find(k => days / k <= 7) || 14;
    for (let d = d0; d <= d1; d = shiftDays(d, step)) s += lab(xOf(d), MON[+d.slice(5, 7) - 1] + ' ' + +d.slice(8, 10));
    return s;
  }

  function line(G, o, c) {
    const W = 680, H = c.height || 260, L = 52, R = 96, T = 12, B = 28;
    const xs = G.flatMap(g => g.dates.map(xOf)), ys = G.flatMap(g => g.values);
    const x0 = Math.min(...xs), x1 = Math.max(...xs);
    let lo = Math.min(...ys), hi = Math.max(...ys);
    if (c.zero !== false && lo > 0) lo = 0;
    const tk = ticks(lo, hi), y0 = tk[0], y1 = tk[tk.length - 1];
    const X = x => L + (x - x0) / (x1 - x0 || 1) * (W - L - R), Y = v => T + (1 - (v - y0) / (y1 - y0 || 1)) * (H - T - B);
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.aria || c.title || 'Chart')}">`;
    tk.forEach(t => (s += `<line x1="${L}" x2="${W - R}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" stroke="${t === 0 && y0 < 0 ? '#14213D' : '#C9D2DE'}"/><text x="${L - 6}" y="${(Y(t) + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#5A6580">${esc(fmt(t, { ...o, dec: Math.abs(y1 - y0) < 5 && o.dec ? o.dec : 0 }))}</text>`));
    s += xAxis(G, x0, x1, X, H);
    let lastLabelY = [];
    G.forEach(g => {
      s += `<polyline points="${g.dates.map((d, i) => X(xOf(d)).toFixed(1) + ',' + Y(g.values[i]).toFixed(1)).join(' ')}" fill="none" stroke="${g.color}" stroke-width="2.4" stroke-linejoin="round"/>`;
      const i = g.values.length - 1; let ly = Y(g.values[i]) + 4;
      lastLabelY.forEach(p => { if (Math.abs(p - ly) < 14) ly = p + (ly >= p ? 14 : -14); }); lastLabelY.push(ly);
      s += `<text x="${(X(xOf(g.dates[i])) + 6).toFixed(1)}" y="${ly.toFixed(1)}" font-size="12" font-weight="600" fill="${g.color}">${esc((G.length > 1 ? g.label + ' ' : '') + fmt(g.values[i], o))}</text>`;
    });
    return s + '</svg>' + (G.length > 1 ? `<div class="legend">${G.map(g => `<span><i style="background:${g.color}"></i>${esc(g.label)}</span>`).join('')}</div>` : '');
  }

  /* One series: bars, negatives in orange. Two or more: grouped bars side by side,
     each series in its own color, aligned on the first series' dates, with a legend. */
  function bars(G, o, c) {
    const g = G[0], k = G.length, multi = k > 1;
    const W = 680, H = c.height || 240, L = 52, R = 12, T = 18, B = 28, n = g.values.length;
    const vals = G.map(s => { const m = new Map(s.dates.map((d, i) => [d, s.values[i]])); return g.dates.map(d => (m.has(d) ? m.get(d) : null)); });
    const all = vals.flat().filter(v => v != null);
    let lo = Math.min(0, ...all), hi = Math.max(0, ...all);
    const tk = ticks(lo, hi), y0 = tk[0], y1 = tk[tk.length - 1];
    const Y = v => T + (1 - (v - y0) / (y1 - y0 || 1)) * (H - T - B), slot = (W - L - R) / n;
    const gap = multi ? 2 : 0, gw = multi ? Math.min(60, slot * 0.78) : Math.min(46, slot * 0.66), bw = (gw - gap * (k - 1)) / k;
    let s = `<svg viewBox="0 0 ${W} ${H}" role="img" aria-label="${esc(c.aria || c.title || 'Chart')}">`;
    tk.forEach(t => (s += `<line x1="${L}" x2="${W - R}" y1="${Y(t).toFixed(1)}" y2="${Y(t).toFixed(1)}" stroke="${t === 0 ? '#14213D' : '#C9D2DE'}"/><text x="${L - 6}" y="${(Y(t) + 4).toFixed(1)}" text-anchor="end" font-size="11" fill="#5A6580">${esc(fmt(t, { ...o, dec: 0 }))}</text>`));
    const every = Math.max(1, Math.ceil(n / 12)), showVals = multi ? n * k <= 14 : n <= 14;
    g.dates.forEach((d, i) => {
      const cx = L + slot * i + slot / 2, part = g.partial && g.partial[i];
      G.forEach((sr, j) => {
        const v = vals[j][i];
        if (v == null) return;
        const bx = cx - gw / 2 + j * (bw + gap), top = Y(Math.max(v, 0)), h = Math.abs(Y(v) - Y(0));
        s += `<rect x="${bx.toFixed(1)}" y="${top.toFixed(1)}" width="${bw.toFixed(1)}" height="${Math.max(h, 0.5).toFixed(1)}" fill="${multi ? sr.color : v < 0 ? '#C2610C' : sr.color}" opacity="${part ? 0.5 : 1}"><title>${esc((multi ? sr.label + ', ' : '') + (g.freq === 'quarterly' ? fdate(d, 'quarterly') : d.slice(0, 4)) + ': ' + fmt(v, o))}</title></rect>`;
        if (showVals) s += `<text x="${(bx + bw / 2).toFixed(1)}" y="${(v < 0 ? Y(v) + 13 : top - 5).toFixed(1)}" text-anchor="middle" font-size="11" font-weight="600" fill="#14213D">${esc(fmt(v, o))}</text>`;
      });
      if ((i % every === 0 && n - 1 - i >= every * 0.6) || i === n - 1) s += `<text x="${cx.toFixed(1)}" y="${H - 8}" text-anchor="middle" font-size="11" fill="#5A6580">${esc((g.freq === 'quarterly' ? fdate(d, 'quarterly').replace(' 20', " '") : d.slice(0, 4)) + (part ? '*' : ''))}</text>`;
    });
    return s + '</svg>' + (multi ? `<div class="legend">${G.map(sr => `<span><i style="background:${sr.color};width:11px;height:11px;border-radius:2px;vertical-align:-1px"></i>${esc(sr.label)}</span>`).join('')}</div>` : '');
  }

  /* ---------- period tags: the exact span a live figure covers ---------- */
  const fillPeriod = (tpl, r) => tpl.replace(/\{date\}/g, fdate(r.date, r.freq))
    .replace(/\{prev_year\}/g, String(+r.date.slice(0, 4) - 1)).replace(/\{year\}/g, r.date.slice(0, 4));
  async function period(el) {
    let spec; try { spec = JSON.parse(el.dataset.pspec); } catch (e) { return; }
    const r = await evaluate(spec);
    if (r && r.date && el.dataset.pt) el.textContent = fillPeriod(el.dataset.pt, r);
  }

  /* ---------- front-page tiles ---------- */
  async function tile(el) {
    let t; try { t = JSON.parse(el.dataset.tile); } catch (e) { return; }
    const r = await evaluate(t.main);
    if (!r || r.value == null) return;
    const v = el.querySelector('[data-v]'); v.textContent = fmt(r.value, t.main); v.classList.remove('na');
    const d = el.querySelector('[data-d]'); if (d) d.textContent = fdate(r.date, r.freq);
    if (t.chg) {
      const c = await evaluate(t.chg), ce = el.querySelector('[data-c]');
      // A change from another series (e.g. ANS minus Brent) can lag the main figure's date: say so.
      const lag = c && c.date && r.date && c.date !== r.date ? ' (' + fdate(c.date, c.freq) + ')' : '';
      if (ce) ce.textContent = c && c.value != null ? fmt(c.value, t.chg) + (t.chg.after || '') + lag : '';
    }
  }

  IND.run = () => {
    document.querySelectorAll('.stat[data-spec]').forEach(stat);
    document.querySelectorAll('figure[data-chart]').forEach(chart);
    document.querySelectorAll('[data-tile]').forEach(tile);
    document.querySelectorAll('[data-pspec]').forEach(period);
  };
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', IND.run); else IND.run();
})();
