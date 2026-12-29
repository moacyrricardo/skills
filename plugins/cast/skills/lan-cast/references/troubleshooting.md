# Troubleshooting

## Trust the server log

The only proof that a cast worked is a `GET` **from the device's IP** in the log that
`castctl.py serve` printed (`$XDG_RUNTIME_DIR/lan-cast/<port>.log`). catt can print "Casting…"
and `status` can say `DashCast · Application ready` while the TV loaded nothing.

A check from this machine (`curl http://<lan-ip>:<port>/…`) can fail in a sandboxed shell even
when the TV can reach the server, and it can succeed when the TV can't. Don't treat either
result as proof.

## The TV shows a blank page, or the log shows no GET

1. **Stale DashCast session.** Casting over a running session doesn't load the new URL.
   `castctl.py cast` stops first. If you used catt directly, stop, wait, and cast again.
2. **Local firewall.** This is the usual cause when the log stays empty. Allow the port for the
   LAN only, for example `sudo ufw allow from <lan-range> to any port <port> proto tcp`. This
   needs the user to run it, because it changes the system.
3. **Wrong interface.** The server binds to the address on the default route. If the TV is on
   another interface (for example Ethernet vs Wi-Fi), find the right address with
   `castctl.py lan-ip --for <device-ip>` and pass it as `serve --bind <addr>`.
4. **The page loaded but looks wrong** (cut off, phone layout, empty): read the `/size` line,
   then see `receiver-quirks.md`. `vh=0` means the grid-row problem, and `reflow=1` means the
   page switched to its phone layout.

## Stopping

```bash
python3 scripts/castctl.py stop -d "<device>" --server <port>
```

It stops the cast, then the server **only if its ownership record verifies**. Every server
`castctl.py serve` or cast-present's `companion.py` starts writes
`$XDG_RUNTIME_DIR/lan-cast/<port>.json` (PID, OS start time, bind address, port). `stop`
signals that PID only when it is alive, has the same start time, and is the one listening on
the port. Otherwise it prints why and signals nothing:

| Message | Meaning | What to do |
| :-- | :-- | :-- |
| `no ownership record` | This skill didn't start whatever is on that port. | Leave it alone. If the user wants it stopped, they stop it. |
| `stale record: pid … is gone` | The server already exited; the record is removed. | Nothing. |
| `… is now a different process` | The PID was reused by another program. | Nothing: don't signal it. |
| `… is not the process listening` / `ambiguous` | Another program took the port. | Leave it alone and tell the user. |

If the device stop fails (device off, catt missing), the server stop still runs, and the exit
code is non-zero. Never stop a server by port with `kill "$(lsof -ti …)"` or `pkill -f`: the
port may belong to someone else by now.

A server started as a background job reports exit code 143 when it is killed. That's the
normal SIGTERM, not a failure.

The app that was playing before the cast doesn't come back on its own. The user restarts it
from a phone or the TV remote.
