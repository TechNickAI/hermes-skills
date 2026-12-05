#!/usr/bin/env python3
"""coding_agent.py: one interface for handing work to vendor coding-agent CLIs.

Runs Claude Code (`claude`), OpenAI Codex CLI (`codex`) and Google Antigravity CLI
(`agy`) as supervised headless subprocesses with the same contract:

    doctor   which agents are installed, logged in, and usable here
    run      one agent, one brief, review (a report) or task (edits in a worktree)
    review   a review panel across several agents in parallel
    brief    print a brief template (implement | review | debug | critique)
    runs     recent runs from the ledger
    show     one run's result and metadata

Design rules (see the skill's SKILL.md for the why):
  * Each CLI's own harness does the work. This script builds the argv, the
    environment and the context header, supervises the process, and reads the
    vendor's native event stream. It never parses a model-authored JSON contract.
  * Missing, logged-out, metered or banned agents are reported as `unavailable`
    (exit 3), never as a crash, so callers can fall through to the next agent.
  * Task mode edits a fresh git worktree on its own branch. Nothing is committed,
    pushed or merged; the caller reviews the diff and lands it.
  * Vendor API keys are stripped from the child environment unless
    --allow-metered, so a subscription login can never silently become per-token
    billing, and the parent's secrets never reach a prompt-injectable child.

Stdlib only. Python 3.9+.
"""

from __future__ import annotations

import argparse
import datetime as _dt
import json
import os
import pwd
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VERSION = "1.1.0"

AGENTS = ("claude", "codex", "agy")
FAMILY = {"claude": "anthropic", "codex": "openai", "agy": "google"}
LABEL = {"claude": "Claude Code", "codex": "Codex CLI", "agy": "Antigravity CLI"}

EXIT_OK, EXIT_USAGE, EXIT_UNAVAILABLE, EXIT_FAILED, EXIT_TIMEOUT = 0, 2, 3, 4, 5

# How long a hard "this account cannot run" verdict (banned / logged out) is trusted
# before the next run tries again. Prevents hammering a suspended account.
UNAVAILABLE_TTL_S = 6 * 3600

BRIEF_WARN_TOKENS = 4000
ARGV_PROMPT_LIMIT_BYTES = 100_000  # agy takes the prompt on argv; Linux caps one arg at 128 KiB

# The child gets the caller's full environment, except API keys that would silently switch
# a subscription CLI to per-token billing. Those pass only with --allow-metered.
ENV_METERED = {
    "claude": ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN"),
    "codex": ("OPENAI_API_KEY", "CODEX_API_KEY"),
    "agy": ("GEMINI_API_KEY", "GOOGLE_API_KEY", "GOOGLE_APPLICATION_CREDENTIALS"),
}

EXTRA_BIN_DIRS = (
    "~/.local/bin", "~/.npm-global/bin", "~/.bun/bin", "~/.volta/bin",
    "/opt/homebrew/bin", "/usr/local/bin", "/usr/bin", "/bin",
)

FAILURE_PATTERNS: List[Tuple[str, re.Pattern]] = [
    ("banned", re.compile(r"violation of Terms of Service|disabled in this account|"
                          r"account (has been )?(suspended|disabled)", re.I)),
    ("auth", re.compile(r"not logged in|authentication required|please run /login|"
                        r"invalid api key|oauth token (has )?expired|unauthorized|"
                        r"\b401\b|login required|credentials? (not found|missing)", re.I)),
    ("quota", re.compile(r"usage limit|rate.?limit|quota|\b429\b|weekly limit|"
                         r"hit your (usage )?limit|resource.?exhausted|credit balance", re.I)),
    ("model", re.compile(r"model_not_found|not recognized as a known model|"
                         r"model .{0,40}not (supported|available)|unknown model", re.I)),
]
# How long each hard failure keeps an agent marked unavailable.
FAILURE_TTL_S = {"banned": UNAVAILABLE_TTL_S, "auth": 3600, "spawn_failed": 3600}


class UsageError(Exception):
    """Bad input from the caller (missing file, unknown agent, bad --cwd). Exit 2."""


class Interrupted(Exception):
    """SIGTERM/SIGHUP from whoever runs this script (an agent's tool timeout, usually)."""


# >0 while the main thread is between Popen and _register. A signal there must not raise,
# or the just-spawned child escapes _LIVE; _register sees _STOP and kills it instead.
_SPAWNING = [0]


class _spawning:
    def __enter__(self):
        if threading.current_thread() is threading.main_thread():
            _SPAWNING[0] += 1

    def __exit__(self, *exc):
        if threading.current_thread() is threading.main_thread():
            _SPAWNING[0] -= 1
        return False


def _on_signal(signum, _frame):
    # Runs in the main thread. Mark the stop, kill every live worker (panel seats run in
    # other threads and cannot receive this exception), then unwind the main thread.
    if _STOP.is_set():
        return  # already stopping: a second signal must not abort the teardown in progress
    _STOP.set()
    _kill_all_live()
    if _SPAWNING[0]:
        return  # _register raises Interrupted right after it has the child in hand
    raise Interrupted(signal.Signals(signum).name)


# --------------------------------------------------------------------------- paths


def real_home() -> Path:
    """The account's real home. Agent CLIs keep their logins there (~/.claude,
    ~/.codex, ~/.gemini), even when the calling process runs with a shimmed $HOME."""
    override = os.environ.get("CODING_AGENTS_USER_HOME")
    if override:
        return Path(override)
    try:
        return Path(pwd.getpwuid(os.getuid()).pw_dir)
    except KeyError:
        return Path.home()


def state_root() -> Path:
    override = os.environ.get("CODING_AGENTS_HOME")
    if override:
        root = Path(override)
    elif os.environ.get("HERMES_HOME"):
        root = Path(os.environ["HERMES_HOME"]) / "coding-agents"
    else:
        root = real_home() / ".hermes" / "coding-agents"
    root = root.expanduser().resolve()  # children run in other cwds; relative paths would split
    root.mkdir(parents=True, exist_ok=True)
    return root


def now_iso() -> str:
    return _dt.datetime.now(_dt.timezone.utc).replace(microsecond=0).isoformat()


