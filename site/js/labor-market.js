/* Two Cents for Alaska: the labor market diagram on /visuals/. The page (scripts/build_pages.py)
   already holds the drawing and every detail panel; this adds the moving dots, the pause
   button and the clicks. Dots stay still for visitors who ask for reduced motion. */
(function () {
  const root = document.querySelector('.lm');
  if (!root) return;
  const NS = 'http://www.w3.org/2000/svg', dots = [];
  root.querySelectorAll('.lane').forEach(l => {
    const [x0, y0, x1, y1] = ['x1', 'y1', 'x2', 'y2'].map(a => +l.getAttribute(a)), n = +l.dataset.n;
    const len = Math.hypot(x1 - x0, y1 - y0), half = Math.max(0, l.getAttribute('stroke-width') / 2 - 2.5);
    for (let i = 0; i < n; i++) {
      const c = document.createElementNS(NS, 'circle'), off = Math.sin(i * 2.4) * half;
      c.setAttribute('r', 2.8); c.setAttribute('fill', l.dataset.c); c.setAttribute('pointer-events', 'none');
      l.parentNode.appendChild(c);
      dots.push({ c, x0: x0 - (y1 - y0) / len * off, y0: y0 + (x1 - x0) / len * off, dx: x1 - x0, dy: y1 - y0, t: (i + 0.5) / n, v: 28 / len });
    }
  });
  const place = d => { d.c.setAttribute('cx', (d.x0 + d.dx * d.t).toFixed(1)); d.c.setAttribute('cy', (d.y0 + d.dy * d.t).toFixed(1)); };
  dots.forEach(place);

  const btn = root.querySelector('[data-pause]');
  let on = !matchMedia('(prefers-reduced-motion: reduce)').matches, was = 0;
  function step(now) {
    if (!on) return;
    const dt = Math.min(0.1, (now - was) / 1000); was = now;
    dots.forEach(d => { d.t = (d.t + d.v * dt) % 1; place(d); });
    requestAnimationFrame(step);
  }
  const run = () => { btn.textContent = on ? 'Pause' : 'Play'; if (on) { was = performance.now(); requestAnimationFrame(step); } };
  btn.hidden = false;
  btn.addEventListener('click', () => { on = !on; run(); });
  run();

  const pick = k => {
    root.querySelectorAll('.lmd').forEach(e => (e.hidden = e.dataset.k !== k));
    root.querySelectorAll('g[role=button]').forEach(g => { g.classList.toggle('on', g.dataset.k === k); g.setAttribute('aria-pressed', g.dataset.k === k); });
  };
  root.querySelectorAll('g[role=button]').forEach(g => {
    g.addEventListener('click', () => pick(g.classList.contains('on') ? null : g.dataset.k));
    g.addEventListener('keydown', e => { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); g.dispatchEvent(new Event('click')); } });
  });
})();
