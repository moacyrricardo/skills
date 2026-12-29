# Casting a local page to a TV on the LAN

How to find a Cast-capable device (Chromecast, Google TV, Android TV with Cast) on the local network and show a local HTML file on it. Placeholders: `<device>` is the device's name as Cast reports it, `<lan-ip>` is this machine's LAN address, `<port>` is a free port (e.g. 8765), and `<dir>` is the folder that holds the file.

## 1. Get a cast tool

Use [catt](https://github.com/skorokithakis/catt), installed in a throwaway venv so nothing system-wide changes:

```bash
python3 -m venv /tmp/castvenv
/tmp/castvenv/bin/pip install catt
CATT=/tmp/castvenv/bin/catt
```

## 2. Find the device

Start with the first method; use the others to confirm or when it finds nothing.

```bash
$CATT scan                       # Cast devices: "<ip> - <name> - <model>"
avahi-browse -rt _googlecast._tcp  # mDNS; the fn= TXT record is the friendly name (needs avahi-utils)
curl -s "http://<ip>:8008/setup/eureka_info?params=name,device_info"   # ask one device for its name and model
```

Notes:
- A name the user remembers ("Living room TV") may differ from the name Cast reports ("Living Room TV"). Trust `catt scan`.
- Local DNS names (e.g. `*.home.lan`) often don't resolve for devices. Use the IP or the exact Cast name.
- `catt scan` lists audio-only devices too (Nest Mini, Google Home, Chromecast Audio, speaker groups). Only screens can show a page: Chromecast, Google TV Streamer, Nest Hub. A speaker group can share an IP with one of its speakers.
- An Amazon Echo running Home Assistant isn't a Cast device and won't appear.
- Check what the device is doing before you cast, because casting **replaces** the current session (YouTube, Netflix…):
  ```bash
  $CATT -d "<device>" info
  ```

Other device types, for reference:

| Port open on the device | Likely type | How to show a page |
|---|---|---|
| 8008 / 8009 | Google Cast | this guide |
| 5555 | Android TV / Fire TV with network debugging on | `adb connect <ip>`, then open a browser; needs the TV's approval prompt |
| 8060 | Roku | no general web-page casting |
| 7000 | AirPlay | needs an AirPlay sender, not covered here |

## 3. Find this machine's LAN address

```bash
ip -4 route get 1.1.1.1 | grep -o 'src [0-9.]*'   # the address on the default route
```

The device must be on the same subnet. Prefer the wired interface if there's one.

## 4. Serve the file

```bash
python3 -m http.server <port> --bind <lan-ip> --directory <dir>
```

Run it in the background, or in its own terminal. A check from the same machine can fail in a sandboxed shell even when the TV can reach the server. The real test is the server's log showing a `GET` from the device's IP once you cast.

If the TV shows a blank page, a local firewall is the usual cause. Allow the port for the LAN only, e.g. `sudo ufw allow from 192.168.0.0/16 to any port <port> proto tcp`, adjusting the range to your network.

## 5. Cast

```bash
$CATT -d "<device>" cast_site "http://<lan-ip>:<port>/<file>.html"
$CATT -d "<device>" status        # confirm something is running
```

`cast_site` uses the DashCast receiver: the TV loads the URL in a full-screen web view.

To show an updated file, overwrite it in `<dir>` and **stop, then cast again**. Add a dummy query (`?v=2`) so the receiver doesn't reuse a cached copy:

```bash
$CATT -d "<device>" stop; sleep 2
$CATT -d "<device>" cast_site "http://<lan-ip>:<port>/<file>.html?v=2"
```

Things that went wrong in practice:
- **Casting over a running DashCast session doesn't load the new URL.** `catt` prints "Casting…" and `info` says `DashCast · Application ready`, but the server log shows no new `GET`. Always `stop` first.
- **The first cast to a device can time out** with `pychromecast.error.RequestTimeout: Execution of start app 84912283 timed out after 10.0 s`. Retry once; the second attempt usually works.
- **Trust the server log, not catt's output.** A successful cast shows a `GET /<file>.html` from the device's IP within a few seconds.

## 5b. Fit the page to the TV's screen

**The cast web view is much smaller than the TV.** A Google TV Streamer on a 4K TV reported a **959 × 539 CSS-pixel** window (`devicePixelRatio` 2). Pages with a "phone layout" breakpoint can switch to it on the TV. A slide deck with a toolbar and nav buttons left less than 480 px for the slide, so it reflowed to the phone layout and cut the content off.

**Measure the window instead of guessing.** Have the page request a dummy URL that carries its size. The request shows up in the server log, and the 404 is expected:

```js
new Image().src = '/size?w=' + innerWidth + '&h=' + innerHeight + '&dpr=' + devicePixelRatio;
```

```
192.168.1.50 - - "GET /size?w=959&h=539&dpr=2 HTTP/1.1" 404 -
```

**Make a TV-only copy instead of changing the real page.** Turn it on with a query parameter (e.g. when `?auto=` is present):
1. Hide the page chrome (toolbar, nav buttons, notes panel) so the content gets the whole screen.
2. If the body is a CSS grid, also set its rows to a single `1fr`. Hiding grid children with `display:none` shifts the rest up a row. The slide area then lands in a `0`-height row and the screen goes blank. The measurement above showed `vh=0`.
3. Force the scaled layout: after the page's own resize handler runs, remove the phone-layout class and scale the 1280 × 720 stage to the window (`k = min(w/1280, h/720)`, so 0.75 at 960 × 540).

```html
<style>
html.tv .deck-bar, html.tv .deck-nav, html.tv #notes-panel { display:none !important; }
html.tv body { grid-template-rows:1fr !important; }
</style>
<script>
(function () {
  var m = /[?&]auto=(\d+)/.exec(location.search); if (!m) return;
  document.documentElement.classList.add('tv');
  var stage = document.querySelector('.stage'), vp = document.querySelector('.viewport');
  function force() {
    stage.classList.remove('reflow');
    stage.style.setProperty('--k', Math.min(vp.clientWidth / 1280, vp.clientHeight / 720));
  }
  window.addEventListener('resize', function () { setTimeout(force, 0); });
  force(); setTimeout(force, 100);
  setInterval(function () {               // auto-advance, loop at the end
    var n = document.getElementById('btn-next');
    if (n && !n.disabled) n.click(); else { location.hash = '#1'; location.reload(); }
  }, +m[1] * 1000);
})();
</script>
```

Insert it just before `</body>` in the TV copy, then cast `…/<file>.html?auto=10#1`. A good log line looks like `/size?…&vw=960&vh=540&reflow=0&k=0.75`.

## 6. Navigation limits

- **The TV remote's arrow keys don't reach a cast page,** and catt can't send key presses.
- So a slide deck has to **advance by itself** (e.g. a `?auto=15` parameter that clicks Next every 15 s and loops; see the snippet in 5b), or
- jump to a slide by recasting a URL that selects it (e.g. `…/deck.html#4`).
- Use large type: TVs are read from across the room. Slide text of 26 px or more on a 1280×720 stage reads well. Remember the stage is shown at about 0.75 scale in a 960 × 540 window.
- For a quick visual check of a whole deck, `?auto=2` (2 s per slide) works. For people to read it, use 10–20 s.
- To drive the deck from a phone instead, use the companion (6b).

## 6b. Companion: drive the deck from a phone

`~/.local/share/cast-companion/companion.py` is one stdlib-only Python server (no pip) for rich-html deck-shell decks (`section.slide`, `.over`, `h1`/`h2`, `aside.notes`, `#btn-next`/`#btn-prev`, `#N` hash). It replaces the TV-only copy and `?auto=` from 5b and 6:

- **`/tv`** is the deck, served with the 5b fit already injected (chrome hidden, single grid row, scaled stage, `/size` report in the log). It follows the server's state: the current slide, play/pause, and seconds per slide.
- **`/remote`** is the phone page. It has big Previous and Next buttons, Play/Pause, a − / + control for seconds per slide, the current slide's title and speaker notes, and a jump-to-slide list. It also shows "TV connected" once the TV is following.
- **The server owns the timer**, so the TV and the phone always show the same slide. Auto-advance loops back to slide 1 after the last one. Both pages listen with Server-Sent Events and switch to polling every 500 ms if SSE stays silent. Add `?poll=1` to the TV URL to force polling.

Start it (it binds to the LAN address from step 3 unless you pass `--bind`):

```bash
python3 ~/.local/share/cast-companion/companion.py <dir>/<file>.html --port <port> [--seconds 15] [--play]
```
```
Deck:   <title> (8 slides)
TV:     http://<lan-ip>:<port>/tv?v=<n>     <- cast this
Remote: http://<lan-ip>:<port>/remote        <- open on a phone
```

Cast the TV URL, stopping any DashCast session first (step 5). Retry once if the first cast times out:

```bash
$CATT -d "<device>" stop; sleep 2
$CATT -d "<device>" cast_site "http://<lan-ip>:<port>/tv?v=<n>"
```

The server log should show `GET /tv?v=…` from the device's IP, then `GET /size?w=959&h=539…&reflow=0&k=0.75` and the device's `/api/events` (or `/api/state`) requests. Open the remote URL on a phone on the same Wi-Fi. Each button press logs a line such as `cmd {"action": "next"} -> slide 2, paused, 15s`.

Edits to the deck file are picked up on the next load: stop and recast `/tv` with a new `?v=` (step 5), then reload `/remote`.

**There's no authentication.** Anyone on the LAN who can reach `<port>` can open `/remote` and change slides, and the server also serves files from the deck's folder. Run it only on a network you trust, and stop it when the talk is over.

Stop: `$CATT -d "<device>" stop`, then Ctrl-C the server, or `kill "$(lsof -ti tcp:<port>)"` if it runs in the background (step 7).

Tested locally in headless Chromium at 959 × 539 (TV) and 390 × 844 (phone): Next, Previous and the jump list move the TV, speed changes apply on the next tick, and the notes follow. It has not been cast to a real device yet.

This could become a skill or slash command (e.g. "present <deck> on <device>") that starts the server, casts, and prints the remote URL.

## 7. Stop

```bash
$CATT -d "<device>" stop
```

Then stop the server. A server started as a background job reports exit code 143 when killed; that's the normal SIGTERM, not a failure. Kill it **by port**, not with a broad `pkill -f` pattern, which can also match the shell that runs the command:

```bash
kill "$(lsof -ti tcp:<port>)"
ss -ltn | grep ":<port>" || echo "server down"
```

The app that was playing before the cast doesn't come back on its own. Restart it from a phone or the remote.
