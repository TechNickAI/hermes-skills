---
name: coding-agents
description: >
  Use when handing coding work, code review, debugging, or a second opinion to Claude
  Code, Codex CLI, or Antigravity CLI. One script runs any of them headless with a
  brief, in your checkout or a fresh worktree, and skips agents that are missing or logged out.
version: 1.1.0
author: Hermes Agent
license: MIT
platforms: [macos, linux]
metadata:
  hermes:
    requires:
      - At least one of the claude, codex or agy CLIs, installed and signed in
      - git
    tags:
      [
        coding-agent,
        claude-code,
        codex,
        antigravity,
        code-review,
        delegation,
        worktree,
      ]
    related_skills: [multi-review]
---

# Coding Agents

Hand a piece of coding work to a vendor's own agent harness (Claude Code, Codex CLI,
Antigravity CLI) and get back a report and, for tasks, a diff in an isolated worktree.
One script, `scripts/coding_agent.py`, does this the same way for all three. It
uses Python 3.9+ and the standard library only.

## Start here: what works on this machine

The skill is installed everywhere, but whether it can run depends on which CLIs this host
has and whether they are logged in. Check first; it costs no model calls:

```bash
CA="python3 $SKILL_DIR/scripts/coding_agent.py"
$CA doctor
# claude  ready        2.1.331 (Claude Code)  auth: ...
# codex   unavailable  not installed
# agy     unavailable  not signed in (run `agy` once to sign in)
# usable: claude  (model families: anthropic)
```

Then pick the path by the `usable:` line:

- **Two or more families usable:** use the CLIs as described below, including
  cross-family review panels.
- **One usable:** use it for repository work. For a review, pair its seat with your own
  subagent on a different model family so the review is not single-family.
- **None usable:** do the work with your own subagent or model. The brief you would have
  written (see the context contract below) works unchanged as a delegation goal. Do not
  try to install or log in to CLIs yourself unless the user asked for that: logins are
  the owner's accounts.

You can skip the check. `run auto` tries codex, then claude, then agy, uses the first
usable one, and when none is usable it exits `3` and prints the instruction to fall back
to your own subagent. `review` drops unusable seats and says so in its summary line.

```bash
$CA run --mode task --cwd ~/src/app --brief brief.md          # auto: first usable agent
$CA run codex --mode review --cwd ~/src/app --base main --brief brief.md
$CA run claude --mode task  --cwd ~/src/app --brief brief.md  # edits in a new worktree
$CA review --agents claude,codex,agy --exclude-family anthropic --base main --brief brief.md
$CA run --resume <run_id> --brief followup.md                 # continue the same session
$CA brief --kind review       # brief template: implement | review | debug | critique
$CA doctor --probe            # also send one tiny prompt each (catches bans, quota walls)
$CA runs                      # ledger of recent runs
```

Exit codes: `0` ok, `2` usage error (bad path or flag), `3` unavailable (not installed,
logged out, banned, a metered key refused, or no git for task mode), `4` failed, `5`
timeout. Only `0` means the worker finished. On `3`, fall back. On `4` or `5`, read the
detail. A quota wall (`failure_class: quota`) is the common one, and `auto` or a comma
list already moved on to the next agent before reporting it.

For machine-readable output add `--json`. `run` prints one result object (with a
`fallback` field when nothing was usable). `review` prints `{"seats": [...]}`, one result
per seat, plus `fallback` when every seat was unavailable.

## Decide first: coding agent CLI, or a plain subagent?

The CLI is the right tool when **the work needs the repository**:

- exploring callers, following code across files, reading the real checkout
- running tests, reproducing a bug, editing and checking the edit
- reviewing an actual diff where reading surrounding code matters
- you specifically want **another model family's harness** to judge the work (independent
  review), or a harness feature you lack (Codex's built-in reviewer, Claude Code's subagents)

Use your normal subagent or a plain model call when **everything needed fits in the
brief**: critiquing a plan you can paste, summarizing a known diff, brainstorming,
rewriting text. A CLI pays 10 to 40 thousand tokens of its own system prompt and tool
setup before it reads your brief, and starts with none of your memory or conversation.
Do not use a CLI just to reach a model. Your normal model routing already does that,
with fallback and logging.

