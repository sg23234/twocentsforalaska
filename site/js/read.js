/* Two Cents for Alaska: "The read", the short summary near the top of each page.
 *
 * Paragraphs live in /data/summaries.json, keyed by page slug, and are written by
 * scripts/write_summaries.py (a daily scheduled Claude session, or the Claude API
 * if a key is set). The box stays hidden until the page has one.
 *
 *   <div class="read" data-slug="gdp" hidden>
 *     <span class="kick">The read</span><div class="read-body"></div><p class="read-tag"></p>
 *   </div>
 */
(function () {
  const box = document.querySelector('.read[data-slug]');
  if (!box) return;
  fetch('/data/summaries.json', { cache: 'no-cache' })
    .then(r => (r.ok ? r.json() : null))
    .then(all => {
      const s = all && all[box.dataset.slug];
      if (!s || !s.text) return;
      const body = box.querySelector('.read-body');
      body.textContent = '';
      s.text.split(/\n\s*\n/).forEach(t => {
        const p = document.createElement('p');
        p.textContent = t.trim();
        body.appendChild(p);
      });
      const tag = box.querySelector('.read-tag');
      if (tag && s.generated) {
        const d = new Date(s.generated + 'T12:00:00');
        tag.textContent = 'Drafted by Claude, an AI model, from this page’s figures on ' +
          d.toLocaleDateString('en-US', { month: 'short', day: 'numeric', year: 'numeric' }) +
          '. Every number in it was checked against the page’s data.';
      }
      box.hidden = false;
    })
    .catch(() => {});
})();
