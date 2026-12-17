/* tv-fit: fit a page to a Cast receiver's small web view, and report the window size.
 *
 * The DashCast window on a 4K TV is about 959 x 539 CSS px at devicePixelRatio 2, so a
 * page with a "phone layout" breakpoint can switch to it on the TV. On a rich-html deck
 * (a 1280 x 720 .stage inside a .viewport) this:
 *   - adds html.tv and hides the deck chrome (.deck-bar, .deck-nav, #notes-panel),
 *   - forces the body grid to one 1fr row (hiding grid children otherwise leaves the
 *     stage in a 0-height row and the screen goes blank),
 *   - removes .reflow and scales the stage: k = min(w/1280, h/720), 0.75 at 960 x 540.
 * On any other page it does nothing except the beacon.
 *
 * Beacon: GET /size?w=&h=&dpr=&vw=&vh=&reflow=&k= shows the real window in the server
 * log. A good deck line reads /size?w=959&h=539&dpr=2&vw=959&vh=539&reflow=0&k=0.749.
 *
 * window.tvFit() re-applies the fit (call it after the page changes slides).
 * This file is copied, identical, into lan-cast and cast-present: keep them in sync.
 */
(function () {
  var stage = document.querySelector('.stage'), vp = document.querySelector('.viewport');
  var deck = !!(stage && vp);

  function force() {                       /* after the page's own fit(): no reflow, scaled stage */
    if (!deck) return;
    stage.classList.remove('reflow');
    stage.style.setProperty('--k', Math.min(vp.clientWidth / 1280, vp.clientHeight / 720));
  }
  window.tvFit = force;

  if (deck) {
    var css = document.createElement('style');
    css.id = 'tv-fit';
    css.textContent =
      'html.tv .deck-bar, html.tv .deck-nav, html.tv #notes-panel { display:none !important; }\n' +
      'html.tv body { grid-template-rows:1fr !important; }';
    document.head.appendChild(css);
    document.documentElement.classList.add('tv');
    window.addEventListener('resize', function () { setTimeout(force, 0); });
    force(); setTimeout(force, 100);
  }

  setTimeout(function () {                 /* report the real window to the server log */
    new Image().src = '/size?w=' + innerWidth + '&h=' + innerHeight + '&dpr=' + devicePixelRatio +
      '&vw=' + (vp ? vp.clientWidth : 0) + '&vh=' + (vp ? vp.clientHeight : 0) +
      '&reflow=' + (stage && stage.classList.contains('reflow') ? 1 : 0) +
      '&k=' + (stage ? stage.style.getPropertyValue('--k') : '');
  }, 500);
})();
