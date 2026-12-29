# Companion HTTP API

`scripts/companion.py` is a stdlib `ThreadingHTTPServer`. The server is the only clock: every
page follows its state, and any command restarts the slide timer.

## Pages

| Path | Answers |
| :-- | :-- |
| `GET /tv` | The deck, with `tv-fit.js` and `tv-client.js` inserted before `</body>`. The file on disk isn't changed. `?poll=1` forces polling instead of SSE. Add `?v=<n>` when casting, to beat the receiver's cache. |
| `GET /remote` | The phone page. It reads `k` from its own URL and sends it with each command. |
| `GET /r` | `302` to `/remote?k=<token>`: the short URL to type on a phone. |
| `GET /` | `302` to `/remote`, without the token, so that page is read-only. |

## API

| Request | Answers |
| :-- | :-- |
| `GET /api/deck` | `{"title", "slides": [{"n", "over", "title", "notes"}]}`, parsed on the server. It is re-parsed when the file changes. |
| `GET /api/state` | `{"slide" (0-based), "count", "playing", "seconds", "remaining", "rev", "tv_age", "tv_size"}`. Add `?tv=1` to count the request as the TV being alive (`tv_age`). |
| `GET /api/events` | Server-Sent Events. It sends `retry: 1000` first, then a `state` event (same JSON as `/api/state`) at once, and one more on each change. A `: keepalive` comment follows after 15 s of quiet. `?tv=1` as above. |
| `POST /api/cmd` | Body `{"action": …}`. Needs the token in the `X-Cast-Token` header or as `?k=`. Answers `200` with the new state, `400` for an unknown action or bad JSON, and `403` for a missing or wrong token (logged as `cmd refused: …`). |
| `GET /size?w=&h=&dpr=&vw=&vh=&reflow=&k=` | The TV's beacon. It is logged, kept as `tv_size`, and answers `204`. |
| anything else | A file the deck references (see `deck-contract.md`), or `404`. With `--no-static` it is always `404`. |

### Actions

| `action` | Effect |
| :-- | :-- |
| `next` | Next slide. **Stops at the last one.** |
| `prev` | Previous slide, stopping at the first. |
| `go` + `n` | Jump to slide `n` (1-based, clamped). |
| `play` / `pause` / `toggle` | Auto-advance on, off, or flipped. Auto-advance **loops** from the last slide to the first. |
| `speed` + `seconds` | Seconds per slide, clamped to 2–600. |

## Options

```
companion.py <deck.html> [--port 8765] [--bind <addr>] [--seconds 15] [--play]
                         [--token <t>] [--no-static]
```

`--token` defaults to a random `secrets.token_urlsafe(16)` per run. `--bind` defaults to the
address on the default route; the skill passes the address on the route to the chosen device.

## Ownership record

At start-up the companion writes `${XDG_RUNTIME_DIR:-$TMPDIR/lan-cast-<uid>}/lan-cast/<port>.json`:
`{kind: "cast-present", pid, start_time, bind, port, started_at, deck}`, in the same format
as lan-cast's `castctl.py serve`. It removes the record on a clean exit (Ctrl-C, SIGTERM).
`castctl.py stop --server <port>` uses it to stop this server and nothing else.

## Liveness on the remote

The remote shows "TV connected" while `tv_age` < 25 s. The TV refreshes it with every SSE
wake-up (at least every 15 s) or with every poll. "server lost" means the remote has heard
nothing from the server for 20 s.
