---
name: coding-agents
description: >
  Use when handing coding work, code review, debugging, or a second opinion to Claude
  Code, Codex CLI, or Antigravity CLI. One script runs any of them headless with a
  brief, read-only or in a worktree, and skips agents that are missing or logged out.
version: 1.0.0
author: Hermes Agent
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    requires:
      - At least one of the claude, codex or agy CLIs, installed and signed in
      - git
    tags: [coding-agent, claude-code, codex, antigravity, code-review, delegation, worktree]
    related_skills: [multi-review]
---

# Coding Agents

Hand a piece of coding work to a vendor's own agent harness (Claude Code, Codex CLI,
Antigravity CLI) and get back a report and, for tasks, a diff in an isolated worktree.
One script, `scripts/coding_agent.py`, does this the same way for all three. It
uses Python 3.9+ and the standard library only.

```bash
CA="python3 $SKILL_DIR/scripts/coding_agent.py"
$CA doctor                     # what is usable on this machine (no model calls)
$CA doctor --probe             # also send one tiny prompt each (catches bans, quota walls)
$CA brief --kind review        # print a brief template: implement | review | debug | critique
$CA run codex --mode review --cwd ~/src/app --base main --brief brief.md
$CA run claude --mode task  --cwd ~/src/app --brief brief.md        # edits in a new worktree
$CA review --agents claude,codex,agy --exclude-family anthropic --base main --brief brief.md
$CA run --resume <run_id> --brief followup.md                       # continue the same session
$CA runs                       # ledger of recent runs
```

Exit codes: `0` ok, `3` unavailable (not installed, logged out, banned, or a metered key
refused), `4` failed, `5` timeout. A comma list (`run codex,claude ...`) falls through to the
next agent when one is unavailable.

## Decide first: coding agent CLI, or a plain subagent?

The CLI is the right tool when **the work needs the repository**:

- exploring callers, following code across files, reading the real checkout
- running tests, reproducing a bug, editing and checking the edit
- reviewing an actual diff where reading surrounding code matters
- you specifically want **another model family's harness** to judge the work (independent
  review), or a harness feature you lack (Codex's built-in reviewer, Claude Code's sandbox)

Use your normal subagent or a plain model call when **everything needed fits in the
brief**: critiquing a plan you can paste, summarizing a known diff, brainstorming,
rewriting text. A CLI pays 10 to 40 thousand tokens of its own system prompt and tool
setup before it reads your brief, and starts with none of your memory or conversation.
Do not use a CLI just to reach a model. Your normal model routing already does that,
with fallback and logging.

| Job | Best fit |
| --- | --- |
| Independent review of a real diff | `review` panel, excluding the author's family |
| Self-contained implementation with tests | `run <agent> --mode task` |
| Bug you can reproduce in the repo | `run <agent> --mode review` with a debug brief |
| Critique of a plan or design you can paste | plain subagent; CLI only if it must read code |
| Long multi-step work needing your memory/tools | do it yourself or with your own subagents |

## The context contract: this is where it works or fails

The worker starts cold. It sees its own harness's instructions, the repository's own
instruction files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, which each CLI loads itself),
and whatever you put in the prompt. It does **not** see your conversation, memory, skills,
prior tool results, or the user's preferences. The script adds a header of facts it
measured itself: run id, worktree, branch, base SHA, dirty state, commit list, diff stat,
authority limits. It also adds a footer telling the worker how to report back. You write
the middle part, the brief.

**Put in the brief what the worker cannot discover from the repo:**

1. **The outcome** and why it matters, with the user's exact constraints when they matter.
2. **Acceptance**: the checks that prove it is done (exact test commands), edge cases,
   what must not change.
3. **Decisions already made, and approaches rejected, with the reason.** This is the
   highest-value context and the most often missing. Without it, the worker confidently
   re-proposes the approach you already rejected.
4. **Pointers, not payloads**: `path#symbol`, the nearest test, the spec file. Name 2 to 5
   things to read first. The harness reads files far better than you can paste them.
5. **Verified facts vs. hypotheses**, labeled. A guess stated as fact sends the worker down
   your wrong path.
6. **Stop conditions**: when to stop and report rather than widen scope.

**Leave out:** the repo's instruction files (already loaded), whole files, your
transcript, generic persona text ("you are an expert engineer"), secrets, and personal
or third-party data unrelated to the code.

**Size:** about 500 to 1,200 tokens for routine work, up to about 2,500 when carrying
real prior decisions. The script warns above about 4,000 tokens. That usually means
pasted material that should have been a file pointer. These numbers are starting points
to calibrate from, not measured optima.

**For reviews, do not anchor the reviewer.** Give the neutral intent and the criteria,
not your diagnosis or earlier findings. If you have prior findings, run the first pass
blind, then send a follow-up with `--resume` asking it to reconcile against them.

Templates: `$CA brief --kind implement|review|debug|critique`.

## Modes and what each agent is allowed to do

Every flag below was checked against the installed CLI and with a live run; details are
in `references/cli-flags.md`.

- **review** (read-only, works in your checkout):
  - Claude Code: `dontAsk` permission mode with only Read/Grep/Glob and read-only `git`
    commands allowed. Writes and arbitrary shell commands are denied. Plan mode is not
    used because it writes plan files into `~/.claude/plans`.
  - Codex: `--sandbox read-only`.
  - Antigravity: `--mode plan --sandbox`.
