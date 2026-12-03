---
name: run-local-dev
description: Start or reuse the project's local development server and return its verified base URL for manual testing or live feature verification.
---

Read the project's dev-server recipe in its instructions (including `AGENTS.md` and
`CLAUDE.md` where present). Identify the start command, profile, base URL, port and
readiness check. If the recipe is missing, infer these from the project's scripts or
configuration and say what you inferred. Use port 8080 only as a fallback.

1. Check the documented URL and readiness signal before launching anything. Reuse a
   healthy instance of this project. If an unrelated process owns the port, report the
   conflict and leave that process running.
2. Start the documented command in the project directory using a background process or
   persistent terminal. Capture its output in a per-run log. Poll the project's health
   endpoint, log message or other readiness signal for up to the documented startup time
   (about two minutes by default). If it exits early or times out, report the failed
   check, log path and relevant output.
3. Once ready, return the verified base URL. Include a LAN URL for on-device checks
   when the server listens on a reachable interface. Leave the server running and give
   the project's stop command or the PID/session of the instance you started.

Read-only checks can share a server. When the caller needs concurrent runs that write
data, use the project's isolation recipe with both a separate port and a disposable
database or schema for each instance. Pass the actual base URL to each caller.
