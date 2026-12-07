/* Front-page tile feeds: order and light the tiles for each visitor.

   The front page has two grids (.feed): the Real-Time Pulse (figures published daily
   to every two months) and Structural Benchmarks (quarterly, yearly and irregular).
   Each grid is ordered on its own; a tile never moves between them.

   Everything lives in this browser's localStorage; nothing is sent anywhere.
     tc_last    time of the visitor's latest activity on the site
     tc_prev    end of their previous visit (a new visit starts after an hour away)
     tc_opened  { slug: time the visitor last opened that tile's page }
                (set here on click, and by each tile page when it loads)

   Each tile carries data-at, the moment its data last changed (scripts/whats_new.py).
   Order within a grid:
           1. new for you   changed since the previous visit, not opened since
           2. this week     changed in the last 7 days, newest first
           3. everything else, in topic order (data-ord)
   A tile is bright if it changed in the last 7 days (or is new for you) and the
   visitor hasn't opened it since; opening it fades it until its data changes again.
   A first visit has no "new for you"; it gets this week's tiles newest first. */
(function () {
  var feeds = Array.prototype.slice.call(document.querySelectorAll('.feed'));
  if (!feeds.length) return;
  var GAP = 60 * 60 * 1000, WEEK = 7 * 864e5;
  var MON = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun', 'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];

  function get(k) { try { return localStorage.getItem(k); } catch (e) { return null; } }
  function set(k, v) { try { localStorage.setItem(k, String(v)); } catch (e) {} }
  function opened() { try { return JSON.parse(get('tc_opened') || '{}') || {}; } catch (e) { return {}; } }
  function day(t) { var d = new Date(t); return MON[d.getMonth()] + ' ' + d.getDate(); }

  var now = Date.now(), last = +get('tc_last') || 0, prev = +get('tc_prev') || 0;
  if (last && now - last > GAP) { prev = last; set('tc_prev', prev); }
  set('tc_last', now);

  function render() {
    var op = opened(), t0 = Date.now(), nNew = 0;
    feeds.forEach(function (feed) {
      var tiles = Array.prototype.slice.call(feed.querySelectorAll('a.tile'));
      tiles.forEach(function (el) {
        var at = Date.parse(el.getAttribute('data-at') || '') || 0;
        var seen = +op[el.getAttribute('data-slug')] || 0;
        var unopened = !seen || seen < at;
        var week = at && t0 - at < WEEK;
        var isNew = !!(prev && at > prev && unopened);
        el._rank = isNew ? 0 : week ? 1 : 2;
        el._at = at;
        if (isNew) nNew++;
        el.classList.remove('opened');
        el.classList.toggle('new', isNew);
        el.classList.toggle('fresh', !!(unopened && (week || isNew)));
        var w = el.querySelector('[data-when]');
        if (w) w.textContent = isNew ? 'New for you' : week ? 'Updated ' + day(at) : '';
      });
      tiles.sort(function (a, b) {
        return a._rank - b._rank ||
          (a._rank < 2 ? b._at - a._at : (+a.getAttribute('data-ord')) - (+b.getAttribute('data-ord')));
      });
      tiles.forEach(function (el) { feed.appendChild(el); });
    });
    var note = document.getElementById('feed-note');
    if (note) note.textContent = !prev ? '' :
      (nNew ? nNew + (nNew === 1 ? ' tile has' : ' tiles have') + ' changed since your last visit on ' + day(prev) + '.'
            : 'Nothing new since your last visit on ' + day(prev) + '.');
  }

  function markOpened(e) {
    var a = e.target.closest && e.target.closest('a.tile');
    if (!a || (e.type === 'auxclick' && e.button !== 1)) return;
    var op = opened();
    op[a.getAttribute('data-slug')] = Date.now();
    set('tc_opened', JSON.stringify(op));
    a.classList.remove('fresh');
    a.classList.add('opened');   // fade now; it moves when the page is next drawn
  }
  feeds.forEach(function (feed) {
    feed.addEventListener('click', markOpened);
    feed.addEventListener('auxclick', markOpened);
  });
  window.addEventListener('pageshow', function (e) { if (e.persisted) render(); });
  render();
})();