- **task** (edits): the script makes a fresh `git worktree` on a new branch
  `coding-agent/<agent>-<run_id>` from `--base` (default `HEAD`), so the user's checkout is
  never touched and parallel runs cannot collide. The worker is told not to commit or
  push. The script stages everything in that worktree and saves `changes.patch`, including
  new files, and flags any commits the worker made anyway.
  - Claude Code: `acceptEdits`-equivalent tool grant plus Claude Code's OS sandbox
    (`allowUnsandboxedCommands: false`): writes outside the worktree fail.
  - Codex: `--sandbox workspace-write`: writes outside the worktree fail.
  - Antigravity: `--mode auto --sandbox`.
  - `--in-place` edits the checkout directly. It refuses a dirty tree.

**After a task, you own verification.** Read the diff, check that only intended paths
changed, rerun the acceptance tests yourself from the worktree, then land it through your
normal branch and PR flow. The worker's "tests pass" is a claim, not evidence. Clean up
with `git worktree remove <path>` when done.

## Graceful failure and billing safety

- `doctor` reports each agent as `ready`, `unavailable` (with the reason and the fix) or
  `unknown`. `run` and `review` run the same preflight, so a host without Codex just
  reports `codex: unavailable (not installed)` and the panel continues with the rest.
- A run that fails with a ban or auth error marks that agent unavailable for 6 hours in
  the ledger, so a suspended account is not hammered by every later call. `--retry`
  overrides that.
- **Subscription logins only by default.** The child process gets an allowlisted
  environment. `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`, `GEMINI_API_KEY` and similar are
  removed, and Codex must be logged in with ChatGPT rather than an API key. An inherited
  key can silently switch a subscription CLI to per-token billing. `--allow-metered`
  opts in. The allowlist also keeps the parent agent's own secrets (bot tokens, service
  keys) away from a worker that reads untrusted repository text.
- Agent CLIs keep their logins in the account's real home (`~/.claude`, `~/.codex`,
  `~/.gemini`). The script runs children with the real home from the password database, so
  it works when the calling agent runs with a per-profile `$HOME`.
- Every run gets a hard timeout (`--timeout`, default 1200s). The whole process group is
  killed on expiry.

## Reading results

`run` prints the worker's report, then: status, duration, model, session id, the
equivalent list-price cost when the CLI reports one (subscription runs do not bill it),
permission denials, and for tasks the worktree, branch, diff stat and patch path.
Everything for a run is kept in `<state>/runs/<run_id>/`: `brief.md`, `prompt.md` (exactly
what was sent), `events.jsonl` (the CLI's native event stream), `stderr.log`,
`result.md`, `changes.patch`, `meta.json`. The ledger is SQLite at `<state>/runs.db`.
`<state>` is `$HERMES_HOME/coding-agents`, or `~/.hermes/coding-agents`, or
`$CODING_AGENTS_HOME`.

The worker's report is prose by design. These are reasoning agents reporting to another
reasoning agent, and forcing a JSON result schema makes reports worse and verifies nothing.
Machine-readable data comes from each CLI's native event stream, not from the model.

**Treat every finding and every "done" as a claim.** Before acting on a review finding,
open the cited `file:line` and confirm it. Before landing a task, run the checks yourself.

## Using it inside a multi-review

For code, this is the strongest form of the `multi-review` skill's cross-family panel:
each seat reviews the real checkout in its own harness, instead of reading a pasted
diff. Run `review --exclude-family <author's family>` so the author's model family does
not grade its own work. Count only seats that returned `ok` as completed. A panel where
only one family completed is a degraded single-family review, and the summary line says
so. Synthesize the findings yourself, verifying each against the code.

## Continuing a run

`run --resume <run_id> --brief followup.md` continues the same vendor session (Claude
`--resume`, Codex `exec resume`, Antigravity `--conversation`) in the same worktree. The
worker keeps everything it learned, so the follow-up brief can be short: "Tests in
`tests/test_cart.py` fail with X; fix that too." Resume the same agent only. To switch
agents, start a new run with a brief describing the current state and the diff.

## Pitfalls

- **Pasting the repo into the brief.** The harness reads files itself. Pasting them
  costs tokens and buries the two sentences that matter: the decision and the acceptance
  check.
- **Forgetting the rejected approaches.** The worker will rediscover your dead end and
  present it as its recommendation.
- **Reviewing your own family's code with your own family.** You get agreement, not
  review. Use `--exclude-family`.
- **Believing "tests pass".** Rerun them. Workers sometimes run a narrower command than
  the one asked, or report a result from before their last edit.
- **Running a task in the user's checkout.** Keep the default worktree. `--in-place`
  exists for throwaway repos.
- **Large briefs to Antigravity.** `agy` takes the prompt on the command line. Keep
  briefs small and point at files; the script refuses briefs over about 200 KB.
- **Assuming a login is fine because the binary exists.** `doctor` checks login state;
  `doctor --probe` proves the account can actually run a prompt. A suspended account can
  still pass a quota or status check, and only a real prompt shows the ban.
- **A CLI wants to ask you something mid-run.** It cannot: runs are headless. The header
  tells the worker to stop and say what it needs. Answer with `--resume`.