# --------------------------------------------------------------------------- ledger

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, started_at TEXT, ended_at TEXT, agent TEXT, mode TEXT,
  status TEXT, failure_class TEXT, exit_code INTEGER, duration_s REAL,
  cwd TEXT, base_sha TEXT, worktree TEXT, branch TEXT, model TEXT, effort TEXT,
  session_id TEXT, resumed_from TEXT, cost_usd REAL, input_tokens INTEGER,
  output_tokens INTEGER, cached_tokens INTEGER, brief_tokens INTEGER,
  files_changed INTEGER, run_dir TEXT, summary TEXT
);
CREATE TABLE IF NOT EXISTS agent_state (
  agent TEXT PRIMARY KEY, status TEXT, detail TEXT, updated_at TEXT, until_epoch REAL
);
"""


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(str(state_root() / "runs.db"), timeout=30)
    conn.row_factory = sqlite3.Row
    conn.executescript(SCHEMA)
    return conn


def _upsert(conn: sqlite3.Connection, table: str, key: str, row: Dict[str, Any]) -> None:
    """Insert-or-update without ON CONFLICT ... DO UPDATE, which needs SQLite 3.24+."""
    cols = [k for k in row if k != key]
    cur = conn.execute(f"UPDATE {table} SET {','.join(c + '=?' for c in cols)} WHERE {key}=?",
                       [row[c] for c in cols] + [row[key]])
    if cur.rowcount == 0:
        conn.execute(f"INSERT INTO {table} ({','.join(row)}) VALUES ({','.join('?' for _ in row)})",
                     list(row.values()))


def ledger_write(row: Dict[str, Any]) -> None:
    with db() as conn:
        _upsert(conn, "runs", "id", row)


def set_agent_state(agent: str, status: str, detail: str, ttl: float = 0) -> None:
    with db() as conn:
        _upsert(conn, "agent_state", "agent", {
            "agent": agent, "status": status, "detail": detail[:500], "updated_at": now_iso(),
            "until_epoch": time.time() + ttl if ttl else 0})


def get_agent_state(agent: str) -> Optional[sqlite3.Row]:
    with db() as conn:
        return conn.execute("SELECT * FROM agent_state WHERE agent=?", (agent,)).fetchone()


# --------------------------------------------------------------------------- env


def search_path() -> str:
    parts = [p for p in os.environ.get("PATH", "").split(os.pathsep) if p]
    home = str(real_home())
    for extra in EXTRA_BIN_DIRS:
        d = extra.replace("~", home, 1)
        if d not in parts:
            parts.append(d)
    return os.pathsep.join(parts)


def find_binary(agent: str) -> Optional[str]:
    override = os.environ.get(f"CODING_AGENTS_{agent.upper()}_BIN")
    if override:
        return override if os.access(override, os.X_OK) else None
    return shutil.which(agent, path=search_path())


def child_env(agent: str, allow_metered: bool, passthrough: List[str]) -> Dict[str, str]:
    env: Dict[str, str] = dict(os.environ)
    if not allow_metered:
        for k in ENV_METERED[agent]:
            env.pop(k, None)
    # Explicit --pass-env wins over the metered strip: naming a variable is a deliberate
    # choice (for example a router token in ANTHROPIC_AUTH_TOKEN).
    for k in passthrough:
        if k in os.environ:
            env[k] = os.environ[k]
    env["HOME"] = str(real_home())
    env["PATH"] = search_path()
    env.setdefault("LANG", "en_US.UTF-8")
    env["NO_COLOR"] = "1"
    return env


def quick(cmd: List[str], env: Dict[str, str], timeout: float = 30,
          cwd: Optional[str] = None) -> Tuple[int, str, str]:
    if _STOP.is_set():
        raise Interrupted("stopped")
    try:
        with _spawning():
            p = subprocess.Popen(cmd, env=env, cwd=cwd, stdin=subprocess.DEVNULL,
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                 encoding="utf-8", errors="replace", start_new_session=True)
            _register(p)
    except OSError as exc:
        return 127, "", str(exc)
    try:
        out, err = p.communicate(timeout=timeout)
        return p.returncode, out, err
    except (KeyboardInterrupt, Interrupted):
        _kill_tree(p)
        raise
    except subprocess.TimeoutExpired:
        _kill_tree(p)
        try:
            p.communicate(timeout=5)
        except (subprocess.TimeoutExpired, ValueError):
            pass
        return 124, "", f"timed out after {timeout}s"
    finally:
        _unregister(p)


# --------------------------------------------------------------------------- doctor


def inspect_agent(agent: str, allow_metered: bool = False,
                  passthrough: Optional[List[str]] = None) -> Dict[str, Any]:
    """Cheap, no-model-call readiness check. status: ready | unavailable | unknown."""
    info: Dict[str, Any] = {"agent": agent, "label": LABEL[agent], "family": FAMILY[agent]}
    binary = find_binary(agent)
    if not binary:
        info.update(status="unavailable", reason="not installed")
        return info
    env = child_env(agent, allow_metered, passthrough or [])
    info["binary"] = binary
    rc, out, err = quick([binary, "--version"], env, timeout=20)
    info["version"] = (out or err).strip().splitlines()[0] if (out or err).strip() else "?"

    if agent == "claude":
        rc, out, err = quick([binary, "auth", "status"], env, timeout=30)
        try:
            st = json.loads(out)
        except ValueError:
            st = {}
        if not st:
            info.update(status="unknown", reason=f"auth status unreadable: {(err or out)[:160]}")
        elif not st.get("loggedIn"):
            info.update(status="unavailable", reason="not logged in (run `claude` once and /login)")
        else:
            method = st.get("authMethod") or "?"
            source = st.get("apiKeySource") or ""
            info["auth"] = f"{method}{' via ' + source if source else ''}"
            metered = source in ENV_METERED["claude"] or method in ("api_key",)
            if metered and not allow_metered:
                info.update(status="unavailable",
                            reason=f"auth is a per-token API key ({info['auth']}); pass --allow-metered to use it")
            else:
                info["status"] = "ready"
    elif agent == "codex":
        rc, out, err = quick([binary, "login", "status"], env, timeout=30)
        text = (out + err).strip()
        info["auth"] = text.splitlines()[0] if text else "?"
        if "chatgpt" in text.lower():
            info["status"] = "ready"
        elif "api key" in text.lower():
            info.update(status="ready" if allow_metered else "unavailable",
                        reason=None if allow_metered else
                        "logged in with an API key (per-token billing); `codex login` with ChatGPT, or pass --allow-metered")
        else:
            info.update(status="unavailable", reason="not logged in (run `codex login`)")
    else:  # agy has no auth-status command; `usage` needs a valid login
        rc, out, err = quick([binary, "usage"], env, timeout=45)
        text = (out + err).strip()
        if rc == 0 and "Limit Remaining" in text:
            info["auth"] = "signed in (quota readable)"
            info["status"] = "ready"
            info["quota"] = " | ".join(
                " ".join(line.split("\t")[:3]) for line in text.splitlines() if "Remaining" in line)
        elif re.search(r"auth|login|sign.?in", text, re.I):
            info.update(status="unavailable", reason="not signed in (run `agy` once to sign in)")
        else:
            info.update(status="unknown", reason=f"`agy usage` said: {text[:160]}")

    # A recent hard failure (ban, revoked login) overrides "looks ready".
    st = get_agent_state(agent)
    if st and st["until_epoch"] and st["until_epoch"] > time.time() and info.get("status") == "ready":
        info.update(status="unavailable", cached_failure=True,
                    reason=f"last run {st['updated_at']} failed: {st['status']}: {' '.join(st['detail'].split())[:200]} "
                           f"(rechecked automatically when that expires, or pass --retry)")
    return info


def cmd_doctor(args: argparse.Namespace) -> int:
    agents = parse_agents(args.agents) if args.agents else list(AGENTS)
    rows = [inspect_agent(a, args.allow_metered) for a in agents]
    if args.probe:
        for row in rows:
            if row.get("status") in ("ready", "unknown") or (args.retry and row.get("cached_failure")):
                row["probe"] = probe(row["agent"], args.allow_metered)
                if row["probe"]["status"] != "ok":
                    row["status"] = "unavailable"
                    row["reason"] = f"probe {row['probe']['failure_class']}: {row['probe']['detail'][:200]}"
                else:
                    row["status"] = "ready"
    if args.json:
        print(json.dumps(rows, indent=2))
    else:
        for r in rows:
            line = f"{r['agent']:7} {r.get('status', '?'):12} {r.get('version', '')}"
            if r.get("auth"):
                line += f"  auth: {r['auth']}"
            print(line)
            if r.get("reason"):
                print(f"        {r['reason']}")
            if r.get("quota"):
                print(f"        quota: {r['quota']}")
            if r.get("probe"):
                p = r["probe"]
                print(f"        probe: {p['status']} in {p['duration_s']}s"
                      + (f" ({p['failure_class']})" if p['status'] != 'ok' else ""))
        ready = [r["agent"] for r in rows if r.get("status") == "ready"]
        maybe = [r["agent"] for r in rows if r.get("status") == "unknown"]
        if not shutil.which("git"):
            print("WARNING: git is not on PATH; task mode needs it (review mode works without).")
        if ready:
            fams = sorted({FAMILY[a] for a in ready})
            print(f"usable: {', '.join(ready)}  (model families: {', '.join(fams)})")
        elif maybe:
            print(f"usable: maybe {', '.join(maybe)} (status could not be read; `doctor --probe` settles it)")
        else:
            print(f"usable: none. {NO_AGENT_HINT}")
        print(f"state: {state_root()}")
    return EXIT_OK if any(r.get("status") in ("ready", "unknown") for r in rows) else EXIT_UNAVAILABLE


def probe(agent: str, allow_metered: bool) -> Dict[str, Any]:
    """One tiny real prompt. Catches bans, expired logins and quota walls that a
    status command cannot see."""
    tmp = Path(tempfile.mkdtemp(prefix="coding-agent-probe-", dir=str(state_root())))
    try:
        quick(["git", "init", "-q"], child_env(agent, False, []), cwd=str(tmp))
        res = execute(agent=agent, mode="review", cwd=tmp, prompt="Reply with exactly: PONG",
                      model=None, effort=None, timeout=180, allow_metered=allow_metered,
                      passthrough=[], run_dir=tmp / ".run", resume_session=None)
        ok = res["status"] == "ok" and "PONG" in (res.get("result") or "").upper()
        if res.get("failure_class") in FAILURE_TTL_S:
            set_agent_state(agent, res["failure_class"], res.get("detail") or "",
                            FAILURE_TTL_S[res["failure_class"]])
        elif ok:
            set_agent_state(agent, "ok", "", 0)
        return {"status": "ok" if ok else "failed",
                "failure_class": res.get("failure_class") or ("unexpected_reply" if not ok else ""),
                "detail": res.get("detail") or (res.get("result") or "")[:200],
                "duration_s": res.get("duration_s")}
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- git


def git(args: List[str], cwd: Path, check: bool = True) -> str:
    try:
        p = subprocess.run(["git", *args], cwd=str(cwd), capture_output=True, text=True,
                           encoding="utf-8", errors="replace", timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        # git missing, cwd gone, or a hung hook: treat like any other git failure.
        if check:
            raise RuntimeError(f"git {' '.join(args)} could not run: {exc}") from exc
        return ""
    if check and p.returncode != 0:
        raise RuntimeError(f"git {' '.join(args)} failed: {p.stderr.strip()[:300]}")
    return p.stdout


def repo_facts(cwd: Path, base: Optional[str]) -> Dict[str, Any]:
    facts: Dict[str, Any] = {"cwd": str(cwd), "is_git": False}
    try:
        top = git(["rev-parse", "--show-toplevel"], cwd).strip()
    except RuntimeError:
        return facts
    facts.update(is_git=True, toplevel=top)
    facts["head"] = git(["rev-parse", "--short", "HEAD"], cwd, check=False).strip() or "(no commits)"
    facts["branch"] = git(["rev-parse", "--abbrev-ref", "HEAD"], cwd, check=False).strip()
    porcelain = git(["status", "--porcelain"], cwd, check=False)
    facts["dirty_count"] = len([l for l in porcelain.splitlines() if l.strip()])
    if base:
        mb = git(["merge-base", base, "HEAD"], cwd, check=False).strip()
        facts["base"] = base
        facts["base_sha"] = mb[:12] if mb else None
        if mb:
            facts["diff_stat"] = git(["diff", "--stat", "--stat-width=100", mb, "HEAD"], cwd,
                                     check=False).strip()
            facts["commits"] = git(["log", "--oneline", "--no-decorate", f"{mb}..HEAD"], cwd,
                                   check=False).strip()
    if facts["dirty_count"]:
        facts["dirty_stat"] = git(["diff", "--stat", "--stat-width=100", "HEAD"], cwd,
                                  check=False).strip()
    return facts


def make_worktree(cwd: Path, base: Optional[str], run_id: str, agent: str) -> Tuple[Path, str, str]:
    top = Path(git(["rev-parse", "--show-toplevel"], cwd).strip())
    base_ref = base or "HEAD"
    base_sha = git(["rev-parse", base_ref], top).strip()
    branch = f"coding-agent/{agent}-{run_id}"
    wt = state_root() / "worktrees" / run_id
    wt.parent.mkdir(parents=True, exist_ok=True)
    git(["worktree", "add", "-q", "-b", branch, str(wt), base_sha], top)
    return wt, branch, base_sha


CAPTURE_EXCLUDES = (
    ":(exclude,glob)**/__pycache__/**", ":(exclude,glob)**/*.pyc", ":(exclude,glob)**/.pytest_cache/**",
    ":(exclude,glob)**/node_modules/**", ":(exclude,glob)**/.DS_Store", ":(exclude,glob)**/.mypy_cache/**",
    ":(exclude,glob)**/.ruff_cache/**",
)


def capture_changes(wt: Path, base_sha: str, run_dir: Path) -> Dict[str, Any]:
    """Stage the disposable worktree so new files are included, then diff against the
    base. Build/test byproducts are left out even when the repo has no .gitignore for
    them. Also counts commits the agent made despite instructions."""
    try:
        git(["add", "-A", "--", ".", *CAPTURE_EXCLUDES], wt)
        capture_error = None
    except RuntimeError as exc:
        capture_error = str(exc)
    spec = ["--", ".", *CAPTURE_EXCLUDES]
    patch = git(["diff", "--cached", "--binary", base_sha, *spec], wt, check=False)
    (run_dir / "changes.patch").write_text(patch, encoding="utf-8")
    stat = git(["diff", "--cached", "--stat", "--stat-width=100", base_sha, *spec], wt, check=False).strip()
    names = [n for n in git(["diff", "--cached", "--name-only", base_sha, *spec], wt, check=False).splitlines() if n]
    commits = git(["rev-list", "--count", f"{base_sha}..HEAD"], wt, check=False).strip() or "0"
    return {"diff_stat": stat if not capture_error else f"(capture failed: {capture_error})",
            "files": names, "agent_commits": int(commits) if commits.isdigit() else 0,
            "patch": str(run_dir / "changes.patch"), "capture_error": capture_error}


# --------------------------------------------------------------------------- context


def estimate_tokens(text: str) -> int:
    return max(1, len(text) // 4)


def lane_header(run_id: str, agent: str, mode: str, facts: Dict[str, Any],
                worktree: Optional[Path], branch: Optional[str], base_sha: Optional[str]) -> str:
    """Facts the script measured itself. The worker should not have to rediscover
    them, and the parent should not have to restate them in prose."""
    lines = [f"# Coding-agent run {run_id} ({LABEL[agent]}, {mode} mode)", ""]
    lines.append("You were started by another agent (the orchestrator), not by a human at a "
                 "terminal. Nobody can answer questions mid-run: if you are blocked, stop and "
                 "say exactly what is missing.")
    lines.append("")
    lines.append("## Workspace (measured, not assumed)")
    if worktree:
        lines.append(f"- You are in a fresh git worktree: `{worktree}`")
        lines.append(f"- Branch `{branch}` created from base `{(base_sha or '')[:12]}`. "
                     "The user's own checkout is untouched.")
        if facts.get("origin_dirty"):
            lines.append(f"- The orchestrator's checkout has {facts['origin_dirty']} uncommitted paths that "
                         "are NOT in this worktree. If the brief refers to code you cannot find, say so.")
    elif facts.get("is_git"):
        lines.append(f"- Repository: `{facts.get('toplevel')}` on `{facts.get('branch')}` @ `{facts.get('head')}`")
        lines.append(f"- Uncommitted changes in the working tree: {facts.get('dirty_count', 0)} paths")
    else:
        lines.append(f"- Directory: `{facts.get('cwd')}` (not a git repository)")
    if facts.get("base_sha"):
        lines.append(f"- Change under review: `{facts['base_sha']}..HEAD` (merge-base with `{facts['base']}`)")
        if facts.get("commits"):
            lines.append("- Commits:\n```\n" + "\n".join(facts["commits"].splitlines()[:30]) + "\n```")
        if facts.get("diff_stat"):
            lines.append("- Diff stat:\n```\n" + "\n".join(facts["diff_stat"].splitlines()[-40:]) + "\n```")
        lines.append(f"- Read the actual diff yourself: `git diff {facts['base_sha']}..HEAD`")
    if facts.get("dirty_stat") and mode == "review":
        lines.append("- Uncommitted diff stat:\n```\n" + "\n".join(facts["dirty_stat"].splitlines()[-20:]) + "\n```")
    lines.append("")
    lines.append("## The job")
    if mode == "review":
        lines.append("- This is a review: the deliverable is your report, not code changes. You have "
                     "full tool access, so run the code and tests if that makes the review better.")
    else:
        lines.append("- Make the change in this worktree and leave it uncommitted: the orchestrator "
                     "reads your diff and lands it. You have full tool access.")
    lines.append("")
    return "\n".join(lines)


RETURN_FOOTER = {
    "review": """## How to report back
