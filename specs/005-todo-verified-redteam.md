# 005 — Verified red team (two isolated passes, portable skills)

## Context

`/spec-workflow:redteam` reviews a spec from its text alone. In practice the owner almost never
stops there. They ask for the same follow-up every time: run the red team as a **context-less
subagent on Fable**, then have a **second context-less agent, with read access to the code**,
check each finding: does it hold, and is its severity right? The owner then applies the
mechanical fixes right away, and the remaining decisions go to **one** `/rich-html:decide` page
on which contradictory choices can't be picked together.

A review of the owner's Claude Code sessions (2026-11-26 → 2026-12-29) found:

- **Asked 13 times in 7 projects.** Each time the flow was spelled out by hand, and each time the
  main thread improvised both agents' prompts.
- **The model pin drifts.** Every run used `general-purpose` with a per-call `model`. The red-team
  pass ran on Fable in 4 of 10 in-session runs, and the code check in 7 of 10. Fable was used only
  when the owner wrote "fable" right next to that step; otherwise the agent inherited the session
  model.
- **The flow gets forgotten.** In at least one run the owner had to ask whether the two passes
  had been run at all before a new spec was treated as reviewed.
- **The post-step needs a nudge.** In 3 runs the checker returned verdicts and severities, but
  nothing said which findings to fix now and which needed the owner, so the owner had to ask
  again. In one of them the decide page then carried a card that wasn't ready.
- **The second pass pays for itself.** In every run it changed the severity picture. Typical
  results: blocker/major/minor went from 3/10/8 to 2/6/13; the core finding of a run was
  refuted; the real blocker was a finding the red team had rated as a risk; new in-scope
  defects turned up that the red team missed.
- **One prompt shape needed no follow-up at all.** On an 8-spec run, the main thread wrote one
  shared *challenger brief* to a file and gave each checker a 3-line prompt pointing to it. The
  brief asked, per finding, for a **verdict** with `path:line` evidence, a **severity after
  challenge**, and a **class**: MECHANICAL (an exact old/new edit), DECISION (already in decide
  format) or OUT-OF-SCOPE. It also capped new findings at 3 and asked for a one-line tally. That
  brief was in effect an agent file; this spec makes it a permanent one.

The owner works in Claude Code, Codex and Antigravity (`agy`), and has run this flow from agy
panes too ("give the agy sessions directions to the spec-workflow files"). Today `spec-workflow`
is Claude-only: it ships `commands/` and `agents/` and no skills, so Codex loads none of it and
`agy plugin validate plugins/spec-workflow` counts 0 skills and 0 agents. The repo's other
plugins were made portable in place: `live-verify` and `prototype` turned their commands into
skills (5daea95), and `cast` was built as plain Agent Skills (004).

## Decision

- **D1. Build it inside `spec-workflow`, not in a new `process` plugin.** The flow is
  spec-specific: it reads `specs/`, uses `spec-conventions`, edits specs and ends in spec
  decisions. A separate plugin would be defined by "runs in several harnesses", which every
  plugin here should do, and it would depend on `spec-workflow` anyway. Revisit if the two-pass
  pattern is ever applied to something other than specs (PR reviews, concerns); then the generic
  challenger can move out.

- **D2. The red-team rules become a skill, with the same name.** `commands/redteam.md` moves to
  `skills/redteam/SKILL.md` with its content unchanged apart from frontmatter and argument
  wording. `/spec-workflow:redteam` keeps working in Claude Code (skills are invocable by name),
  and Codex (`$spec-workflow:redteam`) and agy can now load it. Plain `redteam` stays the quick,
  single-pass review.

- **D3. A new `redteam-challenge` skill holds the checker brief.** It is not a second red team.
  Inputs: the spec, the findings file, the code ref to read, and the facts the red team lacked
  (owner decisions not to reopen, parallel work in flight). For each finding it returns:
  1. a verdict (CONFIRMED / PARTLY / REJECTED / SPEC-ONLY) with `path:line` evidence at that ref;
  2. a severity after challenge (Blocker / Risk / Minor / None), with a reason if it changed;
  3. a class:
     - MECHANICAL: file, verbatim unique old text, new text;
     - DECISION: question, what, why, 2–4 options with how / gains / losses / wrong call when, a
       recommendation only if the evidence supports one, the other specs it touches, and any
       option that would contradict another decision;
     - OUT-OF-SCOPE: the follow-up it belongs to.

  It may add at most 3 new findings (`NNN-C1…`), and only real in-scope defects. The report opens
  with a one-line tally.