| Job                                            | Best fit                                       |
| ---------------------------------------------- | ---------------------------------------------- |
| Independent review of a real diff              | `review` panel, excluding the author's family  |
| Self-contained implementation with tests       | `run <agent> --mode task`                      |
| Bug you can reproduce in the repo              | `run <agent> --mode review` with a debug brief |
| Critique of a plan or design you can paste     | plain subagent; CLI only if it must read code  |
| Long multi-step work needing your memory/tools | do it yourself or with your own subagents      |

## The context contract: this is where it works or fails

The worker starts cold. It sees its own harness's instructions, the repository's own
instruction files (`AGENTS.md`, `CLAUDE.md`, `GEMINI.md`, which each CLI loads itself),
and whatever you put in the prompt. It does **not** see your conversation, memory, skills,
prior tool results, or the user's preferences. The script adds a header of facts it
measured itself: run id, worktree, branch, base SHA, dirty state, commit list, diff stat,
what the job is. It also adds a footer telling the worker how to report back. You write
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

## Modes

Every CLI runs with full permissions: `claude --dangerously-skip-permissions`,
`codex exec --dangerously-bypass-approvals-and-sandbox`, `agy --dangerously-skip-permissions`.
There are no tool allowlists or sandboxes. The exact argv, event formats and evidence for
each CLI are in `references/cli-flags.md`. These are trusted workers on your own machine, and
restrictions mostly made them fail at legitimate work (running tests, installing a
dependency, writing a scratch file). The worker gets your full environment, except per-token
API keys (see billing below).

- **review**: the deliverable is a report. The worker works in your checkout and may run
  code and tests to back up its findings.
- **task**: the script creates a fresh `git worktree` on a new branch
  `coding-agent/<agent>-<run_id>` from `--base` (default `HEAD`). It is not there for
  security. It keeps parallel workers from colliding and keeps your checkout clean, so the
  diff is exactly what the worker did. The script stages everything and saves
  `changes.patch`, including new files, and flags any commits the worker made.
  `--in-place` edits the checkout directly instead.

**After a task, you own verification.** Read the diff, check that only intended paths
changed, rerun the acceptance tests yourself from the worktree, then land it through your
normal branch and PR flow. The worker's "tests pass" is a claim, not evidence. Clean up
with `git worktree remove <path>` when done.

## Graceful failure and billing

- `doctor` reports each agent as `ready`, `unavailable` (with the reason and the fix) or
  `unknown`. `run` and `review` run the same preflight, so a host without Codex just
  reports `codex: unavailable (not installed)` and the panel continues with the rest.
- A run that fails with a ban or auth error marks that agent unavailable for 6 hours in
  the ledger, so a suspended account is not hammered by every later call. `--retry`
  overrides that.
- **Subscription logins only by default.** `ANTHROPIC_API_KEY`, `OPENAI_API_KEY`,
  `GEMINI_API_KEY` and similar are removed from that agent's environment, and Codex must be
  logged in with ChatGPT rather than an API key. An inherited key silently switches a
  subscription CLI to per-token billing. `--allow-metered` opts in. This is a billing
  guard, not a permission rule.
- Agent CLIs keep their logins in the account's real home (`~/.claude`, `~/.codex`,
  `~/.gemini`). The script runs children with the real home from the password database, so
  it works when the calling agent runs with a per-profile `$HOME`.
- Every run gets a hard timeout (`--timeout`, default 1200s). The whole process group is
  killed on expiry.

## Reading results

`run` prints the worker's report, then: status, duration, model, session id, the
equivalent list-price cost when the CLI reports one (subscription runs do not bill it),
and for tasks the worktree, branch, diff stat and patch path.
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
- **Running two tasks in one checkout.** Keep the default worktree for parallel work;
  `--in-place` is for a single worker.
- **Large briefs to Antigravity.** `agy` takes the prompt on the command line. Keep
  briefs small and point at files; the script refuses prompts over 100 KB.
- **Assuming a login is fine because the binary exists.** `doctor` checks login state;
  `doctor --probe` proves the account can actually run a prompt. A suspended account can
  still pass a quota or status check, and only a real prompt shows the ban.
- **A CLI wants to ask you something mid-run.** It cannot: runs are headless. The header
  tells the worker to stop and say what it needs. Answer with `--resume`.
- **Long runs and your own tool timeout.** Reviews and tasks take minutes. Run the script
  in the background (or give your shell tool a long timeout) and read the result when it
  finishes. If the script is killed, it kills the worker too and records the run as
  `interrupted`.