Answer in plain prose or markdown, findings first, most severe first. For each finding:
severity (critical/high/medium/low), `file:line`, the concrete triggering case, the impact,
and the evidence you checked. Separate confirmed findings from suspicions. If you found
nothing that matters, say so plainly; do not invent nits to fill space. End with what you did
NOT check.
""",
    "task": """## How to report back
1. Outcome in one or two sentences: done, partly done, or blocked.
2. Files changed and why (one line each).
3. Checks you ran: exact command and result. If you could not run a check, say so.
4. Anything you were unsure about, decisions you made, and anything you left undone.
Leave the changes uncommitted in the worktree.
""",
}


def build_prompt(header: str, brief: str, mode: str) -> str:
    return f"{header}\n## Task brief from the orchestrator\n\n{brief.strip()}\n\n{RETURN_FOOTER[mode]}"


# --------------------------------------------------------------------------- argv


def build_argv(agent: str, binary: str, mode: str, cwd: Path, prompt_file: Path, prompt: str,
               run_dir: Path, model: Optional[str], effort: Optional[str], timeout: int,
               resume_session: Optional[str]) -> Tuple[List[str], Optional[Path]]:
    """Return (argv, stdin_file). Every flag here was verified against the installed
    CLI's --help and a live run; see references/cli-flags.md for the evidence."""
    if agent == "claude":
        argv = [binary, "-p", "Follow the task brief supplied on stdin.",
                "--output-format", "stream-json", "--verbose",
                "--dangerously-skip-permissions"]
        if model:
            argv += ["--model", model]
        if effort:
            argv += ["--effort", effort]
        if resume_session:
            argv += ["--resume", resume_session]
        return argv, prompt_file

    if agent == "codex":
        full = "--dangerously-bypass-approvals-and-sandbox"
        if resume_session:
            argv = [binary, "exec", "resume", resume_session, "-", full, "--skip-git-repo-check",
                    "--json", "-o", str(run_dir / "result.md")]
        else:
            argv = [binary, "exec", "-", full, "-C", str(cwd),
                    "--skip-git-repo-check", "--json", "-o", str(run_dir / "result.md")]
        if model:
            argv += ["-m", model]
        if effort:
            argv += ["-c", f'model_reasoning_effort="{effort}"']
        return argv, prompt_file

    # agy: prompt goes on argv (-p takes it as a value).
    size = len(prompt.encode("utf-8"))
    if size > ARGV_PROMPT_LIMIT_BYTES:
        raise ValueError(f"brief too large for agy argv ({size} bytes > {ARGV_PROMPT_LIMIT_BYTES}); "
                         "move material into files and point at them")
    argv = [binary, "-p", prompt, "--output-format", "stream-json",
            "--print-timeout", f"{timeout}s", "--dangerously-skip-permissions"]
    if model:
        argv += ["--model", model]
    if effort:
        argv += ["--effort", effort]
    if resume_session:
        argv += ["--conversation", resume_session]
    return argv, None


