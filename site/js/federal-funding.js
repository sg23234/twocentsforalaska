/* Two Cents for Alaska: the year picker on the oil, Permanent Fund and federal money chart on
   /visuals/. The page (scripts/build_pages.py) already shows the newest year and a table of
   every year; this lets a visitor point at the chart or drag the slider to read any year. */
(function () {
  const root = document.querySelector('.ff');
  if (!root) return;
  const D = JSON.parse(root.dataset.ffSeries), keys = ['federal', 'permanent_fund', 'oil'], n = D.years.length - 1;
  const box = root.querySelector('.ff-year'), slider = box.querySelector('input');
  const put = (attr, k, t) => { root.querySelector(`[data-${attr}="${k}"]`).textContent = t; };
  function show(i) {
    const total = keys.reduce((s, k) => s + D[k][i], 0);
    slider.value = i;
    slider.setAttribute('aria-valuetext', D.years[i]);
    put('ff', 'year', D.years[i]);
    put('ffs', 'year', D.est.includes(D.years[i]) ? 'oil is an estimate' : '\u00a0');
    keys.forEach(k => {
      put('ff', k, D[k][i] ? '$' + (D[k][i] / 1000).toFixed(1) + 'B' : 'None');
      put('ffs', k, D[k][i] ? Math.round(D[k][i] / total * 100) + '% of the three' : 'no yearly draw yet');
    });
    root.querySelectorAll('svg').forEach(s => {
      const a = +s.dataset.x0, x = a + (s.dataset.x1 - a) * i / n, l = s.querySelector('.ff-at');
      l.setAttribute('x1', x); l.setAttribute('x2', x); l.setAttribute('visibility', 'visible');
    });
  }
  root.querySelectorAll('svg').forEach(s => {
    const pick = e => {
      const r = s.getBoundingClientRect(), x = (e.clientX - r.left) / r.width * s.viewBox.baseVal.width;
      show(Math.max(0, Math.min(n, Math.round((x - s.dataset.x0) / (s.dataset.x1 - s.dataset.x0) * n))));
    };
    s.addEventListener('pointermove', pick);
    s.addEventListener('pointerdown', pick);
  });
  slider.addEventListener('input', () => show(+slider.value));
  box.hidden = false;
  show(n);
})();
