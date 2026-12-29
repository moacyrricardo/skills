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

Steps 1–3 are the **preflight**. Nothing is served before all three have passed. If one fails,
the scan is empty, or the user declines, stop there: nothing is running, so there is nothing to
clean up.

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

4. **Serve a local page** (skip for a URL that is already on the web). Run
   `python3 scripts/castctl.py serve <file> --for <device-ip> [--port N] [--inject-fit]`. It
   shares **that file and the local files it references** (images, CSS, scripts, and what the
   CSS references), bound to the address on the route to the device. Anything else in the
   folder is 404. It prints the URL, the log file and the PID, and writes an ownership record.
   - Sharing the whole folder needs `serve <dir> --share-dir`. Only use it after telling the
     user that everything in that folder becomes readable on the LAN, and getting their OK. It
     refuses `/`, `$HOME` and `/tmp` themselves.
   - `--inject-fit` inserts `scripts/tv-fit.js` into served `.html` without changing the file
     on disk. Use it for pages with a phone-layout breakpoint or a rich-html deck. Why that
     matters: `references/receiver-quirks.md`.

   From here on, **every exit path ends with step 7**, including a failed cast.

5. **Cast.** Run `python3 scripts/castctl.py cast -d "<device>" "<url>"` (add `--media` for a
   video, audio or image file: it uses catt's media receiver instead of the web view). It stops
   any running session, waits 2 s, casts, and retries once if the first attempt times out. A
   URL served in step 4 gets a cache-busting `_cast=<n>` appended; **any other URL is passed
   exactly as given**, so signed links and `?v=` video IDs survive. A failed retry exits
   non-zero: tell the user, then go to step 7.

6. **Verify.** "Accepted by the device" is not "showing".
   - **A page served in step 4:** read the log `serve` printed. A successful cast shows a
     `GET /<file>` **from the device's IP** within a few seconds. With `--inject-fit` it also
     shows a `/size?w=…&h=…` line with the receiver's real window size. If no GET shows up, see
     `references/troubleshooting.md` (firewall, stale session).
   - **An external URL or media:** there is no log here. Ask the user (or whoever is at the
     TV) whether it shows, and for media whether it plays. `castctl.py status -d "<device>"`
     shows the player state, which can reveal "loaded but paused/buffering". If nobody can
     check, report it as "sent to the device, not verified".

7. **Stop** when the user is done, or as soon as step 5 fails:
   `python3 scripts/castctl.py stop -d "<device>" --server <port>`. It stops the cast, then the
   server from step 4, **only if** that server's ownership record still matches the live
   process; otherwise it refuses and signals nothing. A failing device stop doesn't skip the
   server stop. For an external URL there is no server: use `stop -d "<device>"` alone. Never
   stop a server by port number with `kill`/`lsof`. Tell the user the previous app has to be
   restarted from their phone or remote.

To show an updated local file, overwrite it and run `cast` again: it already stops first and
bumps `_cast=`.

## Media and other pages

`cast_site` loads any URL in the TV's web view, so dashboards, single pages, images (`.png`,
`.svg`) and HTML5 video pages all go through steps 4–6. For a plain video or audio file, use
`cast --media`: catt's default media receiver has its own player controls, and the file can be
local-served (step 4) or a URL on the web.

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
| `serve <file> [--for IP] [--port N] [--bind IP] [--inject-fit]` | Background server for one page and what it references. `serve <dir> --share-dir` shares a folder (after the user agrees). The ownership record goes to `$XDG_RUNTIME_DIR/lan-cast/<port>.json`, the log to `<port>.log`. |
| `cast -d <device> <url> [--media] [--bust]` | Stop, wait, cast, one retry on `RequestTimeout`. `_cast=` only on URLs served here (or with `--bust`). |
| `info -d <device>` / `status -d <device>` | Pass-through to catt. |
| `stop [-d <device>] [--server PORT]` | `catt stop`, and/or stop the server on PORT if its ownership record verifies (PID alive, same start time, that PID listening). Missing, stale or ambiguous records are refused. |

All commands exit non-zero with a one-line `castctl: …` reason on failure.