# --------------------------------------------------------------------------- execute


def _pump(stream, path: Path) -> None:
    with open(path, "w", encoding="utf-8", errors="replace") as fh:
        for line in iter(stream.readline, ""):
            fh.write(line)
            fh.flush()
    stream.close()


def _descendants(root: int) -> List[int]:
    """All descendant pids of root. Agent CLIs run tool commands in their own
    sessions (Codex's sandbox does), so killing the process group alone leaves
    orphans: a timed-out run left a `sleep 60` behind until this was added."""
    try:
        out = subprocess.run(["ps", "-A", "-o", "pid=,ppid="], capture_output=True, text=True,
                             timeout=10).stdout
    except (OSError, subprocess.TimeoutExpired):
        return []
    children: Dict[int, List[int]] = {}
    for line in out.splitlines():
        parts = line.split()
        if len(parts) == 2 and parts[0].isdigit() and parts[1].isdigit():
            children.setdefault(int(parts[1]), []).append(int(parts[0]))
    found, stack = [], [root]
    while stack:
        for c in children.get(stack.pop(), []):
            if c not in found:
                found.append(c)
                stack.append(c)
    return found


def _kill_tree(proc: subprocess.Popen) -> None:
    victims = _descendants(proc.pid)
    try:
        pgid = os.getpgid(proc.pid)
    except ProcessLookupError:
        pgid = None
    for sig, wait in ((signal.SIGTERM, 10), (signal.SIGKILL, 5)):
        if pgid is not None:
            try:
                os.killpg(pgid, sig)
            except ProcessLookupError:
                pass
        for pid in victims:
            try:
                os.kill(pid, sig)
            except ProcessLookupError:
                pass
        try:
            proc.wait(timeout=wait)
        except subprocess.TimeoutExpired:
            continue
        alive = []
        for pid in victims:
            try:
                os.kill(pid, 0)
                alive.append(pid)
            except ProcessLookupError:
                pass
        if not alive:
            return
        victims = alive
        time.sleep(1)


def read_events(path: Path) -> List[Dict[str, Any]]:
    events = []
    if not path.exists():
        return events
    for line in path.read_text(encoding="utf-8", errors="replace").splitlines():
        line = line.strip()
        if not line.startswith("{"):
            continue
        try:
            events.append(json.loads(line))
        except ValueError:
            continue
    return events


