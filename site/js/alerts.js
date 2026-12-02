/* Live weather disruption flags for /disruptions/: National Weather Service alerts in
   effect for Alaska right now, sorted into freight hubs by the rules in
   /data/manual/disruption-rules.json. Falls back to the morning snapshot in
   /data/disruptions.json if the NWS can't be reached. */
(function () {
  const host = document.getElementById('live-alerts');
  if (!host) return;
  const esc = s => String(s == null ? '' : s).replace(/[&<>"]/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]));
  const when = s => { try { return new Date(s).toLocaleString('en-US', { timeZone: 'America/Anchorage', month: 'short', day: 'numeric', hour: 'numeric', minute: '2-digit' }); } catch (e) { return ''; } };
  const get = u => fetch(u, { cache: 'no-cache' }).then(r => { if (!r.ok) throw new Error(r.status); return r.json(); });

  function classify(R, p) {
    const ev = p.event || '', area = p.areaDesc || p.area || '';
    if (new RegExp(R.exclude || '$^', 'i').test(ev)) return null;
    const cat = R.categories.find(c => new RegExp(c.event, 'i').test(ev));
    if (!cat) return null;
    const hubs = R.hubs.filter(h => new RegExp(h.area, 'i').test(area)).map(h => h.key);
    return { event: ev, cat: cat.key, hubs: hubs.length ? hubs : ['other'], area, ends: p.ends || p.expires };
  }

  function render(R, alerts, asOf, live) {
    const by = {};
    alerts.forEach(a => a.hubs.forEach(h => (by[h] = by[h] || []).push(a)));
    const hubs = R.hubs.concat([{ key: 'other', label: 'Elsewhere in Alaska' }]);
    const hit = hubs.filter(h => by[h.key]), clear = R.hubs.filter(h => !by[h.key]);
    const warnings = alerts.filter(a => /Warning/i.test(a.event)).length;
    let s = `<p class="al-sum"><b>${alerts.length}</b> disruption alert${alerts.length === 1 ? '' : 's'} in effect` +
      (alerts.length ? ` (${warnings} warning${warnings === 1 ? '' : 's'}) across ${hit.filter(h => h.key !== 'other').length} of ${R.hubs.length} freight hubs` : ' at Alaska’s freight hubs') +
      `. ${live ? 'Live from the National Weather Service' : 'Snapshot from the morning check'}, ${esc(when(asOf))}.</p>`;
    if (hit.length) {
      s += '<div class="al-grid">' + hit.map(h => {
        const seen = new Set();
        const items = by[h.key].filter(a => { const k = a.event + '|' + a.ends; if (seen.has(k)) return false; seen.add(k); return true; })
          .sort((a, b) => (/Warning/i.test(b.event) - /Warning/i.test(a.event)));
        return `<div class="al-hub"><h4>${esc(h.label)}</h4><ul>` + items.map(a =>
          `<li class="${/Warning/i.test(a.event) ? 'warn' : ''}" title="${esc(a.area)}"><span>${esc(a.event)}</span>${a.ends ? `<em>until ${esc(when(a.ends))}</em>` : ''}</li>`).join('') + '</ul></div>';
      }).join('') + '</div>';
    }
    if (clear.length) s += `<p class="al-clear">No disruption alerts: ${clear.map(h => esc(h.label)).join(' · ')}.</p>`;
    host.innerHTML = s;
  }

  get('/data/manual/disruption-rules.json').then(R =>
    get('https://api.weather.gov/alerts/active?area=AK')
      .then(A => {
        const seen = new Set(), list = [];
        (A.features || []).forEach(f => { const p = f.properties || {}; if (seen.has(p.id)) return; seen.add(p.id); const c = classify(R, p); if (c) list.push(c); });
        render(R, list, A.updated || new Date().toISOString(), true);
      })
      .catch(() => get('/data/disruptions.json').then(D => render(R, (D.active && D.active.alerts) || [], D.active && D.active.as_of, false)))
  ).catch(() => { host.innerHTML = '<p class="note">Live alerts could not be loaded. See weather.gov for current Alaska alerts.</p>'; });
})();
