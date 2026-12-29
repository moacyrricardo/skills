Status: done
Branch: moacyrricardo/spec-004-cast-skills-build
PR:     #29 (stacked on the spec PR #28)

# 004 — cast: show a page on a LAN Cast device, and present a deck with a phone remote

> **Seed sources:** [`004-assets/seed/`](004-assets/seed/) holds the prototype this spec turns
> into a plugin: the casting guide (`cast-to-lan-device.md`, LAN address and device names
> anonymised), the companion server (`companion.py`, 437 lines), the phone page (`remote.html`)
> and the two-tab headless test (`drive.mjs`). They are the starting point, not the deliverable.

## Context

A session cast a rich-html deck to a Google TV on the LAN and wrote down how, as a guide. The
guide covers finding the device (`catt scan`, mDNS, `eureka_info`), finding this machine's LAN
address, serving the file, casting with `catt cast_site` (the DashCast receiver), fitting the
page to the receiver's small window (959 × 539 CSS px at dpr 2 on a 4K TV), the receiver's
quirks, and stopping.

A second session built a companion for decks. It is a stdlib-only Python server that serves the
deck to the TV at `/tv` with the fit injected, serves a phone remote at `/remote`, and owns the
slide timer. Both pages follow the server's state through Server-Sent Events, with polling as a
fallback. 16 of 16 headless checks passed. Its report (2026-12-17) listed these open items:

1. Static serving exposes every readable file in the deck's folder (all of `/tmp` for the
   example deck).
2. A manual Next on the last slide wraps to slide 1. The deck's own Next stops there.
3. There's no authentication. Anyone on the LAN who can reach the port can drive the deck.
4. It has not been cast to a real device yet, so SSE in the DashCast receiver is unproven.
5. Notes are plain text, and the title fallback misses slides with only `.over` and `p.big`.
6. `remote.html` has to sit next to `companion.py`.
7. There's no QR code for the remote URL.

The tools live in `~/.local/share` and `/tmp`. Only this machine has them, and only an agent
that has read the guide can use them. The user works in three agents (Claude Code, Codex,
Antigravity `agy`) and wants the same capability in all of them.

All three can install plugins from this marketplace. PR #27 showed that Codex picks up
`plugins/<p>/skills/<name>/SKILL.md` from a Claude marketplace plugin. `agy plugin install
<plugin>@<marketplace>` and `agy plugin validate` exist in the installed agy CLI.

## Decision

Add a new plugin, **`cast`**, with two skills. Each skill folder is a plain Agent Skill
(`SKILL.md` + `scripts/` + `references/`), so the same folder works in all three agents.

- **`lan-cast`** (generic). Shows a URL, a local file or media on a Google Cast screen on the
  LAN. It covers discover → serve → cast → verify → stop, and knows the receiver's quirks. It
  isn't tied to decks: dashboards, pages, images and video all go through it.
- **`cast-present`** (specialised). Presents a rich-html deck-shell deck on a Cast screen, with
  a phone as the remote. It starts the companion server, then casts `/tv` by following
  `lan-cast`, and gives the user the remote URL.

Rules that apply to both:

- **The skills compose through the agent, not through imports.** Codex and agy install skills
  per folder, so a `../lan-cast/scripts` path can break. `cast-present` serves and never casts
  by itself. Its `SKILL.md` tells the agent to cast the printed `/tv` URL with `lan-cast`.
  Anything both skills need, such as the TV fit snippet, is copied into each skill.
- **Nothing agent-specific goes in a `SKILL.md`.** Scripts are referred to relative to the
  skill's own folder. No `${CLAUDE_PLUGIN_ROOT}`, no slash-command syntax, no tool names from
  one agent.
- **Python stdlib only for the scripts.** The one external tool is `catt`, installed into a
  throwaway venv the way the guide's step 1 does it. Nothing system-wide.
- **Casting interrupts whatever the screen is showing**, so the skills check what is playing
  (`catt info`) and get the user's OK before the first cast to a device in a session.