def parse_claude(events: List[Dict[str, Any]], run_dir: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for e in events:
        if e.get("type") == "system" and e.get("subtype") == "init":
            out["model"] = e.get("model")
            out["session_id"] = e.get("session_id")
    results = [e for e in events if e.get("type") == "result"]
    if not results:
        return out
    r = results[-1]
    usage = r.get("usage") or {}
    out.update(
        terminal=True, result=r.get("result") or "", session_id=r.get("session_id") or out.get("session_id"),
        is_error=bool(r.get("is_error")) or r.get("subtype") not in (None, "success"),
        cost_usd=r.get("total_cost_usd"), turns=r.get("num_turns"),
        input_tokens=(usage.get("input_tokens") or 0) + (usage.get("cache_creation_input_tokens") or 0),
        cached_tokens=usage.get("cache_read_input_tokens"), output_tokens=usage.get("output_tokens"),
        denials=[d.get("tool_name") for d in (r.get("permission_denials") or [])],
        error_detail=r.get("result") if r.get("is_error") else None,
    )
    models = list((r.get("modelUsage") or {}).keys())
    if models:
        out["model"] = ",".join(models)
    return out


def parse_codex(events: List[Dict[str, Any]], run_dir: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    errors = []
    for e in events:
        t = e.get("type")
        if t == "thread.started":
            out["session_id"] = e.get("thread_id")
        elif t == "turn.completed":
            u = e.get("usage") or {}
            out.update(terminal=True, input_tokens=u.get("input_tokens"),
                       cached_tokens=u.get("cached_input_tokens"), output_tokens=u.get("output_tokens"))
        elif t == "turn.failed":
            out["terminal"] = True
            out["is_error"] = True
            errors.append(str((e.get("error") or {}).get("message", "")))
        elif t == "error":
            errors.append(str(e.get("message", "")))
    result_file = run_dir / "result.md"
    if result_file.exists():
        out["result"] = result_file.read_text(encoding="utf-8", errors="replace")
    else:
        msgs = [((e.get("item") or {}).get("text") or "") for e in events
                if e.get("type") == "item.completed" and (e.get("item") or {}).get("type") == "agent_message"]
        out["result"] = msgs[-1] if msgs else ""
    if errors:
        out["error_detail"] = " | ".join(errors)[-1500:]
    return out


def parse_agy(events: List[Dict[str, Any]], run_dir: Path) -> Dict[str, Any]:
    out: Dict[str, Any] = {}
    for e in events:
        if e.get("event") == "init":
            out["session_id"] = e.get("conversation_id")
            out["model"] = (e.get("init") or {}).get("model")
    results = [e for e in events if e.get("event") == "result"]
    if not results:
        return out
    r = results[-1].get("result") or {}
    u = r.get("usage") or {}
    status = r.get("status")
    out.update(terminal=True, result=r.get("response") or "",
               session_id=r.get("conversation_id") or out.get("session_id"),
               is_error=status != "SUCCESS", agy_status=status, error_detail=r.get("error"),
               turns=r.get("num_turns"), input_tokens=u.get("input_tokens"),
               cached_tokens=u.get("cache_read_tokens"), output_tokens=u.get("output_tokens"))
    return out


PARSERS = {"claude": parse_claude, "codex": parse_codex, "agy": parse_agy}


def classify(text: str) -> str:
    for name, pattern in FAILURE_PATTERNS:
        if pattern.search(text or ""):
            return name
    return "error"


# Set by the signal handler; every launch point checks it so nothing starts after a stop.
_STOP = threading.Event()
# Live child processes (workers and preflight probes), so a signal can stop all of them.
_LIVE: Dict[int, subprocess.Popen] = {}
_LIVE_LOCK = threading.RLock()


# run_id -> finish() for runs whose ledger row is still "running".
_OPEN_RUNS: Dict[str, Any] = {}
# Held for a whole finish(): the interrupt backstop waits for a seat that is mid-write
# instead of exiting under it and leaving the row "running".
_FINISH_LOCK = threading.RLock()


def _finalize_open(reason: str) -> None:
    with _FINISH_LOCK:
        pending = list(_OPEN_RUNS.items())
    for run_id, fin in pending:
        try:
            fin({"status": "failed", "failure_class": "interrupted",
                 "detail": f"orchestrator got {reason}; worker process tree killed", "duration_s": None})
        except Exception:
            pass


def _kill_all_live() -> None:
    procs = list(_LIVE.values())  # dict copy is atomic under the GIL; no lock in a signal path
    killers = [threading.Thread(target=_kill_tree, args=(p,), daemon=True) for p in procs]
    for t in killers:
        t.start()
    for t in killers:
        t.join(timeout=20)


def _register(proc: subprocess.Popen) -> None:
    """Track a child so an interrupt can kill it; kill it at once if a stop already landed."""
    with _LIVE_LOCK:
        _LIVE[proc.pid] = proc
    if _STOP.is_set():
        _kill_tree(proc)
        with _LIVE_LOCK:
            _LIVE.pop(proc.pid, None)
        raise Interrupted("stopped before start")


def _unregister(proc: subprocess.Popen) -> None:
    with _LIVE_LOCK:
        _LIVE.pop(proc.pid, None)


def execute(*, agent: str, mode: str, cwd: Path, prompt: str, model: Optional[str],
            effort: Optional[str], timeout: int, allow_metered: bool, passthrough: List[str],
            run_dir: Path, resume_session: Optional[str]) -> Dict[str, Any]:
    """Run one CLI to completion. Never raises for CLI-side failures."""
    run_dir.mkdir(parents=True, exist_ok=True)
    binary = find_binary(agent)
    if not binary:
        return {"status": "unavailable", "failure_class": "not_installed",
                "detail": f"`{agent}` not found on PATH", "duration_s": 0}
    prompt_file = run_dir / "prompt.md"
    prompt_file.write_text(prompt, encoding="utf-8")
    try:
        argv, stdin_file = build_argv(agent, binary, mode, cwd, prompt_file, prompt, run_dir,
                                      model, effort, timeout, resume_session)
    except ValueError as exc:
        return {"status": "failed", "failure_class": "brief_too_large", "detail": str(exc), "duration_s": 0}
    shown = [a if len(a) < 300 else a[:120] + f"...<{len(a)} chars>" for a in argv]
    (run_dir / "argv.json").write_text(json.dumps(shown, indent=1), encoding="utf-8")

    env = child_env(agent, allow_metered, passthrough)
    if agent == "claude" and hasattr(os, "geteuid") and os.geteuid() == 0:
        env.setdefault("IS_SANDBOX", "1")
    events_path, stderr_path = run_dir / "events.jsonl", run_dir / "stderr.log"
    if _STOP.is_set():
        raise Interrupted("stopped before start")
    started = time.time()
    stdin_fh = open(stdin_file, "r", encoding="utf-8") if stdin_file else subprocess.DEVNULL
    try:
        with _spawning():
            proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=stdin_fh,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                    encoding="utf-8", errors="replace", start_new_session=True)
            _register(proc)
    except Interrupted:
        if stdin_file:
            stdin_fh.close()
        raise
    except OSError as exc:
        if stdin_file:
            stdin_fh.close()
        if isinstance(exc, (FileNotFoundError, PermissionError)) and not Path(argv[0]).exists():
            return {"status": "unavailable", "failure_class": "not_installed", "detail": str(exc), "duration_s": 0}
        return {"status": "failed", "failure_class": "spawn_error", "detail": str(exc), "duration_s": 0}
    pumps = [threading.Thread(target=_pump, args=(proc.stdout, events_path), daemon=True),
             threading.Thread(target=_pump, args=(proc.stderr, stderr_path), daemon=True)]
    for t in pumps:
        t.start()
    timed_out = False
    # agy enforces --print-timeout itself and reports CANCELED; give it a short grace
    # period to write its result event. The others are killed at the deadline.
    deadline = time.time() + timeout + (20 if agent == "agy" else 0)
    try:
        while proc.poll() is None:
            if _STOP.is_set():
                raise Interrupted("stopped")
            if time.time() >= deadline:
                timed_out = True
                _kill_tree(proc)
                break
            time.sleep(0.2)
    except (KeyboardInterrupt, Interrupted):
        _kill_tree(proc)
        raise
    finally:
        if stdin_file:
            stdin_fh.close()
    _unregister(proc)
    for t in pumps:
        t.join(timeout=10)
    duration = round(time.time() - started, 1)
    if _STOP.is_set():
        raise Interrupted("SIGTERM")

    parsed = PARSERS[agent](read_events(events_path), run_dir)
    stderr_text = stderr_path.read_text(encoding="utf-8", errors="replace") if stderr_path.exists() else ""
    res: Dict[str, Any] = {"duration_s": duration, "returncode": proc.returncode, **parsed}
    # Classify from the CLI's structured error when there is one. Stderr is consulted only
    # when the run produced no terminal event, so unrelated noise (an MCP server's "401")
    # cannot mark a healthy account unavailable for hours.
    if parsed.get("error_detail"):
        blob = str(parsed["error_detail"])
    elif not parsed.get("terminal"):
        blob = stderr_text[-4000:]
    else:
        blob = parsed.get("result") or ""
    if timed_out or parsed.get("agy_status") in ("CANCELED", "INTERRUPTED"):
        res.update(status="timeout", failure_class="timeout",
                   detail=f"no terminal result after {timeout}s; process tree killed")
    elif parsed.get("terminal") and not parsed.get("is_error") and proc.returncode == 0:
        res["status"] = "ok"
    else:
        fc = classify(blob)
        if proc.returncode in (126, 127) and not parsed.get("terminal"):
            fc = "spawn_failed"  # broken shim or missing interpreter
        elif not parsed.get("terminal") and fc == "error":
            fc = "no_terminal_event"
        res.update(status="unavailable" if fc in ("banned", "auth", "spawn_failed") else "failed",
                   failure_class=fc,
                   detail=(parsed.get("error_detail") or stderr_text.strip()[-600:]
                           or f"exit {proc.returncode} without a terminal event"))
    # Codex writes result.md itself via -o; for the others, persist the final text.
    if agent != "codex" or not (run_dir / "result.md").exists():
        (run_dir / "result.md").write_text(res.get("result") or "", encoding="utf-8")
    return res


# --------------------------------------------------------------------------- run


# Order tried by `auto`: the default first choice for coding work, then the others.
AUTO_ORDER = ("codex", "claude", "agy")

NO_AGENT_HINT = ("No coding-agent CLI is usable on this machine. Do the work with your own "
                 "subagent or model instead: the brief you wrote works unchanged as a "
                 "delegation goal. Run `doctor` to see what each CLI needs.")


def parse_agents(value: str) -> List[str]:
    if value.strip() == "auto":
        return list(AUTO_ORDER)
    agents = [a.strip() for a in value.split(",") if a.strip()]
    bad = [a for a in agents if a not in AGENTS]
    if bad:
        raise UsageError(f"unknown agent(s): {', '.join(bad)} (choose from {', '.join(AGENTS)})")
    return agents


def read_brief(args: argparse.Namespace) -> str:
    if getattr(args, "brief", None):
        if args.brief == "-":
            return sys.stdin.read()
        try:
            return Path(args.brief).expanduser().read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise UsageError(f"cannot read brief {args.brief}: {exc}") from exc
    if getattr(args, "prompt", None):
        return args.prompt
    raise UsageError("give the task with --brief FILE (or - for stdin) or --prompt TEXT")


def preflight(agent: str, args: argparse.Namespace) -> Optional[Dict[str, Any]]:
    info = inspect_agent(agent, args.allow_metered, getattr(args, "pass_env", None) or [])
    if info.get("status") == "unavailable":
        if getattr(args, "retry", False) and info.get("cached_failure"):
            return None  # --retry bypasses only a remembered failure, never a billing check
        return {"status": "unavailable", "failure_class": "preflight",
                "detail": info.get("reason", "unavailable"), "duration_s": 0}
    return None


def run_one(agent: str, mode: str, args: argparse.Namespace, brief: str,
            resume: Optional[sqlite3.Row] = None) -> Dict[str, Any]:
    run_id = _dt.datetime.now().strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:6]
    run_dir = state_root() / "runs" / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "brief.md").write_text(brief, encoding="utf-8")
    cwd = Path(args.cwd).expanduser().resolve()
    row: Dict[str, Any] = {"id": run_id, "started_at": now_iso(), "agent": agent, "mode": mode,
                           "cwd": str(cwd), "model": args.model, "effort": args.effort,
                           "brief_tokens": estimate_tokens(brief), "run_dir": str(run_dir),
                           "status": "running"}

    def finish(res: Dict[str, Any]) -> Dict[str, Any]:
        with _FINISH_LOCK:
            if run_id not in _OPEN_RUNS:
                return res  # already finalized (by the interrupt backstop)
            out = _finish(res)
            _OPEN_RUNS.pop(run_id, None)
            return out

    def _finish(res: Dict[str, Any]) -> Dict[str, Any]:
        res.setdefault("run_id", run_id)
        res.setdefault("agent", agent)
        res.setdefault("mode", mode)
        res["run_dir"] = str(run_dir)
        code = {"ok": EXIT_OK, "unavailable": EXIT_UNAVAILABLE, "timeout": EXIT_TIMEOUT}.get(
            res["status"], EXIT_FAILED)
        res["exit_code"] = code
        row.update(ended_at=now_iso(), status=res["status"], failure_class=res.get("failure_class"),
                   exit_code=code, duration_s=res.get("duration_s"), session_id=res.get("session_id"),
                   model=res.get("model") or args.model, cost_usd=res.get("cost_usd"),
                   input_tokens=res.get("input_tokens"), output_tokens=res.get("output_tokens"),
                   cached_tokens=res.get("cached_tokens"),
                   files_changed=len((res.get("changes") or {}).get("files") or []) if res.get("changes") else None,
                   summary=(res.get("result") or res.get("detail") or "")[:300])
        ledger_write(row)
        if res.get("failure_class") in FAILURE_TTL_S:
            set_agent_state(agent, res["failure_class"], res.get("detail") or "",
                            FAILURE_TTL_S[res["failure_class"]])
        elif res["status"] == "ok":
            set_agent_state(agent, "ok", "", 0)
        (run_dir / "meta.json").write_text(json.dumps({k: v for k, v in res.items() if k != "result"},
                                                      indent=2, default=str), encoding="utf-8")
        return res

    with _FINISH_LOCK:  # the row exists only while someone is bound to finalize it
        ledger_write(row)
        _OPEN_RUNS[run_id] = finish
    try:
        blocked = preflight(agent, args)  # also on resume: billing must be re-checked each run
        if blocked:
            return finish(blocked)
        return _run_body(agent, mode, args, brief, resume, run_id, cwd, row, finish, run_dir)
    except Interrupted as exc:
        return finish({"status": "failed", "failure_class": "interrupted",
                       "detail": f"orchestrator got {exc}; worker process tree killed", "duration_s": 0})
    except Exception as exc:  # never leave a ledger row stuck at "running"
        return finish({"status": "failed", "failure_class": "internal",
                       "detail": f"{type(exc).__name__}: {exc}", "duration_s": 0})


