# CLI flags: what the script runs, and the evidence

Verified against Claude Code 2.1.331, Codex CLI 0.156.1 and Antigravity CLI 1.5.25.
Re-verify with each CLI's `--help` after upgrades. These flags change between releases.

All three run with full permissions; there are no tool allowlists or sandboxes.

## Claude Code

- argv: `claude -p "Follow the task brief supplied on stdin." --output-format stream-json --verbose --dangerously-skip-permissions` (+ `--model`, `--effort`, `--resume <session_id>`), prompt on stdin.
- Verified live: fixed a bug, added a test, ran it, and wrote a file outside its worktree.
- Final envelope: the last `{"type":"result"}` event has `result` (prose), `session_id`,
  `total_cost_usd` (list-price equivalent, not a bill on subscription auth), `num_turns`,
  `usage`, `modelUsage` (actual model), `permission_denials`.
- Runs as root are refused under `--dangerously-skip-permissions` unless `IS_SANDBOX=1`;
  the script sets that when it runs as root.
- `--bare` skips hooks and the user's `CLAUDE.md`, but also skips OAuth and keychain auth.
  Not used, so subscription logins keep working.
- Harness overhead measured at about 38K input tokens per run with plugins enabled.
- An `ANTHROPIC_API_KEY` in the environment overrides a subscription login. The script
  strips it unless `--allow-metered`.

## Codex CLI

- argv: `codex exec - --dangerously-bypass-approvals-and-sandbox -C <dir> --skip-git-repo-check --json -o <run>/result.md` (+ `-m`, `-c model_reasoning_effort=...`).
- resume: `codex exec resume <thread_id> - --dangerously-bypass-approvals-and-sandbox --skip-git-repo-check --json -o ...`. Recalled a word from the first turn.
- Verified live: same task as Claude, including the outside-the-worktree write.
- Events (`--json`): `thread.started` (thread_id), `item.started/completed`
  (`command_execution`, `agent_message`), `turn.completed` (usage), `turn.failed`, `error`.
- `codex exec review --base <ref>` is Codex's own reviewer, but it refuses a custom
  prompt together with `--base`. The script uses `exec` with the run header so all three
  agents get the same brief.
- `codex login status` prints `Logged in using ChatGPT` for subscription auth. API-key
  login bills per token; refused unless `--allow-metered`.
- Tool commands run in their own session. Killing the process group alone left a
  `sleep` orphan after a timeout, so the script also kills every descendant pid.

## Antigravity CLI (agy)

- argv: `agy -p "<prompt>" --output-format stream-json --print-timeout <N>s --dangerously-skip-permissions` (+ `--model`, `--effort`, `--conversation <id>`). The prompt goes on argv; the script refuses prompts over 100 KB.
- Events: `init` (conversation_id), `step_update`, and one terminal `result` with `status`
  (`SUCCESS`, `ERROR`, `CANCELED`, `INTERRUPTED`, `WAITING`...), `response`, `error`, `usage`.
- An unknown `--model` fails loudly rather than falling back.
- There is no auth-status command. `agy usage` needs a valid sign-in, so `doctor` uses
  it. But a suspended account still passes `agy usage` and `agy models` and only fails
  on a real prompt (`403 PERMISSION_DENIED ... violation of Terms of Service`). That is
  why `doctor --probe` exists, and why a ban is remembered in the ledger.
- Not live-verified: a successful agy run, because the test account was suspended when this
  was written. The argv follows Google's headless documentation and `agy --help`; the event
  parsing was exercised against the documented shapes and the real ban error.