- **Preflight before anything is served.** `catt` is provisioned, the device is found and
  checked, and the user has agreed to the interruption *before* any server starts. A missing
  tool, an empty scan or a declined cast ends the run with nothing listening.
- **Share only what was asked for.** Casting one local page serves that page and the local
  files it references, nothing else from its folder. Serving a whole folder needs the user's
  explicit OK and a flag that says so.
- **Stop only what this run started.** Every server either skill starts writes an ownership
  record. Stopping verifies the record against the live process before sending a signal, and
  refuses when the record is missing, stale or ambiguous. Nothing is ever stopped "by port".
- **Every abort cleans up.** If the cast fails, is declined, or the device stop errors, the
  server this run started is still stopped.
- **Leave other people's URLs alone.** A URL this plugin doesn't serve is cast byte for byte:
  no cache-busting parameter, no reordered query. "The device accepted the command" and "the
  viewer sees it" are reported as different things.

Fix the report's open items while porting:

| # | Item | Decision |
| :-- | :-- | :-- |
| 1 | Static files | Serve only files the deck references (`src`/`href`/`url()` in the deck, resolved inside its folder). Add `--no-static`. Everything else gets 404. |
| 2 | Next on the last slide | Manual `next` stops at the last slide. Only the auto-advance tick loops back to slide 1. |
| 3 | No auth | Add a random token per run. The remote URL carries `?k=<token>`. `/api/cmd` without the right token gets 403. `/tv` and the read-only state endpoints stay open, because the receiver can't keep a secret anyway. |
| 4 | No real cast | Stays a manual acceptance step that needs the user's OK. It isn't a build blocker (see Known Gaps). |
| 5 | Title fallback | Add `.big` / the first paragraph after `.over`. Notes stay plain text. |
| 6 | `remote.html` placement | Keep it as its own file in `cast-present/scripts/`. A skill folder is installed whole, so this is safe. |
| 7 | QR code | Out of scope (see Known Gaps). Print the URL, plus the short form `http://<ip>:<port>/r`, which redirects to the tokenised remote. |

Review of PR #28 / #29 (2026-12-19), resolved 2026-12-28:

| # | Finding | Decision |
| :-- | :-- | :-- |
| R1 | Casting one page served its whole folder | `castctl.py serve <file>` serves the file plus the local files it references (same allowlist as the companion). `--share-dir` serves the folder and is only used after the user agrees to it. |
| R2 | Stop could hit an unrelated listener on a reused port | Ownership records for both servers (below). `stop` verifies PID, start time and listening address, and refuses otherwise. |
| R3 | The companion published the deck before preflight; aborts left it running | `cast-present` runs `lan-cast`'s preflight (ensure → devices → info → consent) first, binds to the route for that device, and stops its own server on every abort. Device-stop errors never skip local cleanup. |
| R4 | External URLs had no verification path | Local pages: verify by the device's `GET` in the server log. External URLs: ask the viewer to confirm, otherwise report "sent, not verified". Stopping an external cast stops the device only. |
| R5 | `?v=` cache-busting rewrote external queries | Cache-busting only for URLs this run serves (or `--bust`), as an appended `_cast=<n>` that keeps the existing query and fragment verbatim. Everything else is cast exactly as given. |
| R6 | Rapid speed taps on the remote raced | The remote keeps a pending target and sends nudges one at a time; the browser test delays replies and waits for the intended value. |

## Implementation

### Layout