def _run_body(agent: str, mode: str, args: argparse.Namespace, brief: str,
              resume: Optional[sqlite3.Row], run_id: str, cwd: Path, row: Dict[str, Any],
              finish, run_dir: Path) -> Dict[str, Any]:
    worktree = branch = base_sha = None
    origin_dirty = 0
    if resume:
        row["resumed_from"] = resume["id"]
        if resume["worktree"]:
            worktree = Path(resume["worktree"])
            if not worktree.is_dir():
                return finish({"status": "failed", "failure_class": "worktree",
                               "detail": f"worktree {worktree} no longer exists", "duration_s": 0})
            branch, base_sha = resume["branch"], resume["base_sha"]
            cwd = worktree
        elif resume["mode"] == "task" and resume["base_sha"]:
            # An --in-place task: keep reporting changes against the original base.
            args.in_place = True
            base_sha = resume["base_sha"]
            cwd = Path(resume["cwd"]) if resume["cwd"] else cwd
    elif mode == "task" and not args.in_place:
        if not shutil.which("git"):
            return finish({"status": "unavailable", "failure_class": "no_git",
                           "detail": "task mode needs git to make a worktree and git is not on PATH; "
                                     "use --mode review, or --in-place in a scratch copy", "duration_s": 0})
        if not repo_facts(cwd, None).get("is_git"):
            return finish({"status": "failed", "failure_class": "not_a_repo",
                           "detail": f"{cwd} is not a git repository; task mode needs one (or use --in-place)",
                           "duration_s": 0})
        origin_dirty = repo_facts(cwd, None).get("dirty_count", 0)
        try:
            worktree, branch, base_sha = make_worktree(cwd, args.base, run_id, agent)
        except RuntimeError as exc:
            return finish({"status": "failed", "failure_class": "worktree", "detail": str(exc), "duration_s": 0})
        cwd = worktree
    elif mode == "task" and args.in_place:
        base_sha = git(["rev-parse", "HEAD"], cwd, check=False).strip() or None
    row.update(worktree=str(worktree) if worktree else None, branch=branch, base_sha=base_sha)
    ledger_write(row)

    facts = repo_facts(cwd, args.base if mode == "review" else None)
    if mode == "review" and args.base and facts.get("is_git") and not facts.get("base_sha"):
        return finish({"status": "failed", "failure_class": "bad_base", "duration_s": 0,
                       "detail": f"--base {args.base} does not resolve to a common ancestor of HEAD in "
                                 f"{cwd}; fetch it or pass a ref that exists (e.g. origin/main)"})
    facts["origin_dirty"] = origin_dirty
    if resume:
        prompt = brief.strip() + "\n\n" + RETURN_FOOTER[mode]
    else:
        prompt = build_prompt(lane_header(run_id, agent, mode, facts, worktree, branch, base_sha), brief, mode)

    res = execute(agent=agent, mode=mode, cwd=cwd, prompt=prompt, model=args.model, effort=args.effort,
                  timeout=args.timeout, allow_metered=args.allow_metered, passthrough=args.pass_env or [],
                  run_dir=run_dir, resume_session=resume["session_id"] if resume else None)
    if mode == "task" and base_sha and (worktree or args.in_place):
        res["changes"] = capture_changes(cwd, base_sha, run_dir) if worktree else {
            "diff_stat": git(["diff", "--stat", base_sha], cwd, check=False).strip(),
            "files": [n for n in git(["diff", "--name-only", base_sha], cwd, check=False).splitlines() if n]
                     + [f"{n} (untracked)" for n in git(["ls-files", "--others", "--exclude-standard"],
                                                         cwd, check=False).splitlines() if n]}
        if origin_dirty:
            res["origin_dirty"] = origin_dirty
        res["worktree"], res["branch"], res["base_sha"] = (str(worktree) if worktree else str(cwd)), branch, base_sha
    return finish(res)


