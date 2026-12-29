---
name: cast-present
description: Present a rich-html slide deck on a Google Cast TV (Chromecast, Google TV, Nest Hub) with a phone as the remote. Use when asked to present or show a deck or slides on the TV with a remote, or to drive a presentation on the TV from a phone. Starts a small companion server that serves the deck to the TV and a remote page to the phone, then casts the TV page by following the lan-cast skill.
---

# cast-present

Presents a rich-html deck (built on the deck shell from the rich-html plugin's `presentation`) on a Cast screen. The
TV shows the deck, fitted to the receiver's small window. A phone page drives it with
Previous/Next, Play/Pause, seconds per slide, a jump list, and the speaker notes. The companion
server owns the slide timer, so the TV and the phone always agree.

Paths below are relative to **this skill's folder** (the folder that holds this file). The
script is stdlib-only Python.

**This skill serves; it never casts by itself.** Casting is done by the **`lan-cast`** skill,
which ships in the same `cast` plugin. If `lan-cast` isn't available, tell the user to install
the `cast` plugin. Don't re-implement casting here.

## Procedure

Nothing is served until the preflight (steps 1–3) has passed. Once the companion is running,
**every exit path ends with step 7**: a failed cast, a declined device, or the end of the talk.

1. **Check the deck against the contract** in `references/deck-contract.md`: `section.slide`
   elements, the shell's `.stage`/`.viewport`, and a `#N` hash that selects a slide. If it
   doesn't fit, tell the user what is missing, and don't cast it. A deck made by
   rich-html's `presentation` fits.

2. **Check that `lan-cast` is installed** (it ships in the same `cast` plugin). If it isn't,
   tell the user to install the `cast` plugin and stop here.

3. **Run `lan-cast`'s preflight** (its steps 1–3): `castctl.py ensure`, `castctl.py devices`,
   `castctl.py info -d "<device>"`, and the user's OK to interrupt what's playing. If any of
   these fails or the user declines, stop: nothing has been served. Note the device's IP.

4. **Start the companion in the background**, bound to the address on the route to that device
   (`castctl.py lan-ip --for <device-ip>`), with its output going to a log file:

   ```bash
   python3 scripts/companion.py <deck.html> --bind <lan-ip> [--port 8765] [--seconds 15] [--play] > <log> 2>&1 &
   ```

   The first lines of the log show the deck title, the slide count, these URLs, and the
   ownership record it wrote:

   ```
   Deck:   <title> (8 slides)
   TV:     http://<lan-ip>:<port>/tv?v=<n>     <- cast this (lan-cast)
   Remote: http://<lan-ip>:<port>/remote?k=<token>     <- open on a phone
   Short:  http://<lan-ip>:<port>/r     (redirects to the remote with its token)
   Static: <n> file(s) the deck references
   Owner:  <state dir>/lan-cast/<port>.json
   ```

   It serves only the files the deck references; `--no-static` serves none. If the port is
   taken, it exits with "cannot listen": pick another `--port`, never stop whatever holds it.

5. **Cast the printed `TV:` URL with `lan-cast`'s step 5** (`castctl.py cast`). Skip its
   `serve` step: the companion is the server. If the cast fails after its retry, tell the user
   and go to step 7.

6. **Give the user the remote URL** (or the short `/r` one), to open on a phone on the same
   Wi-Fi. Then **verify from the companion's log**. From the device's IP, look for:
   - `GET /tv?v=…`: the TV loaded the deck.
   - `GET /size?w=…&h=…&reflow=0&k=0.7…`: the fit worked. `reflow=1` or `vh=0` means it didn't.
     See `lan-cast`'s `references/receiver-quirks.md`.
   - `GET /api/events?tv=1` (SSE), or repeated `GET /api/state?tv=1` (polling fallback): the TV
     is following. The remote also shows "TV connected".

   Each button press on the phone logs a line such as
   `cmd {"action": "next"} -> slide 2, paused, 15s`. A `cmd refused` line means a page without
   the token is trying to drive the deck.

7. **Stop**: `python3 <lan-cast>/scripts/castctl.py stop -d "<device>" --server <port>`. It
   stops the cast, then the companion, checked against the companion's ownership record. If
   the device stop fails, the companion is still stopped; if the record doesn't verify, nothing
   is signalled and the reason is printed. Ctrl-C also works when it runs in a terminal.

Edits to the deck file are picked up on the next load. To show them, re-cast `/tv` (`lan-cast`'s
`cast` adds a fresh `_cast=` on its own, because the companion has an ownership record), then reload the remote.

## What to tell the user

- **The token is a convenience, not security.** It keeps a curious visitor from driving the
  deck. It travels in clear text on the LAN, so use a trusted network and stop the server after
  the talk.
- **Manual Next stops at the last slide.** Auto-advance (Play) loops back to slide 1.
- The TV remote's arrow keys don't reach a cast page. The phone is the remote.

The HTTP API (for scripting or debugging) is in `references/api.md`.
