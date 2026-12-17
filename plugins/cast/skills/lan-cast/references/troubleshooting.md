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
python3 scripts/castctl.py stop -d "<device>" --port <port>
```

It kills the server **by port**: it asks `lsof` (or `/proc` on Linux) which PID is
LISTENing on that port and sends it SIGTERM. Never use a broad `pkill -f <pattern>`. It can
also match the shell that runs the command, or someone else's process.

A server started as a background job reports exit code 143 when it is killed. That's the
normal SIGTERM, not a failure.

The app that was playing before the cast doesn't come back on its own. The user restarts it
from a phone or the TV remote.
