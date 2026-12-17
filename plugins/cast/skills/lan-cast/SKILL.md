---
name: lan-cast
description: Show a web page, a local HTML file, an image or a video on a Google Cast screen on the local network (Chromecast, Google TV, Android TV with Cast, Nest Hub). Use when asked to cast, show, or put something on the TV, Chromecast, Google TV or Nest Hub. Covers finding the device, serving local files, casting through the DashCast receiver, verifying from the server log, and stopping.
---

# lan-cast

Puts a URL, a local file or media on a Google Cast screen on the same LAN, using
[catt](https://github.com/skorokithakis/catt) and the DashCast receiver (a full-screen web view
on the TV).

Paths below are relative to **this skill's folder** (the folder that holds this file). Run the
script with `python3 scripts/castctl.py …`, using its full path. It is stdlib-only. Its one
dependency, `catt`, lives in its own venv, and nothing is installed system-wide.

**Casting replaces whatever the screen is showing** (YouTube, Netflix, another cast), and the
app that was playing doesn't come back on its own. Never cast to a device for the first time in
a session without the user's OK (step 3).

## Procedure

1. **Make sure catt is there.** Run `python3 scripts/castctl.py ensure`. It finds `catt` on PATH
   or in its venv. If it finds neither, it creates the venv and pip-installs `catt`, and prints
   the path. Setup details are in `references/setup.md`.

2. **Find the device.** Run `python3 scripts/castctl.py devices` (add `--json` for
   `{ip, name, model, screen}`). Only devices marked `screen` can show a page. Speakers and
   speaker groups appear too. If the user names a device that isn't listed, show the closest
   names. The name Cast reports wins over the name the user remembers. If nothing is found, see
   `references/devices.md` (mDNS, `eureka_info`, non-Cast TVs).

3. **Check what's playing and ask.** Run `python3 scripts/castctl.py info -d "<device>"`. Tell
   the user what is on the screen (app, title), and ask before you interrupt it. Ask once per
   device per session.

4. **Serve local files** (skip for a public URL). Run
   `python3 scripts/castctl.py serve <dir> [--port N] [--inject-fit]`. It serves the folder in
   the background on this machine's LAN address, and prints the base URL, the log file and the
   PID. It refuses to serve `/`, `$HOME` and `/tmp` themselves, so put the file in its own
   folder. `--inject-fit` inserts `scripts/tv-fit.js` into every served `.html` file without
   changing the file on disk. Use it for pages with a phone-layout breakpoint or a rich-html
   deck. Why that matters: `references/receiver-quirks.md`.

5. **Cast.** Run `python3 scripts/castctl.py cast -d "<device>" "<url>"`. It stops any running
   DashCast session, waits 2 s, runs `cast_site` with a fresh `?v=<n>` so the receiver doesn't
   reuse a cached copy, and retries once if the first attempt times out.

6. **Verify from the server log, not from catt's output.** Read the log that `serve` printed. A
   successful cast shows a `GET /<file>` **from the device's IP** within a few seconds. With
   `--inject-fit` it also shows a `/size?w=…&h=…` line with the receiver's real window size.
   catt can report success while the TV loaded nothing. If no GET shows up, see
   `references/troubleshooting.md` (firewall, stale session).

7. **Stop** when the user is done:
   `python3 scripts/castctl.py stop -d "<device>" --port <port>`. This stops the cast and kills
   the server listening on that port (by port, never by name match). Tell the user the previous
   app has to be restarted from their phone or remote.

To show an updated file, overwrite it and run `cast` again: it already stops first and bumps `?v=`.

## Media and other pages

`cast_site` loads any URL in the TV's web view, so dashboards, single pages, images (`.png`,
`.svg`) and HTML5 video pages all go through steps 4–6. For a plain video or audio file, `catt`
can also play it directly (`catt -d "<device>" cast <file-or-url>`, with the full `catt` path
from `ensure`). This uses the default media receiver, which has its own player controls and
doesn't need `serve`.

## Limits worth telling the user

- The TV remote's arrow keys don't reach a cast page, and catt can't send key presses. A page
  has to advance by itself, or be re-cast with a URL that selects the view (e.g. `…#4`). To
  present a rich-html deck with a phone as the remote, use the `cast-present` skill.
- The web view is small: about 959 × 539 CSS px on a 4K TV. Use large type.

## Commands

| Command | Does |
| :-- | :-- |
| `ensure` | Finds or installs `catt`, then prints its path. The venv is `$CAST_VENV`, default `${XDG_CACHE_HOME:-~/.cache}/lan-cast/venv`. |
| `devices [--json]` | `catt scan`, parsed. Each device is marked screen or audio-only. |
| `lan-ip [--for <device-ip>]` | This machine's address on the route to the device. No packet is sent. |
| `serve <dir> [--port N] [--bind IP] [--inject-fit]` | Background static server. State goes to `$XDG_RUNTIME_DIR/lan-cast/<port>.json` and the log to `<port>.log`. |
| `cast -d <device> <url>` | Stop, wait, `cast_site` with `?v=`, and one retry on `RequestTimeout`. |
| `info -d <device>` / `status -d <device>` | Pass-through to catt. |
| `stop [-d <device>] [--port N]` | `catt stop`, and/or kill whatever listens on that port. |

All commands exit non-zero with a one-line `castctl: …` reason on failure.
