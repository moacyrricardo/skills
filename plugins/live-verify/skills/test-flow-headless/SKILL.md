---
name: test-flow-headless
description: Verify a specific feature against an already-running local app and return a verdict with browser or HTTP evidence. Use for screenshots, interaction recordings, or API checks.
---

Identify the expected behavior, target URL and requested evidence from the user's request.
Use the project's dev-server and UI evidence instructions (including `AGENTS.md` and
`CLAUDE.md` where present) for routes, test accounts and tooling. Check the supplied
instance is reachable. If it is down, return the failed check to the caller, who owns
the server lifecycle.

Create a fresh artifact directory with `mktemp -d` for each run. Keep screenshots,
frames, logs and captured responses there. Use a project-provided test account or
fixture for authenticated checks and omit credentials from evidence.

- **API behavior.** Exercise the requested endpoint with the project's HTTP client or
  curl. Record the method, URL, status and relevant response fields. Compare the
  actual status and payload with the expected result.
- **Visual behavior.** Use the project's browser harness, or headless Firefox with
  geckodriver. Set the requested viewport, run the interaction and wait for the expected
  UI state. Capture one PNG for a static result. For a transition, capture the initial
  state and each meaningful change, then assemble the ordered frames into a GIF. Keep
  each run's driver session and frames independent and close the session when done.
- **Partial evidence.** If browser capture fails, preserve the failure details. An HTTP
  check can establish the backend behavior. Mark the visual result as unverified.

Return PASS or FAIL with the expected and observed behavior, the method and the
absolute artifact paths (or a short redacted HTTP transcript). Use BLOCKED if the
environment prevented verification. Leave the product code and server lifecycle to
the caller and return evidence locally for the caller to publish.
