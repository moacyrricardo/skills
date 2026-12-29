# The DashCast receiver's quirks

`catt cast_site <url>` starts the **DashCast** receiver, which loads the URL in a full-screen
web view on the TV. It behaves differently from a desktop browser in a few ways that cost time
in practice.

## Casting

- **Casting over a running DashCast session doesn't load the new URL.** `catt` prints
  "Casting…" and `info` says `DashCast · Application ready`, but the server log shows no new
  `GET`. Always `stop` first. `castctl.py cast` does stop → wait 2 s → cast.
- **The first cast to a device can time out**, with
  `pychromecast.error.RequestTimeout: Execution of start app 84912283 timed out after 10.0 s`.
  Retry once, and the second attempt usually works. `castctl.py cast` retries once on its own.
- **Cached pages.** The receiver can show an old copy of a page it has loaded before. A dummy
  query parameter makes the URL new. `castctl.py cast` appends `_cast=<unix time>`, but only
  to URLs served by this machine under an ownership record (or with `--bust`). The existing
  query and `#fragment` are kept verbatim. Someone else's URL is never rewritten: a signed link
  or a `?v=<video id>` would break.

## The window is small: fit the page (`scripts/tv-fit.js`)

**The cast web view is much smaller than the TV.** A Google TV Streamer on a 4K TV reported a
**959 × 539 CSS-pixel** window at `devicePixelRatio` 2. A page with a "phone layout" breakpoint
can switch to it on the TV. One slide deck had a toolbar and nav buttons that left less than
480 px for the slide, so it reflowed to the phone layout and the content was cut off.

**Measure, don't guess.** `tv-fit.js` requests a dummy URL that carries the window size, and the
request shows up in the server log:

```
<device-ip> - [20:14:03] "GET /size?w=959&h=539&dpr=2&vw=959&vh=539&reflow=0&k=0.749 HTTP/1.1" 204 -
```

**On a rich-html deck** (a 1280 × 720 `.stage` inside a `.viewport`), `tv-fit.js` does three
things:

1. It hides the deck chrome (`.deck-bar`, `.deck-nav`, `#notes-panel`), so the slide gets the
   whole screen.
2. It sets the body grid to a single `1fr` row. Hiding grid children with `display:none` shifts
   the rest up a row. The slide area then lands in a `0`-height row and the screen goes blank,
   and the measurement shows `vh=0`.
3. After the page's own resize handler runs, it removes the phone-layout class (`.reflow`) and
   scales the stage to the window: `k = min(w/1280, h/720)`, which is 0.75 at 960 × 540.

On any other page it only sends the beacon. `castctl.py serve --inject-fit` inserts it before
`</body>` in every `.html` file it serves. The files on disk are never changed.

## Navigation

- **The TV remote's arrow keys don't reach a cast page**, and catt can't send key presses.
- So a page has to **advance by itself**, or you **jump by re-casting** a URL that selects the
  view (e.g. `…/deck.html#4`).
- For a deck driven from a phone, use the `cast-present` skill. Its server owns the timer and
  the TV follows it.
- **Use large type.** TVs are read from across the room. On a 1280 × 720 stage, 26 px or more
  reads well. The stage is shown at about 0.75 scale.