def render(res: Dict[str, Any], max_chars: int) -> str:
    head = f"## {res.get('agent')} {res.get('mode')}: {res['status'].upper()}"
    bits = [f"run {res.get('run_id')}", f"{res.get('duration_s', 0)}s"]
    if res.get("model"):
        bits.append(f"model {res['model']}")
    if res.get("cost_usd") is not None:
        bits.append(f"list-price ${res['cost_usd']:.2f}")
    if res.get("session_id"):
        bits.append(f"session {res['session_id']}")
    lines = [head, " · ".join(bits)]
    if res["status"] != "ok":
        lines.append(f"**{res.get('failure_class')}**: {(res.get('detail') or '').strip()[:800]}")
    if res.get("denials"):
        lines.append(f"Permission denials: {', '.join(res['denials'])}")
    ch = res.get("changes")
    if ch:
        lines.append(f"Worktree: `{res.get('worktree')}` branch `{res.get('branch')}` from `{(res.get('base_sha') or '')[:12]}`")
        if res.get("origin_dirty"):
            lines.append(f"NOTE: your checkout had {res['origin_dirty']} uncommitted paths the worker could not see.")
        if ch.get("agent_commits"):
            lines.append(f"NOTE: the agent made {ch['agent_commits']} commit(s) despite instructions.")
        lines.append("Changes:\n```\n" + (ch.get("diff_stat") or "(no changes)") + "\n```")
        if ch.get("patch"):
            lines.append(f"Patch: `{ch['patch']}`")
    text = (res.get("result") or "").strip()
    if text:
        if len(text) > max_chars:
            text = text[:max_chars] + f"\n\n[truncated: {len(text)} chars total, full text in {res['run_dir']}/result.md]"
        lines.append("")
        lines.append(text)
    lines.append("")
    lines.append(f"Artifacts: `{res.get('run_dir')}`")
    return "\n".join(lines)


def warn_brief(brief: str) -> None:
    n = estimate_tokens(brief)
    if n > BRIEF_WARN_TOKENS:
        print(f"note: brief is ~{n} tokens. Briefs over ~{BRIEF_WARN_TOKENS} usually paste material the "
              "agent could read itself; prefer file pointers.", file=sys.stderr)


def check_cwd(args: argparse.Namespace) -> None:
    cwd = Path(args.cwd).expanduser()
    if not cwd.is_dir():
        raise UsageError(f"--cwd {args.cwd} is not a directory")


def cmd_run(args: argparse.Namespace) -> int:
    resume_row = None
    if args.resume:
        with db() as conn:
            resume_row = conn.execute("SELECT * FROM runs WHERE id=?", (args.resume,)).fetchone()
        if not resume_row or not resume_row["session_id"]:
            raise UsageError(f"no resumable run {args.resume!r} (need a finished run with a session id)")
        args.agent, args.mode = resume_row["agent"], resume_row["mode"]
        args.cwd = resume_row["worktree"] or resume_row["cwd"]
    agents = parse_agents(args.agent or "auto")
    check_cwd(args)
    brief = read_brief(args)
    warn_brief(brief)
    last: Dict[str, Any] = {}
    for i, agent in enumerate(agents):
        res = run_one(agent, args.mode, args, brief, resume_row)
        last = res
        fallthrough = res["status"] == "unavailable" or res.get("failure_class") in ("quota", "auth")
        if not fallthrough or i == len(agents) - 1:
            break
        print(f"{agent} {res['status']} ({res.get('failure_class')}: {(res.get('detail') or '')[:160]}); "
              f"falling through to {agents[i + 1]}", file=sys.stderr)
    if last.get("status") == "unavailable" and last.get("failure_class") != "no_git":
        last["fallback"] = NO_AGENT_HINT
    if args.json:
        print(json.dumps(last, indent=2, default=str))
    else:
        print(render(last, args.max_chars))
        if last.get("fallback"):
            print(f"\n{NO_AGENT_HINT}")
    return last["exit_code"]


def cmd_review(args: argparse.Namespace) -> int:
    agents = parse_agents(args.agents)
    if args.exclude_family:
        agents = [a for a in agents if FAMILY[a] != args.exclude_family]
    if not agents:
        raise UsageError("no agents left after --exclude-family")
    check_cwd(args)
    brief = read_brief(args)
    warn_brief(brief)
    args.mode = "review"
    args.in_place = False
    results: Dict[str, Dict[str, Any]] = {}

    def worker(a: str) -> None:
        try:
            results[a] = run_one(a, "review", args, brief)
        except Interrupted as exc:  # also raised by a stop that landed during preflight
            results[a] = {"agent": a, "mode": "review", "status": "failed", "failure_class": "interrupted",
                          "detail": str(exc), "exit_code": EXIT_FAILED, "run_dir": ""}
        except Exception as exc:  # one seat must never sink the panel
            results[a] = {"agent": a, "mode": "review", "status": "failed", "failure_class": "internal",
                          "detail": repr(exc), "exit_code": EXIT_FAILED, "run_dir": ""}

    threads = [threading.Thread(target=worker, args=(a,), daemon=True) for a in agents]
    try:
        for t in threads:
            t.start()
        for t in threads:
            while t.is_alive():
                t.join(timeout=0.5)
    except Interrupted as exc:
        _kill_all_live()
        for t in threads:
            if t.is_alive():
                t.join(timeout=15)  # seats finalize their own ledger rows as "interrupted"
        _finalize_open(str(exc) or "a stop signal")
        print("review panel interrupted; all workers stopped", file=sys.stderr)
        return EXIT_FAILED
    ordered = [results[a] for a in agents]
    ok = [r for r in ordered if r["status"] == "ok"]
    if args.json:
        payload: Dict[str, Any] = {"seats": ordered}
        if not ok and all(r["status"] == "unavailable" for r in ordered):
            payload["fallback"] = NO_AGENT_HINT
        print(json.dumps(payload, indent=2, default=str))
    else:
        fams = sorted({FAMILY[r["agent"]] for r in ok})
        print(f"# Review panel: {len(ok)}/{len(ordered)} seats completed; families: {', '.join(fams) or 'none'}")
        for r in ordered:
            if r["status"] != "ok":
                print(f"- {r['agent']}: {r['status']} ({r.get('failure_class')}): {(r.get('detail') or '')[:200]}")
        print()
        for r in ok:
            print(render(r, args.max_chars))
            print()
        if not ok and all(r["status"] == "unavailable" for r in ordered):
            print(NO_AGENT_HINT)
        elif len(fams) == 1:
            print(f"Only one model family ({fams[0]}) completed: this is a single-family review. "
                  "Add a second opinion from your own subagent on a different model if it matters.")
        print("Treat every finding as a claim to verify against the code, not as a fact.")
    return EXIT_OK if ok else (EXIT_UNAVAILABLE if all(r["status"] == "unavailable" for r in ordered) else EXIT_FAILED)