```
plugins/cast/
├── .claude-plugin/plugin.json        # name "cast", version 0.1.0
├── skills/
│   ├── lan-cast/
│   │   ├── SKILL.md
│   │   ├── scripts/
│   │   │   ├── castctl.py            # stdlib CLI around catt (see below)
│   │   │   └── tv-fit.js             # the guide's §5b fit + /size beacon, no auto-advance
│   │   └── references/
│   │       ├── setup.md              # guide §1: catt in a venv
│   │       ├── devices.md            # guide §2: scan, mDNS, eureka_info, other device types
│   │       ├── receiver-quirks.md    # guide §5, §5b, §6: stop first, retry, cache-busting, 959×539, no keys
│   │       └── troubleshooting.md    # firewall, "trust the server log", ownership-checked stop (§4, §7)
│   └── cast-present/
│       ├── SKILL.md
│       ├── scripts/
│       │   ├── companion.py          # from the seed, with the fixes above
│       │   ├── remote.html           # from the seed, token-aware
│       │   └── tv-client.js          # the injected TV client, moved out of the Python string
│       └── references/
│           ├── deck-contract.md      # what a deck must provide
│           └── api.md                # the HTTP API
└── tests/
    ├── fixtures/deck/deck.html       # a synthetic 8-slide deck built with the rich-html deck shell
    ├── fixtures/deck/img.svg         # one referenced image; a sibling secret.txt is NOT referenced
    ├── test_companion.py             # stdlib unittest, runs the server in-process on 127.0.0.1
    ├── test_castctl.py               # stdlib unittest, catt mocked by a fake on PATH
    └── drive.mjs                     # the seed's CDP two-tab test, made to fit the new layout
```

`tests/` sits outside the skill folders so it doesn't get installed. Register the plugin in
`.claude-plugin/marketplace.json` and give it a README section, including Codex and agy install
lines next to the existing "Install in Codex" section.

### `lan-cast`

`SKILL.md` frontmatter has `name: lan-cast` and a description that fires on "cast / show / put
… on the TV / Chromecast / Google TV / Nest Hub". The body is the procedure:

Steps 1–3 are the **preflight**. Nothing is served until they have all passed. If any fails or
the user declines, stop there: nothing is running yet.

1. Make sure `catt` is available (`castctl.py ensure`).
2. Find the device (`castctl.py devices`). If the user names a device that isn't in the list,
   show the closest names. Screens only, since `catt scan` also lists speakers.
3. Check what the device is playing (`castctl.py info -d <device>`), and ask the user before
   interrupting it.
4. If the target is a local file, serve it (`castctl.py serve <file> --for <device-ip>`). That
   shares the file and the local files it references. Ask before using `--share-dir`.
5. Cast (`castctl.py cast`), which does stop → wait → cast → one retry on timeout. It adds a
   cache-busting `_cast=<n>` only to URLs this run serves. A failed cast exits non-zero: go to
   step 7.
6. Verify. For a page this run serves: a `GET` from the device's IP in the server log. For an
   external URL or media: there is no log, so ask the viewer whether it shows (and plays). If
   nobody can check, report "sent to the device, not verified". Never report catt's "Casting…"
   as success.
7. Stop (`castctl.py stop -d <device> [--server <port>]`). It stops the device, then the server
   this run started, checked against its ownership record. A device error doesn't skip the
   server stop. For an external URL there is no server: stop the device only.

`references/` holds the guide's detail, split by topic, so the `SKILL.md` stays short. Use
placeholders only: no real IPs and no device names from this network.

`castctl.py` subcommands. All of them print what they did and exit non-zero with a one-line
reason on failure:

