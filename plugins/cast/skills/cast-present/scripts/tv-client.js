/* tv-client: makes /tv follow the companion server's state.
 *
 * Listens to /api/events?tv=1 (Server-Sent Events). If SSE stays silent for 4 s, or errors
 * for good, it falls back to polling /api/state?tv=1 every 500 ms. ?poll=1 on the TV URL forces
 * polling. On a new slide it sets location.hash, and the deck shell's hashchange handler
 * animates the change. It then re-applies tv-fit (window.tvFit), which is injected before it.
 * The TV never sends commands, so it needs no token.
 */
(function () {
  function refit() { if (window.tvFit) setTimeout(window.tvFit, 0); }

  var shown = -1;
  function apply(s) {
    if (s.slide === shown) return;
    shown = s.slide;
    var h = '#' + (s.slide + 1);
    if (location.hash !== h) location.hash = h;
    refit();
  }
  function poll() {
    var x = new XMLHttpRequest();
    x.open('GET', '/api/state?tv=1&t=' + Date.now());
    x.onload = function () { try { apply(JSON.parse(x.responseText)); } catch (e) {} };
    x.onloadend = function () { setTimeout(poll, 500); };
    x.send();
  }
  var forcePoll = /[?&]poll=1/.test(location.search);
  if (!forcePoll && window.EventSource) {
    var es = new EventSource('/api/events?tv=1'), got = false, fell = false;
    var fallback = function () { if (fell) return; fell = true; es.close(); poll(); };
    es.addEventListener('state', function (e) { got = true; apply(JSON.parse(e.data)); });
    es.onerror = function () { if (es.readyState === 2) fallback(); };
    setTimeout(function () { if (!got) fallback(); }, 4000);   /* SSE silent: poll instead */
  } else poll();
})();