- **D4. A new `redteam-verified` skill orchestrates the flow.** It is the entry point,
  `/spec-workflow:redteam-verified <NNN…>`:
  1. Resolve the specs, their worktree/branch and the code ref.
  2. Run one red team per spec, in parallel, each writing `redteam-NNN.md`.
  3. As each finishes, run one challenger, passing **only files and facts, never the
     orchestrator's opinion of the findings**. It writes `challenge-NNN.md`.
  4. Apply every MECHANICAL edit.
  5. Gather all DECISIONs from all specs into one `/rich-html:decide` page that marks mutually
     contradictory choices.
  6. List the OUT-OF-SCOPE items.
  7. Report the tallies.

  The orchestrator stays on the main thread because steps 4–7 edit files, call another skill and
  may need the owner.

- **D5. Two thin Claude agent files pin what drifted.** `agents/spec-redteamer.md` and
  `agents/spec-challenger.md` each preload their skill (`skills:`), set `model: fable`, and limit
  `tools`:
  - The redteamer gets Read/Grep/Glob/Write and no Bash, so it can't run git or read code by
    accident.
  - The challenger gets Read/Grep/Glob/Write plus Bash, for read-only `git show` and `git grep`.

  The bodies hold only what is specific to running as an agent: the input contract, the output
  path and the return format. The rules live in the skills.

- **D6. Each harness keeps the two passes isolated in its own way.**
  - **Claude Code:** the orchestrator spawns `spec-workflow:spec-redteamer` /
    `spec-workflow:spec-challenger`.
  - **agy:** `agy plugin install` converts the agent files into subagents. The converter drops
    `model`, so agy's model is set as D6a says.
  - **Codex:** no agent files. `redteam-verified` tells the user to run each pass as a separate
    session (or pane) on the named files.

  The skill text says this, so no harness silently runs both passes in one context.

- **D6a. Each harness has its own pinned model for both passes.** Fable exists only in Claude
  Code, so `redteam-verified` carries one table and applies it the way each harness allows:

  | Harness | Model (both passes) | How it is applied | Enforced? |
  |---|---|---|---|
  | Claude Code | `fable` | `model:` in the two agent files (D5) | yes |
  | agy | `gemini-4-neon-xhigh` | When agy's swarm spawns the passes: `model: "gemini-4-neon-xhigh"` on each worker. In a manual pane: `agy --model gemini-4-neon-xhigh`. | swarm: yes; pane: by command |
  | Codex | `gpt-6.3-astra`, reasoning effort `high` | A shipped profile, `spec-redteam.config.toml` (`model = "gpt-6.3-astra"`, `model_reasoning_effort = "high"`), copied to `$CODEX_HOME/` once. Each pass runs as `codex -p spec-redteam "…"`. | by command |

  The skill prints the exact per-pass command for agy panes and for Codex. This is the only
  place model ids appear outside the agent files, so changing one means editing one row. If the
  pinned model is unavailable (`agy models` / Codex rejects the id), the skill says so and uses
  the session model; it never silently substitutes another pinned id.

- **D7. `rich-html` stays optional.** The plugin.json `dependencies` are left alone. If
  `/rich-html:decide` isn't available, `redteam-verified` writes the decisions as one markdown
  file in the decide fields from D3 and says so.

- **D8. Release.** `spec-workflow` goes 0.2.2 → 0.3.0 (new skills and agents; `redteam` moves
  from a command to a skill). README and the marketplace description are updated, including a
  Codex/agy note for the three skills.

## Implementation

Files (all under `plugins/spec-workflow/`):

| Path | Change |
|---|---|
| `commands/redteam.md` | removed (moved) |
| `skills/redteam/SKILL.md` | new: frontmatter `name: redteam` + the current command body. `${CLAUDE_PLUGIN_ROOT}/skills/spec-conventions/SKILL.md` becomes a relative reference (`../spec-conventions/SKILL.md`) so other harnesses resolve it; "Usage" names the skill instead of `$ARGUMENTS` |
| `skills/redteam-challenge/SKILL.md` | new: D3 |
| `skills/redteam-verified/SKILL.md` | new: D4, D6, D6a (the model table), D7 |
| `skills/redteam-verified/references/spec-redteam.config.toml` | new: the Codex profile from D6a; the skill tells the user to copy it to `$CODEX_HOME/` |
| `agents/spec-redteamer.md` | new: D5 |
| `agents/spec-challenger.md` | new: D5 |
| `.claude-plugin/plugin.json` | version 0.3.0, description |
| `/README.md`, `/.claude-plugin/marketplace.json` | entries; "Install in Codex" / agy notes |
| `/specs/CATALOG.md` | row 005 |