| Subcommand | Does |
| :-- | :-- |
| `ensure` | Finds `catt` on PATH, then in `$CAST_VENV` (default `${XDG_CACHE_HOME:-~/.cache}/lan-cast/venv`). If neither has it, creates that venv and pip-installs `catt`. Prints the path. |
| `devices [--json]` | `catt scan`, parsed to `{ip, name, model, screen}`. `screen` is false for known audio-only models (Nest Mini, Google Home, Chromecast Audio, groups). |
| `lan-ip [--for <device-ip>]` | The address on the route to the device (or the default route). It uses a UDP-connect trick and sends no packet. |
| `serve <file> [--for <device-ip>] [--port N] [--share-dir]` | Starts a stdlib server in the background, bound to the address on the route to the device. It serves `<file>` and the local files it references (`src`, `href`, CSS `url()`, resolved inside its folder); anything else is 404. `--share-dir` serves the whole folder instead and still refuses `/`, `$HOME` and `/tmp`. Writes an ownership record and prints the URL. |
| `cast -d <device> <url> [--media] [--bust]` | `stop`, waits 2 s, runs `cast_site` (or `cast` with `--media`), and retries once on `RequestTimeout`. Exits non-zero after a failed retry. Adds `_cast=<n>` only when the URL is served by a server with a live ownership record, or with `--bust`; it is appended to the original query string, which is otherwise kept verbatim with its fragment. Prints "accepted by the device", never "showing". |
| `info -d <device>` / `status -d <device>` | Pass-through to catt. For media, `status` reports the player state so "loaded but not playing" is visible. |
| `stop [-d <device>] [--server <port>]` | `catt stop` when `-d` is given. With `--server`, stops the server on that port **only if** its ownership record verifies (below). A failing device stop is reported and the server stop still runs. Exit code is non-zero if either part failed. |

