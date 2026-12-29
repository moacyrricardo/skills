# skills

My personal [Claude Code](https://code.claude.com/docs) plugins — custom skills, agents, and
commands I use every day, published as an installable marketplace.

This repo is itself a **plugin marketplace** (`moacyr-skills`). Each plugin lives under
[`plugins/`](./plugins) and is independently installable.

> 📖 **New here?** The [Spec Workflow guide](./docs/spec-workflow-guide.md) walks through going
> from a rough idea to an open PR ([rich HTML version](./docs/spec-workflow-guide.html)).

## Install in Claude Code

```shell
# 1. Register this repo as a marketplace (once)
/plugin marketplace add moacyrricardo/skills

# 2. Install the plugins
/plugin install spec-workflow@moacyr-skills   # pulls live-verify automatically (it depends on it)
/plugin install rich-html@moacyr-skills       # report, decide, branch-review, presentation (interactive HTML deliverables)
/plugin install prototype@moacyr-skills       # mockup — clickable HTML mocks in the product's own look
/plugin install utils@moacyr-skills           # standalone helpers (currently: stacked-merge)
/plugin install cast@moacyr-skills            # lan-cast, cast-present — show things on a Cast TV, present with a phone remote
# (live-verify installs with spec-workflow; grab it alone if that's all you want:
#  /plugin install live-verify@moacyr-skills)

# 3. Activate in the current session
/reload-plugins
```

Update later with `/plugin marketplace update moacyr-skills`.

Prefer to try before installing? Clone the repo and point Claude Code at a plugin directly:

```shell
claude --plugin-dir ./plugins/spec-workflow --plugin-dir ./plugins/live-verify --plugin-dir ./plugins/rich-html --plugin-dir ./plugins/prototype --plugin-dir ./plugins/utils --plugin-dir ./plugins/cast
```

> Plugin commands and skills are **namespaced** by the plugin, so `/build` becomes
> `/spec-workflow:build` once installed, and `run-local-dev` becomes `/live-verify:run-local-dev`.
> Agents are referenced by scoped name, e.g. `spec-workflow:autopilot`, `live-verify:test-flow-headless`.

## Install in Codex

The `prototype`, `live-verify` and `cast` plugins expose native Codex skills. Add this
marketplace once, then install the plugins you want:

```sh
codex plugin marketplace add moacyrricardo/skills
codex plugin add prototype@moacyr-skills
codex plugin add live-verify@moacyr-skills
codex plugin add cast@moacyr-skills
```

To try a local checkout, run `codex plugin marketplace add "$PWD"` from the repo root
in place of the first command. In Codex, select a skill by name and supply the task:

| Skill | Example request |
| --- | --- |
| `$prototype:mockup` | Mock up a compact filter on the existing orders page. |
| `$live-verify:run-local-dev` | Start the dev server for this checkout and give me its URL. |
| `$live-verify:test-flow-headless` | On the running app, apply the orders filter and capture the result. |
| `$cast:lan-cast` | Show `dashboard.html` on the living-room TV. |
| `$cast:cast-present` | Present `deck.html` on the TV with my phone as the remote. |

## Install in Antigravity (`agy`)

The `cast` plugin's skills are plain Agent Skills, and agy converts the Claude plugin when it
installs it. agy doesn't parse this marketplace's `marketplace.json`, which uses string
`source` entries, so install from a local checkout of the plugin folder:

```sh
git clone https://github.com/moacyrricardo/skills
agy plugin install ./skills/plugins/cast    # installs the lan-cast and cast-present skills
agy plugin list                             # cast (enabled, 0.1.0) — 2 skills
```

## Plugins

### `spec-workflow` — spec-driven development

A workflow for turning decisions into shipped code through a durable, numbered catalog.
The unit of work is a **spec** (a decision, ready to build) or a **concern** (exploratory);
each lives as `specs/NNN-status-slug.md` and moves `todo → doing → done` by being renamed.
Depends on **`live-verify`** (below) for the live-app proof step.

**Commands**

| Command | What it does |
| :------ | :----------- |
| `new` | Create a new spec/concern in the `specs/` catalog (always on `main`). |
| `start` | Find/create a Linear issue, mark the spec `doing`, cut the feature branch. |
| `build` | Implement a spec end-to-end — code, tests — then hand off to `finish`. |
| `eval` | Read-only, thorough evaluation of the branch against its spec. |
| `finish` | Update the spec (status, branch, summary) and create the final commit. |
| `ship` | Drive a ready spec to an open PR via the `autopilot` agent, with evidence comments. |
| `test-live` | Verify a shipped feature against the running app and attach the proof to the PR/Linear (orchestrates `live-verify`). |
| `plan` | Produce a planning table from the catalog. |
| `setup` | Preemptively configure the workflow for a project: infer what it can from the codebase, ask for the rest, write it to `CLAUDE.md`. |
| `redteam` | Adversarially stress-test a `todo`/`doing` spec for gaps and inconsistencies. Report-only, cites spec text, never fabricates or acts. |
| `audit` | Check the catalog's structural integrity — CATALOG↔files, number collisions, cross-reference graph, and `NNN-assets/` link integrity. Report + fix proposal (applies mechanical fixes on confirm). |

**Agent**

| Agent | What it does |
| :---- | :----------- |
| `autopilot` | Autonomously drains the `todo` backlog, building each spec to an open PR. Never merges. |

**Skill**

| Skill | What it does |
| :---- | :----------- |
| `spec-conventions` | The shared model the commands and `autopilot` build on: concern vs spec, `NNN-status-slug` naming, the `todo→doing→done` lifecycle, the per-status section templates, and the `specs/` catalog + `CATALOG.md` index. Single source of truth — the commands reference it rather than restating it. |

### `live-verify` — prove a feature works against a running app

Reusable primitives with **no spec/tracker coupling** — usable on any project. `spec-workflow`
builds on these, but you can install `live-verify` alone to verify a feature and get a gif/screenshot.
It captures evidence; it never publishes — the caller does.

| Component | Type | What it does |
| :-------- | :--- | :----------- |
| `run-local-dev` | command | Start/confirm the project's local dev server (generic; reads `CLAUDE.md`). |
| `test-flow-headless` | agent | Exercises a feature against a running app (Firefox via geckodriver, or curl) and returns a verdict plus a screenshot/gif/text artifact. |

### `rich-html` — interactive HTML deliverables

Turn your work into rich, **self-contained interactive HTML** files. No spec or tracker coupling —
usable on any project; the tools just *point at* whatever sources are around.

> 📖 **Guide:** [`docs/rich-html-guide.md`](./docs/rich-html-guide.md) — the walkthrough, with the
> three-track diagram and the `html-doc` format rules in the [rich HTML version](./docs/rich-html-guide.html).

| Command | What it does |
| :------ | :----------- |
| `report` | Synthesize a readable document from heterogeneous sources (docs, trackers, PRs, git, code, logs) after asking what angle/audience you need. Cross-checks sources; conclusion up top, evidence one expand away. **Read-only.** |
| `decide` | Aggregate the decisions waiting on you (concern options, PR-review forks, "needs decision" issues, autopilot escalations) into one surface where each expands in place to its real context — then emit **one prompt** to hand back to an agent to execute them all. |
| `branch-review` | Turn a branch or PR diff into a filterable HTML review: the full diff sliced by facet (code/tests/docs/spec) and regrouped by change-type — *why* each cluster exists, named by intent — with a summary that recomputes as you filter. **Read-only.** |
| `presentation` | Turn a story (its beats, in order) and its real sources into a self-contained slide deck: one full-screen 16:9 slide at a time, keyboard/button/swipe navigation, speaker notes and a print view, each slide one claim with the evidence that proves it. Renders every slide to check it. **Read-only** — never re-captures the product. |

All four build on the **`html-doc`** skill, the shared format contract (self-containment / Artifact
CSP, theme-awareness, the expandable-context pattern) so the outputs feel like one system.
`report` is for facts *about* things; `decide` is for the forks *between* them; `branch-review` is
for what a change *does*; `presentation` is for telling a story to an audience, one slide at a time.

### `prototype` — clickable mocks in the product's own look

Turn a half-formed UI/flow idea into a **faithful, clickable HTML mock** — *before* you know the
flow. No spec or tracker coupling; it just inspects whatever product is around.

> 📖 **Guide:** [`docs/prototype-guide.md`](./docs/prototype-guide.md) — the walkthrough, with the
> preflight diagram and fidelity ladder in the [rich HTML version](./docs/prototype-guide.html).

| Command | What it does |
| :------ | :----------- |
| `mockup` | Runs a preflight to decide its **fidelity basis**, then builds the mock. If you're changing an existing screen it **clones the real status-quo page and applies only your change** (a true delta in context); for a net-new surface it composes from the design system. If there's no design system it climbs a ladder — product signals → domain archetype (labeled) → ask you — never a neutral fallback. Declares the basis in a toggleable annotation overlay and emits one self-contained HTML+CSS+JS file. |

A mock **is** the product (a facsimile), not a document about it — so unlike `rich-html` it matches
the product's *real* theme (even light-only), carries no document chrome, and prizes fidelity over
legibility. A finished mock is a natural seed for a spec-workflow **concern**'s design reference.

### `cast` — show things on a Cast TV, present with a phone remote

Two plain Agent Skills (`SKILL.md` + `scripts/` + `references/`) that work the same in Claude
Code, Codex and agy. The scripts are stdlib Python. The one external tool is
[catt](https://github.com/skorokithakis/catt), which the skill installs into its own venv.

| Skill | What it does |
| :---- | :----------- |
| `lan-cast` | Shows a URL, a local page, an image or a video on a Google Cast screen on the LAN. It covers discover, serve, cast, verify and stop, and handles the DashCast receiver's quirks: stop before re-casting, retry a first-cast timeout, cache-busting on its own URLs, and fit to the 959 × 539 window. It checks what is playing and asks before interrupting it, serves only the chosen page and what it references, casts external URLs unchanged, and stops only servers whose ownership record it can verify. |
| `cast-present` | Presents a rich-html deck on a Cast screen with a phone as the remote. A companion server serves the deck to the TV and a remote page to the phone, and owns the slide timer. A per-run token guards commands. It serves; casting goes through `lan-cast`. |

Tests (not installed with the skills): `python3 -m unittest discover plugins/cast/tests` and
`node plugins/cast/tests/drive.mjs` (headless Chromium). Casting to a real TV is a manual step.

### `utils` — general-purpose helpers

A catch-all/playground for standalone tools that don't belong to a specific workflow. Grows as
I add small helpers; nothing here depends on the other plugins.

| Command | What it does |
| :------ | :----------- |
| `stacked-merge` | Squash-merge a PR or a chain of stacked PRs into `main`, handling the `--onto` rebase bookkeeping between each merge. Presents the plan for confirmation before executing. |

**Conventions this assumes.** These are extracted from my own setup, so they lean on a few
project conventions you can adapt. Nothing project-specific is hardcoded in the commands —
per-project values are read from the target repo's `CLAUDE.md` (the file Claude Code already
auto-loads). A minimal block:

```markdown
## Spec workflow
Linear team: ABC          # your Linear team key — start reads this, or asks and appends it

## Dev server
Start: <command>          # run-local-dev / test-flow-headless read this
Port:  <port>
Ready: <readiness signal>
```

- A `specs/` directory used as a numbered decision catalog (`NNN-status-slug.md`).
- [Linear](https://linear.app) for issue tracking (`start`, `ship`), keyed off the
  `Linear team:` line above. Swap in your own tracker or drop these steps if you don't use it.
- A `## Dev server` section in the project's `CLAUDE.md` that `run-local-dev` reads.
- GitHub + the `gh` CLI for PRs.

**One plugin caveat — running `autopilot` hands-off.** Claude Code ignores the `permissionMode`
field on plugin-shipped agents, so out of the box `autopilot` prompts on each edit instead of
auto-accepting them. Two ways to restore the hands-off behavior:

- **Auto-approve edits via `settings.json` (simplest).** `autopilot`'s only edit tools are `Edit`
  and `Write`, so add these to `permissions.allow` in `~/.claude/settings.json`:

  ```json
  {
    "permissions": {
      "allow": ["Edit(**)", "Write(**)"],
      "deny":  ["Edit(**/.env)", "Write(**/.env)", "Edit(**/.git/**)", "Write(**/.git/**)"]
    }
  }
  ```

  `deny` always wins over `allow`, so keep (or extend) a deny list for anything edits must never
  touch. **Scope note:** `permissions.allow` is **global to every session**, not scoped to
  `autopilot` — all your sessions will auto-accept edits, not just the agent. If that's too broad,
  use the next option instead.

- **Copy the agent local (keeps it scoped).** Copy `agents/autopilot.md` into your own
  `~/.claude/agents/` and add `permissionMode: acceptEdits` to its frontmatter. `permissionMode`
  *is* honored for local (non-plugin) agents, so auto-accept applies only when that agent runs —
  no global change. The trade-off is a local copy that won't track plugin updates.

## Repository layout

```
.
├── .claude-plugin/
│   └── marketplace.json          # marketplace catalog (this repo)
├── plugins/
│   ├── spec-workflow/            # depends on live-verify
│   │   ├── .claude-plugin/plugin.json
│   │   ├── commands/             # 11 slash commands
│   │   └── agents/               # autopilot
│   ├── live-verify/             # standalone verification primitives
│   │   ├── .claude-plugin/plugin.json
│   │   ├── skills/               # run-local-dev, test-flow-headless
│   │   └── agents/               # test-flow-headless
│   ├── rich-html/               # interactive HTML deliverables (no spec coupling)
│   │   ├── .claude-plugin/plugin.json
│   │   ├── commands/             # report, decide, branch-review
│   │   └── skills/               # html-doc (shared format contract)
│   ├── prototype/              # clickable HTML mocks in the product's own look
│   │   ├── .claude-plugin/plugin.json
│   │   └── skills/               # mockup
│   ├── cast/                    # show things on a Cast TV (Claude Code, Codex, agy)
│   │   ├── .claude-plugin/plugin.json
│   │   ├── skills/               # lan-cast, cast-present (each with scripts/ + references/)
│   │   └── tests/                # unittest + headless browser test, not part of a skill
│   └── utils/                   # general-purpose helpers (playground)
│       ├── .claude-plugin/plugin.json
│       └── commands/             # stacked-merge
└── README.md
```

New plugins get their own directory under `plugins/` and an entry in `marketplace.json`.
A plugin declares a same-marketplace dependency via the `dependencies` array in its `plugin.json`
(e.g. `spec-workflow` lists `"live-verify"`), so installing it pulls the dependency automatically.

## License

MIT