**Agent frontmatter:**

```yaml
# agents/spec-redteamer.md
name: spec-redteamer
description: >-
  Context-less red team of one spec (or a named set): judges the documents only, never the code.
  Writes its findings to the file the caller names and returns the same report. First pass of
  /spec-workflow:redteam-verified. Report-only.
tools: Read, Grep, Glob, Write
model: fable
skills:
  - spec-workflow:spec-conventions
  - spec-workflow:redteam

# agents/spec-challenger.md
name: spec-challenger
description: >-
  Second pass of a verified red team: tests each finding of a document-only red team against the
  code and docs at a named ref, re-rates severity, and classes each as MECHANICAL / DECISION /
  OUT-OF-SCOPE. Read-only; not a second red team.
tools: Read, Grep, Glob, Bash, Write
model: fable
skills:
  - spec-workflow:spec-conventions
  - spec-workflow:redteam-challenge
```

**Hand-off files:** the orchestrator picks one per-run directory (the session scratchpad, or
`mktemp -d` elsewhere). Inside it, `redteam-NNN.md` and `challenge-NNN.md` use stable ids
`NNN-R1…` and `NNN-C1…`, so findings, checks and decide cards line up across specs. In a
multi-spec run, the decide page's card ids carry the spec number.

**Spawn prompts stay short and factual:**
- Redteamer: the spec path(s), the other documents it may read (cited specs, assets, concern,
  mock), and the output path.
- Challenger: the spec path, the findings path, the output path, the code ref, and the facts list.

**Harness rule from past runs:** send each `Agent` launch in a message of its own when auto mode
may review it. A batched launch was once rejected because "another call in this response was
changed after auto mode reviewed it".

**Verification:**
1. `claude plugin validate plugins/spec-workflow` is clean.
2. Codex: `codex plugin marketplace add "$PWD"` + `codex plugin add spec-workflow@moacyr-skills`
   lists `redteam`, `redteam-challenge`, `redteam-verified`.
3. agy: `agy plugin install ./plugins/spec-workflow` converts it with 3+ skills and 2 agents, and
   the converted copy validates. This installs into the owner's agy config, so it's a manual
   acceptance step. Also manual: one pass run with `--model gemini-4-neon-xhigh` reports that
   model.
3a. Codex: with the profile copied, `codex -p spec-redteam` starts on `gpt-6.3-astra` at high
   effort (shown in the status line).
4. Dogfood: run `/spec-workflow:redteam-verified 005` on this spec and keep its tallies in
   `specs/005-assets/`. Expect both subagents to report `claude-fable-5-2` in their transcripts.

## Known Gaps

- **autopilot is not migrated.** It preloads six `spec-workflow` commands through `skills:`, and
  `ship` launches it through Claude's `Workflow`/`agentType`. Moving it to skills is a later
  spec; this one sets the pattern it should follow (portable skill core + thin agent file).
- **Only `redteam` moves.** `plan`, `build`, `eval`, `new`, `finish`, `start`, `ship`, `audit`,
  `setup` and `test-live` stay commands for now.
- **Nothing triggers it automatically.** `new` and `ship` don't yet suggest `redteam-verified`
  for a `todo` spec that hasn't been through it.
- **Cross-plugin skill references are unverified in Codex/agy.** That covers
  `spec-workflow:spec-conventions` from the agent files, and `rich-html:decide` from the skill.
  D7's markdown fallback covers the decide page.
- **Codex's own multi-agent feature (`multi_agent_v2`) is untested.** If it can spawn isolated
  passes, D6's "separate sessions" for Codex could later become automatic.
- **The pin is enforced only in Claude Code and in agy's swarm.** In agy panes and in Codex the
  skill hands over the right command but can't stop a pass from running on another model. The
  agy and Codex picks (D6a) are the owner's choice as of 2026-12-29, not a measured comparison
  with Fable.