**Ownership records.** Both `castctl.py serve` and `companion.py` write
`${XDG_RUNTIME_DIR:-$TMPDIR}/lan-cast/<port>.json` at start-up: `{kind, pid, start_time, bind,
port, started_at}`. `start_time` is the process start time from the OS (`/proc/<pid>/stat` on
Linux, `ps -o lstart=` elsewhere). The server removes its record on clean exit. `stop --server`
signals the PID only when the record exists, the PID is alive, its start time matches, and that
PID is listening on `bind:port` (checked with `lsof -a -p <pid> -iTCP:<port> -sTCP:LISTEN`, or
`/proc/net/tcp` + the PID's socket inodes). Missing, stale (PID gone or start time differs) or
ambiguous (more than one record or listener) → refuse, say why, delete a stale record, and
signal nothing. Since the skills share no code, the companion carries its own copy of the
record writer; the file format is the contract.

`tv-fit.js` is the §5b snippet: it adds `html.tv`, hides deck chrome when present, forces one
grid row, scales a 1280 × 720 `.stage` when present, and sends the `/size` beacon. It does
nothing on pages that have no `.stage`, apart from the beacon. `castctl.py serve --inject-fit`
serves `.html` files with it inserted before `</body>`. Files on disk are never changed.

### `cast-present`

`SKILL.md` frontmatter has `name: cast-present` and a description that fires on "present /
show this deck on the TV, with a remote". The procedure:

1. Check the deck meets the contract (`deck-contract.md`). If it doesn't, tell the user. Don't
   try to cast a deck that doesn't fit the contract.
2. Check `lan-cast` is installed. If it isn't, tell the user to install the `cast` plugin and
   stop. Don't re-implement casting here.
3. Run `lan-cast`'s preflight (its steps 1–3: ensure, devices, info, consent). If any fails or
   the user declines, stop: nothing has been served.
4. Start `python3 scripts/companion.py <deck> --bind <lan-ip for the device> [--port]
   [--seconds] [--play]` in the background (`castctl.py lan-ip --for <device-ip>` gives the
   address). It writes its ownership record and prints the deck title and slide count, the TV
   URL, the remote URL with its token, and the short `/r` URL. From here on, **every exit path
   runs step 7**.
5. Cast the TV URL with `lan-cast` step 5. If it fails, go to step 7.
6. Give the user the remote URL. Verify by reading the server log for `GET /tv`,
   `/size…reflow=0`, and `/api/events?tv=1` or `/api/state?tv=1` from the device's IP.
7. Stop: `castctl.py stop -d <device> --server <port>`, which stops the cast and then the
   companion through its ownership record.

Changes to `companion.py` compared with the seed:

- **Static allowlist.** At parse time, collect `src`, `href` (not `#…`, not absolute URLs) and
  CSS `url(…)` values. Resolve them inside the deck's folder. Serve only that set, re-collected
  when the deck's mtime changes. `--no-static` turns serving off.
- **Next clamps.** `command("next")` uses `min(count - 1, slide + 1)`. `_tick` keeps the modulo.
- **Token.** Use `secrets.token_urlsafe(16)` unless `--token` is given. `POST /api/cmd` needs
  `X-Cast-Token: <token>` or `?k=<token>`. Without it the server answers 403 and logs one line.
  `remote.html` reads `k` from its own URL and sends it. `GET /r` answers 302 to
  `/remote?k=<token>`.
- **Title fallback.** heading → `aria-label` → `.big` / first `p` → `.over` → "Slide N".
- **Ownership record.** Written at start-up in the format above and removed on clean exit
  (normal return, Ctrl-C, SIGTERM).
- **Remote speed control.** `remote.html` keeps a pending target: each −/+ tap moves the target
  from the last value it asked for (not the last reply), and only one `speed` command is in
  flight at a time; when it returns, the latest target is sent if it differs.
- **Files.** The TV client moves to `tv-client.js` and the fit to its own block. Both are read
  from the script's folder and injected before `</body>` as they are today.
- Keep everything else: the server is the only clock, any command restarts the slide timer,
  SSE with a 15 s keepalive and `retry: 1000`, the TV falls back to polling after 4 s of
  silence, `?poll=1`, the `/size` beacon, `tv_age` for "TV connected", and `ThreadingHTTPServer`.

### Tests

Run with `python3 -m unittest discover plugins/cast/tests` and, for the browser test,
`node plugins/cast/tests/drive.mjs`. All of them must pass before finishing.

- `test_companion.py`, server in-process on 127.0.0.1 with a random port:
  - `/api/deck` gives 8 slides, and the fallback titles are as expected.
  - `next` on the last slide stays there. A tick with `seconds=2` past the last slide loops to
    slide 1.
  - `cmd` without the token gets 403, with the header 200, with `?k=` 200. `/r` answers 302 to
    the token URL.
  - `img.svg` (referenced) gives 200, `secret.txt` (sitting next to it) gives 404, `../` gives
    404, and with `--no-static` everything gives 404.
  - An unknown action gets 400. SSE sends `retry: 1000` and a `state` event right away.
  - Start-up writes an ownership record with the server's own PID and port; a clean shutdown
    removes it.
- `test_castctl.py`, with a fake `catt` script on PATH that records its arguments and can
  simulate one `RequestTimeout`:
  - `cast` runs stop → cast_site → retries once on the timeout; two timeouts exit non-zero.
  - `cast` of an external URL (`/watch?v=clip&poll=1#4`) passes it to catt byte for byte; a URL
    served by a recorded server gets `_cast=<n>` appended with its query and fragment intact.
  - `devices --json` marks the audio models `screen: false`.
  - `serve <file>`: the file and a referenced image give 200, an unrelated sibling gives 404.
    `--share-dir` serves the sibling and still refuses `/tmp`.
  - `stop --server`: stops a server with a valid record; refuses a missing record, a stale one
    (dead PID, or a different start time), and a replacement listener on the same port that
    isn't the recorded PID — and signals nothing in those cases.
  - `stop -d … --server …` with a failing `catt stop` still stops the server and exits non-zero.
- `drive.mjs`: the seed's 16 checks against the fixture deck, plus one check that the remote
  page sends its token (the TV moves, and no 403 appears in the log), plus a rapid-tap check:
  with the remote's replies delayed, two quick + taps from 2 s end at 5 s, and the test waits
  for that value instead of assuming the first reply wins.

### Install check

Install the plugin from a local checkout of this repo in each agent and confirm that both skills
show up, the same way PR #27 checked it:

- Claude Code: `claude plugin validate plugins/cast`.
- Codex: `codex plugin marketplace add "$PWD"`, `codex plugin add cast@moacyr-skills`, then
  check that both skills are listed.
- agy: `agy plugin validate plugins/cast`. Then install from the local marketplace, if agy
  supports that, and check that both skills are listed.

Record what each check printed in the PR.

## Known Gaps

- **A real cast is a manual acceptance step, not a build step.** It interrupts the user's TV,
  so it needs their OK. The PR lists the exact log lines to look for. Whether SSE survives in
  DashCast stays unproven until someone does it. Polling covers the case where it doesn't.
- **No QR code.** It needs a dependency or a hand-written encoder. The short `/r` URL is the
  stopgap.
- **Notes stay plain text.** Formatted notes would need an HTML sanitizer.
- **Google Cast with DashCast only.** AirPlay, Roku, and adb to Android/Fire TV stay as a table
  in `devices.md`, with nothing built for them.
- **Shutdown is not automatic.** If the agent session dies, a server keeps running until the
  user stops it. The ownership record lets a later `castctl.py stop --server` stop it safely.
- **The token is a convenience, not security.** It travels in the URL and in clear text on the
  LAN. The guidance stays: use a trusted network, and stop the server after the talk.
- **The seed's example deck stays out of the repo.** It is private product content. Tests use a
  synthetic fixture deck.
- **agy discovery has to be checked during the build.** The spec relies on `agy plugin
  install/validate` existing. If agy can't load skills from a marketplace plugin, document a
  manual install step (copy or symlink the skill folder) in the README instead of building an
  installer.

## Implementation Notes

Built as specified: the `cast` plugin at 0.1.0 with `lan-cast` and `cast-present`. Each skill
folder is a plain Agent Skill, all seven open items from the report are handled per the
Decision table, and the layout matches, with one extra file. Tests: 32/32 unittest and 18/18
browser checks (the seed's 16 plus two token checks). No real cast was done. That stays the
manual acceptance step in the PR body.

### How the build differed from the spec

- **`cast-present/scripts/tv-fit.js` exists.** The layout tree didn't list it, but the Decision
  ("the TV fit snippet is copied into each skill") and "both are read from the script's folder"
  call for it. It is a byte-identical copy of `lan-cast`'s, and
  `test_tv_fit_is_the_same_in_both_skills` keeps the copies in sync. `tv-fit.js` exposes
  `window.tvFit()`, so `tv-client.js` can re-apply the fit after a slide change.
- **`castctl.py`:**
  - `stop` takes `-d`, `--port` or both. The spec showed `-d` as required, but stopping only
    the server is useful.
  - `serve` adds `--bind` (needed for the wrong-interface case and for tests) and picks the
    first free port from 8765 when `--port` is omitted.
  - Its server answers the `/size` beacon with `204`.
  - Each `serve` writes its log to `<port>.log` next to `<port>.json`, and the log path is
    printed, so the agent has a file to "trust".
  - Killing by port uses `lsof -t -iTCP:<port> -sTCP:LISTEN`, with a `/proc/net/tcp` fallback
    when lsof is missing.
  - `CAST_STOP_WAIT` overrides the 2 s wait. Tests use it.
  - Audio-only detection: "hub" means a screen (the old "Google Home Hub" name). Then
    `audio`/`mini`/`google home`/`home max`/`group`/`speaker` mean audio. Anything else is
    assumed to be a screen.
- **`companion.py`:**
  - `make_server()` is factored out so tests run the server in-process.
  - Titles are clipped at 90 characters.
  - `GET /` still redirects to `/remote`, **without** the token. That page is read-only, and a
    remote opened without a token shows why up front. A 403 tells the user to open the printed
    URL.
  - The allowlist is not returned by `/api/deck`.
  - CSS `url()` is collected from `<style>` blocks and `style` attributes, but not from separate
    stylesheet files. This is documented in `deck-contract.md`.
- **Tests:**
  - `drive.mjs` starts its own companion on 127.0.0.1 with a fixed `--token`.
  - It opens the phone page through `/r`, to exercise the redirect.
  - It adds a second token check: a tokenless remote can't move the TV.
  - `CHROMIUM`, `CDP_PORT` and `CAST_TEST_OUT` are configurable. The fixture deck is generated
    from `deck-shell.html`, with the shell's style and script unchanged.
- **Install checks (agy):** `agy plugin validate plugins/cast` fails. agy wants its own manifest
  (`.antigravity-plugin`/`.gemini-plugin`), and `plugins/prototype` fails the same way. agy also
  can't parse this `marketplace.json`, because it expects object `source` entries. But
  `agy plugin install ./plugins/cast` converts the Claude plugin, installs both skills, and the
  converted copy validates. Per the Known Gap, the README documents that install step, with no
  installer built. Claude Code validates clean except for a cosmetic `ICON_MISSING` warning.
  Codex installs both skills from the local marketplace.
- **Codex copies `tests/` into its plugin cache.** They aren't loaded as a skill, and agy
  installs only the skills. So "tests aren't installed" holds per skill, not per plugin cache.
  Left as is, because the spec's test commands depend on that path.
- **Eval fix:** three `__pycache__/*.pyc` files from local runs were committed, and one was
  inside the skill folder. They were removed in a follow-up commit, and `.gitignore` now
  ignores `__pycache__/` and `*.pyc`.

### Review round (2026-12-19 review, fixed 2026-12-28)

Both PRs got a request-changes review. The spec's Decision now carries the resolutions (table
R1–R6), and the code follows it:

- **R1 scoped sharing.** `castctl.py serve <file>` follows `src`/`href`/`srcset`/`poster`,
  inline and `<style>` `url()`, and `url()` inside referenced CSS, all inside the page's
  folder. `HEAD` gets the same check as `GET`. `/` is 404 in single-file mode.
- **R2 ownership.** The server process writes its own record, so the PID and start time are its
  own rather than the launcher's. Start time is `/proc/<pid>/stat` field 22 on Linux (`ps -o
  lstart=` elsewhere). Listener lookup prefers `/proc` and falls back to `lsof`; if neither is
  available, stop refuses. Stop waits until the PID no longer listens, which also covers an
  exited child that its parent hasn't reaped yet.
- **R3 preflight.** This is procedure in the two `SKILL.md` files. The testable parts are
  tested: a failed retry exits non-zero, a failing or missing `catt` still lets
  `stop --server` stop the server, and `castctl.py stop --server` stops a real companion
  process through its record.
- **R4/R5 external URLs.** `served_by_us()` checks the URL's port against a verified record
  and its host against the recorded bind address. `--media` uses `catt cast`.
- **R6 speed taps.** The first version of the delayed-reply browser check had a regex escape
  inside a template string that broke the fetch wrapper, so it proved nothing. It was fixed
  and confirmed to fail on the pre-fix remote (ends at 3 s, 10/18) and pass on the fixed one
  (5 s, 18/18 on three runs).

Tests now: 47 unit tests (23 for the companion server, 24 for `castctl.py`) and 18 browser
checks, all passing.

### Deferred, for a human to file as a new spec

- **Make the marketplace agy-compatible**, so that `agy plugin install <plugin>@moacyr-skills`
  works for every plugin here. Either use object-form `source` entries, if Claude Code and Codex
  accept them, or ship an agy-side manifest. It concerns the whole marketplace, not 004. It
  wasn't created during this run because specs are created on `main`.

### Change division

The repo has no `CONTRIBUTING.md`, so the global conventions apply. The work is a single PR,
stacked on the spec PR #28:

1. The todo→doing flip.
2. The `lan-cast` skill, with `plugin.json`.
3. The `cast-present` skill.
4. Marketplace and README registration.
5. Tests.
6. The eval fix (`.pyc` cleanup).
7. The doing→done commit.
8. Review round: the spec update (cherry-picked from #28), then one commit each for lan-cast,
   cast-present, the remote, and the README, and this notes update.

Each commit is one concern, and none rewrote history. The only divergence is the stray
bytecode in commits 3 and 5, which commit 6 fixed.