def cmd_runs(args: argparse.Namespace) -> int:
    with db() as conn:
        rows = conn.execute("SELECT * FROM runs ORDER BY started_at DESC LIMIT ?", (args.last,)).fetchall()
    if args.json:
        print(json.dumps([dict(r) for r in rows], indent=2))
        return EXIT_OK
    for r in rows:
        cost = f" ${r['cost_usd']:.2f}" if r["cost_usd"] else ""
        print(f"{r['id']}  {r['agent']:6} {r['mode']:6} {r['status']:11} {r['duration_s'] or 0:>6}s{cost}  "
              f"{r['failure_class'] or ''}  {Path(r['cwd']).name if r['cwd'] else ''}")
    return EXIT_OK


def cmd_show(args: argparse.Namespace) -> int:
    with db() as conn:
        r = conn.execute("SELECT * FROM runs WHERE id=?", (args.run_id,)).fetchone()
    if not r:
        raise UsageError(f"no run {args.run_id}")
    meta = dict(r)
    rd = Path(r["run_dir"])
    result = (rd / "result.md").read_text(encoding="utf-8") if (rd / "result.md").exists() else ""
    print(json.dumps(meta, indent=2))
    print()
    print(result)
    return EXIT_OK


# --------------------------------------------------------------------------- briefs

BRIEFS = {
    "implement": """# Outcome
<One observable result, and why it matters. Quote the user's exact constraints if they are material.>

# Acceptance
- <normal case> / <edge case> / <what must NOT change>
- Run `<focused test command>`, then `<broader gate>`.

# Scope
- May change: <paths>
- Preserve: <public interfaces, behavior, compatibility>

# Decisions already made (do not reopen)
- <choice> because <reason>
- Rejected: <approach>, because <observed result>

# Read first
- `<path#symbol>`: <why>
- `<test file>`: nearest existing test

# Stop if
- The change needs files outside scope, requirements conflict, or a check cannot run.
""",
    "review": """# What changed and why
<Neutral one-paragraph intent. Do not include your own diagnosis or earlier findings.>

# Criteria
- Must hold: <invariants, behavior>
- Out of scope: <what not to review>

# Focus
- <the riskiest part, if known: concurrency, auth, money, migrations...>

# Read first
- The diff (the header above names the range). Then changed callers and tests.
""",
    "debug": """# Symptom
Expected: <...>  Observed: <exact error/output>  Measured by: `<command>` on <date/version>

# Reproduction
`<minimal command or fixture>`; known-good comparator: <commit/config if any>

# Already tried (do not repeat without new evidence)
- <attempt> -> <result>

# Hypotheses (unverified)
- <hypothesis>: test with <check>

# Return
Ranked explanations with supporting and refuting evidence, exact commands, and the next test.
""",
    "critique": """# Proposal
<The plan or design, or a pointer to the file holding it.>

# Decide whether it meets
1. <criterion, in priority order>
2. <hard constraint>

# Known facts vs assumptions
- Verified: <fact, how measured>
- Unverified: <assumption>

# Return
Your independent read first, then the strongest objection, missing evidence,
a recommendation, and what would flip it.
""",
}


def cmd_brief(args: argparse.Namespace) -> int:
    print(BRIEFS[args.kind])
    return EXIT_OK


# --------------------------------------------------------------------------- cli


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="coding_agent.py", description=__doc__.split("\n\n")[0])
    p.add_argument("--version", action="version", version=VERSION)
    sub = p.add_subparsers(dest="cmd", required=True)

    def common(sp: argparse.ArgumentParser) -> None:
        sp.add_argument("--cwd", default=".", help="repository or directory to work in (default .)")
        sp.add_argument("--brief", help="file holding the task brief, or - for stdin")
        sp.add_argument("--prompt", help="short inline brief (prefer --brief for anything real)")
        sp.add_argument("--base", help="git ref: review the change base...HEAD / start a task worktree from here")
        sp.add_argument("--model", help="model slug for the CLI (default: the CLI's own default)")
        sp.add_argument("--effort", help="reasoning effort (low|medium|high|xhigh|max, per CLI support)")
        sp.add_argument("--timeout", type=int, default=1200, help="seconds before the process tree is killed")
        sp.add_argument("--allow-metered", action="store_true",
                        help="permit per-token API-key auth and pass vendor API keys to the child")
        sp.add_argument("--pass-env", action="append", metavar="NAME",
                        help="also pass this environment variable to the child (repeatable)")
        sp.add_argument("--retry", action="store_true", help="retry an agent marked unavailable by a recent run")
        sp.add_argument("--max-chars", type=int, default=12000, help="truncate printed result text")
        sp.add_argument("--json", action="store_true", help="machine-readable output")

    d = sub.add_parser("doctor", help="which agents are usable on this machine")
    d.add_argument("--agents", help="comma list (default all)")
    d.add_argument("--probe", action="store_true", help="also send one tiny real prompt to each agent")
    d.add_argument("--allow-metered", action="store_true")
    d.add_argument("--retry", action="store_true")
    d.add_argument("--json", action="store_true")
    d.set_defaults(func=cmd_doctor)

    r = sub.add_parser("run", help="run one agent (comma list = fall through on unavailable)")
    r.add_argument("agent", nargs="?", default="auto",
                   help="claude | codex | agy, a fallback list like codex,claude, or auto (default: "
                        "first usable of codex, claude, agy)")
    r.add_argument("--mode", choices=("review", "task"), default="review")
    r.add_argument("--in-place", action="store_true", help="task mode: edit the checkout itself instead of a new worktree")
    r.add_argument("--resume", metavar="RUN_ID", help="continue an earlier run's session with a follow-up brief")
    common(r)
    r.set_defaults(func=cmd_run)

    v = sub.add_parser("review", help="review panel across agents, in parallel")
    v.add_argument("--agents", default="claude,codex,agy", help="comma list, or auto (all three)")
    v.add_argument("--exclude-family", choices=sorted(set(FAMILY.values())),
                   help="drop the author's own family (anthropic|openai|google)")
    common(v)
    v.set_defaults(func=cmd_review)

    b = sub.add_parser("brief", help="print a brief template")
    b.add_argument("--kind", choices=sorted(BRIEFS), default="implement")
    b.set_defaults(func=cmd_brief)

    ls = sub.add_parser("runs", help="recent runs")
    ls.add_argument("--last", type=int, default=15)
    ls.add_argument("--json", action="store_true")
    ls.set_defaults(func=cmd_runs)

    sh = sub.add_parser("show", help="one run's metadata and result")
    sh.add_argument("run_id")
    sh.set_defaults(func=cmd_show)
    return p


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    for sig in (signal.SIGTERM, signal.SIGHUP, signal.SIGINT):
        signal.signal(sig, _on_signal)
    try:
        return args.func(args)
    except UsageError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_USAGE
    except (KeyboardInterrupt, Interrupted) as exc:
        _STOP.set()
        _kill_all_live()
        _finalize_open(str(exc) or "an interrupt")
        return 130
    except BrokenPipeError:
        return EXIT_OK
    except (OSError, sqlite3.Error) as exc:
        hint = ""
        if isinstance(exc, (PermissionError, sqlite3.OperationalError)) or getattr(exc, "errno", 0) == 30:
            hint = " (if this is the state dir, set CODING_AGENTS_HOME to a writable directory)"
        print(f"error: {type(exc).__name__}: {exc}{hint}", file=sys.stderr)
        return EXIT_FAILED


if __name__ == "__main__":
    sys.exit(main())
