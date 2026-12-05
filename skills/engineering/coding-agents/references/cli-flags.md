# CLI flags: what the script runs, and the evidence

Verified against Claude Code 2.1.331, Codex CLI 0.156.1 and Antigravity CLI 1.5.25.
Re-verify with each CLI's `--help` after upgrades. These flags change between releases.

## Claude Code

| Mode | argv (prompt on stdin) | Verified behavior |
| --- | --- | --- |
| review | `claude -p "Follow the task brief supplied on stdin." --output-format stream-json --verbose --permission-mode dontAsk --allowedTools Read Grep Glob LS "Bash(git log *)" "Bash(git diff *)" "Bash(git show *)" "Bash(git status *)" "Bash(git blame *)" "Bash(git ls-files *)"` | A `Write` attempt and `touch` through Bash were both denied and reported in `permission_denials`; the git reads ran. |
| task | `... --permission-mode dontAsk --allowedTools Read Grep Glob LS Edit MultiEdit Write Bash --settings '{"sandbox":{"enabled":true,"autoAllowBashIfSandboxed":true,"allowUnsandboxedCommands":false}}'` | Writing inside the worktree succeeded. Writing to the parent directory failed with `operation not permitted`. |
| resume | add `--resume <session_id>` | The follow-up kept the earlier context and edited the same worktree. |

- `--permission-mode plan` is not used: it writes a plan file under `~/.claude/plans/`
  even in a review.
- Final envelope: the last `{"type":"result"}` event has `result` (prose), `session_id`,
  `total_cost_usd` (list-price equivalent, not a bill on subscription auth),
  `num_turns`, `usage`, `modelUsage` (actual model), `permission_denials`.
- `--bare` skips hooks and the user's `CLAUDE.md`, but it also skips OAuth and keychain
  auth. Not used, so subscription logins keep working.
- An `ANTHROPIC_API_KEY` in the environment overrides a subscription login. The script
  strips it unless `--allow-metered`.

## Codex CLI

| Mode | argv (prompt on stdin via `-`) | Verified behavior |
| --- | --- | --- |
| review | `codex exec - --sandbox read-only -C <dir> --skip-git-repo-check --json -o <run>/result.md` | Found the planted bug. |
| task | `... --sandbox workspace-write` | Fixed the bug in the worktree. A write outside it failed with `operation not permitted`. |
| resume | `codex exec resume <thread_id> - -c 'sandbox_mode="..."' --skip-git-repo-check --json -o ...` | Recalled a word from the first turn. `exec resume` has no `--sandbox`/`-C` flags, so sandbox goes through `-c`. |

- Events (`--json`): `thread.started` (thread_id), `item.started/completed`
  (`command_execution`, `agent_message`), `turn.completed` (usage), `turn.failed`, `error`.
- `codex exec review --base <ref>` is Codex's own reviewer, but it refuses a custom
  prompt together with `--base`. The script uses `exec` with the lane header so all three
  agents get the same brief.
- `codex login status` prints `Logged in using ChatGPT` for subscription auth. API-key
  login bills per token; refused unless `--allow-metered`.
- Tool commands run in their own session. Killing the process group alone left a
  `sleep` orphan after a timeout, so the script also kills every descendant pid.
- Custom-provider routing (`-c model_provider=...`) works, but a ChatGPT-account
  upstream only serves the models in that account's Codex catalog.

## Antigravity CLI (agy)

| Mode | argv (prompt on argv) |
| --- | --- |
| review | `agy -p "<prompt>" --output-format stream-json --print-timeout <N>s --sandbox --mode plan` |
| task | `... --sandbox --mode auto` |
| resume | add `--conversation <conversation_id>` |

- Events: `init` (conversation_id, tools, permission_mode), `step_update`, and one
  terminal `result` with `status` (`SUCCESS`, `ERROR`, `CANCELED`, `INTERRUPTED`,
  `WAITING`...), `response`, `error`, `usage`.
- Headless runs never prompt. An action needing approval is soft-denied, the run still
  exits 0, and the notice goes to stderr. Check the report and stderr together.
- An unknown `--model` fails loudly rather than falling back.
- There is no auth-status command. `agy usage` needs a valid sign-in, so `doctor` uses
  it. But a suspended account still passes `agy usage` and `agy models` and only fails
  on a real prompt (`403 PERMISSION_DENIED ... violation of Terms of Service`). That is
  why `doctor --probe` exists, and why a ban is remembered in the ledger.
- Not live-verified: the review/task permission behavior, because the test account was
  suspended when this was written. The argv follows Google's headless documentation,
  and the event parsing was exercised against the documented shapes.
