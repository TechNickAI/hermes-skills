#!/usr/bin/env python3
"""Offline checks for coding_agent.py. No model calls, no real CLIs needed.

Run: python3 skills/engineering/coding-agents/tests/test_coding_agent.py  (or via pytest)

Fake `claude`, `codex` and `agy` binaries replay recorded event shapes, so the
argv contract, event parsing, failure classification, worktree capture, env
scrubbing and timeout cleanup are all exercised end to end.
"""

from __future__ import annotations

import json
import os
import stat
import subprocess
import sys
import tempfile
import textwrap
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPT = HERE.parent / "scripts" / "coding_agent.py"

FAKE = r'''#!/usr/bin/env python3
import json, os, sys, time
name = os.path.basename(sys.argv[0])
args = sys.argv[1:]
# Control comes from a file beside the binary: the env allowlist (correctly) strips
# arbitrary variables, so FAKE_* env vars never reach us.
_cfg = json.load(open(os.path.join(os.path.dirname(os.path.abspath(sys.argv[0])), "fake.json")))
log = _cfg["log"]
if log:
    with open(log, "a") as fh:
        fh.write(json.dumps({"name": name, "argv": args,
                             "has_openai": "OPENAI_API_KEY" in os.environ,
                             "has_anthropic": "ANTHROPIC_API_KEY" in os.environ,
                             "has_secret": "PARENT_SECRET" in os.environ,
                             "stdin": "" if sys.stdin.isatty() else sys.stdin.read()}) + "\n")
mode = _cfg.get("mode", "ok")
if args[:1] == ["--version"]:
    print(f"{name} 9.9.9"); sys.exit(0)
if name == "claude" and args[:2] == ["auth", "status"]:
    print(json.dumps({"loggedIn": mode != "loggedout", "authMethod": "claude.ai"})); sys.exit(0)
if name == "codex" and args[:2] == ["login", "status"]:
    print({"apikey": "Logged in using an API key - sk-...", "loggedout": "Not logged in"}.get(mode, "Logged in using ChatGPT")); sys.exit(0)
if name == "agy" and args[:1] == ["usage"]:
    print("Gemini Models\tWeekly Limit Remaining\t100%\t2030-01-01"); sys.exit(0)
if mode == "hang":
    time.sleep(300)
if name == "claude":
    if mode == "quota":
        print(json.dumps({"type": "result", "subtype": "error", "is_error": True, "result": "You've hit your usage limit"})); sys.exit(1)
    print(json.dumps({"type": "system", "subtype": "init", "session_id": "S1", "model": "m"}))
    if "--settings" in args:  # task mode: write a file and a byproduct
        open("new_file.py", "w").write("x = 1\n")
        os.makedirs("__pycache__", exist_ok=True)
        open("__pycache__/junk.pyc", "wb").write(b"\0")
    print(json.dumps({"type": "result", "subtype": "success", "is_error": False, "result": "PONG report",
                      "session_id": "S1", "total_cost_usd": 0.1, "num_turns": 2,
                      "usage": {"input_tokens": 5, "output_tokens": 7, "cache_read_input_tokens": 100},
                      "modelUsage": {"claude-x": {}}, "permission_denials": []}))
    sys.exit(0)
if name == "codex":
    out = args[args.index("-o") + 1]
    print(json.dumps({"type": "thread.started", "thread_id": "T1"}))
    if mode == "model":
        print(json.dumps({"type": "turn.failed", "error": {"message": "model_not_found: not supported"}})); sys.exit(1)
    open(out, "w").write("PONG codex report")
    print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 3, "cached_input_tokens": 1, "output_tokens": 2}}))
    sys.exit(0)
if name == "agy":
    if mode == "banned":
        sys.stderr.write("error: This service has been disabled in this account for violation of Terms of Service.\n")
        print(json.dumps({"event": "result", "result": {"status": "ERROR", "response": "", "error": "disabled for violation of Terms of Service"}}))
        sys.exit(1)
    print(json.dumps({"event": "init", "conversation_id": "C1", "init": {}}))
    print(json.dumps({"event": "result", "result": {"status": "SUCCESS", "response": "PONG agy", "conversation_id": "C1", "usage": {}}}))
    sys.exit(0)
'''


def setup() -> tuple[Path, dict]:
    root = Path(tempfile.mkdtemp(prefix="ca-checks-"))
    bindir = root / "bin"
    bindir.mkdir()
    for n in ("claude", "codex", "agy"):
        p = bindir / n
        p.write_text(FAKE)
        p.chmod(p.stat().st_mode | stat.S_IEXEC)
    repo = root / "repo"
    repo.mkdir()
    g = ["git", "-c", "user.email=t@t", "-c", "user.name=t"]
    subprocess.run(["git", "init", "-q", "-b", "main"], cwd=repo, check=True)
    (repo / "a.py").write_text("print(1)\n")
    subprocess.run(g + ["add", "."], cwd=repo, check=True)
    subprocess.run(g + ["commit", "-qm", "init"], cwd=repo, check=True)
    env = dict(os.environ)
    env.update(CODING_AGENTS_HOME=str(root / "state"), CODING_AGENTS_USER_HOME=str(root),
               FAKE_LOG=str(root / "calls.jsonl"), OPENAI_API_KEY="sk-test", ANTHROPIC_API_KEY="sk-ant",
               PARENT_SECRET="do-not-leak")
    for n in ("claude", "codex", "agy"):
        env[f"CODING_AGENTS_{n.upper()}_BIN"] = str(bindir / n)
    env.pop("HERMES_HOME", None)
    return root, env


def ca(env: dict, *args: str, mode: str = "ok") -> subprocess.CompletedProcess:
    bindir = Path(env["CODING_AGENTS_CLAUDE_BIN"]).parent
    (bindir / "fake.json").write_text(json.dumps({"mode": mode, "log": env["FAKE_LOG"]}))
    return subprocess.run([sys.executable, str(SCRIPT), *args], env=env,
                          capture_output=True, text=True, timeout=120)


def calls(root: Path) -> list:
    p = root / "calls.jsonl"
    return [json.loads(l) for l in p.read_text().splitlines()] if p.exists() else []


FAILED = []


def check(name: str, cond: bool, detail: str = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -- {detail[:400]}"))
    if not cond:
        FAILED.append(name)


def main() -> int:
    root, env = setup()
    repo = root / "repo"

    r = ca(env, "doctor", "--json")
    rows = json.loads(r.stdout)
    check("doctor: all ready", r.returncode == 0 and all(x["status"] == "ready" for x in rows), r.stdout + r.stderr)

    r = ca(env, "doctor", "--json", mode="apikey")
    codex = [x for x in json.loads(r.stdout) if x["agent"] == "codex"][0]
    check("doctor: codex API-key login refused without --allow-metered", codex["status"] == "unavailable", str(codex))

    e2 = dict(env, CODING_AGENTS_CODEX_BIN=str(root / "missing"))
    r = ca(e2, "run", "codex", "--prompt", "hi", "--cwd", str(repo))
    check("missing binary -> exit 3 unavailable", r.returncode == 3 and "UNAVAILABLE" in r.stdout, r.stdout + r.stderr)

    r = ca(env, "run", "claude", "--mode", "review", "--prompt", "check it", "--cwd", str(repo))
    c = [x for x in calls(root) if x["name"] == "claude" and "-p" in x["argv"]][-1]
    check("claude review: ok + prose result", r.returncode == 0 and "PONG report" in r.stdout, r.stdout + r.stderr)
    check("claude review: dontAsk + read-only tools", "dontAsk" in c["argv"] and "Write" not in c["argv"]
          and "Bash(git diff *)" in c["argv"], str(c["argv"]))
    check("claude review: brief on stdin with lane header", "READ-ONLY" in c["stdin"] and "check it" in c["stdin"], c["stdin"][:300])
    check("env: metered keys and parent secrets stripped",
          not c["has_openai"] and not c["has_anthropic"] and not c["has_secret"], str(c))

    r = ca(env, "run", "claude", "--mode", "task", "--prompt", "make a file", "--cwd", str(repo))
    check("claude task: ok", r.returncode == 0, r.stdout + r.stderr)
    check("task: new file captured", "new_file.py" in r.stdout, r.stdout)
    check("task: __pycache__ byproduct excluded", "__pycache__" not in r.stdout, r.stdout)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    check("task: user checkout untouched", status.strip() == "", status)
    c = [x for x in calls(root) if x["name"] == "claude" and "-p" in x["argv"]][-1]
    check("claude task: sandbox settings passed", "--settings" in c["argv"] and "sandbox" in
          c["argv"][c["argv"].index("--settings") + 1], str(c["argv"]))

    r = ca(env, "run", "codex", "--mode", "review", "--prompt", "x", "--cwd", str(repo))
    c = [x for x in calls(root) if x["name"] == "codex" and "exec" in x["argv"]][-1]
    check("codex review: ok, read-only sandbox, stdin prompt", r.returncode == 0 and "read-only" in c["argv"]
          and c["argv"][1] == "-" and "PONG codex" in r.stdout, r.stdout + str(c["argv"]))

    r = ca(env, "run", "codex", "--prompt", "x", "--cwd", str(repo), mode="model")
    check("codex model error -> exit 4 failed/model", r.returncode == 4 and "model" in r.stdout, r.stdout)

    r = ca(env, "run", "claude", "--prompt", "x", "--cwd", str(repo), mode="quota")
    check("claude quota -> exit 4 quota", r.returncode == 4 and "quota" in r.stdout, r.stdout)

    r = ca(env, "run", "agy", "--prompt", "x", "--cwd", str(repo), mode="banned")
    check("agy banned -> exit 3", r.returncode == 3 and "banned" in r.stdout, r.stdout + r.stderr)
    r = ca(env, "run", "agy", "--prompt", "x", "--cwd", str(repo))
    check("agy ban remembered (preflight blocks next run)", r.returncode == 3 and "preflight" in r.stdout, r.stdout)
    r = ca(env, "run", "agy,codex", "--prompt", "x", "--cwd", str(repo))
    check("fallthrough agy -> codex", r.returncode == 0 and "codex review: OK" in r.stdout, r.stdout + r.stderr)
    r = ca(env, "run", "agy", "--retry", "--prompt", "x", "--cwd", str(repo))
    a = [x for x in calls(root) if x["name"] == "agy" and "-p" in x["argv"]][-1]
    check("agy --retry runs; plan mode + sandbox in review", r.returncode == 0 and "plan" in a["argv"]
          and "--sandbox" in a["argv"], r.stdout + str(a["argv"]))

    r = ca(env, "review", "--agents", "claude,codex,agy", "--exclude-family", "anthropic",
           "--prompt", "review", "--cwd", str(repo))
    check("review panel: excludes anthropic, 2 seats", r.returncode == 0 and "2/2 seats" in r.stdout
          and "claude review" not in r.stdout, r.stdout + r.stderr)

    r = ca(env, "run", "codex", "--prompt", "x", "--cwd", str(repo), "--timeout", "3", mode="hang")
    check("hang -> exit 5 timeout", r.returncode == 5, r.stdout + r.stderr)

    (repo / "dirty.txt").write_text("x")
    r = ca(env, "run", "codex", "--mode", "task", "--in-place", "--prompt", "x", "--cwd", str(repo))
    check("--in-place refuses dirty tree", r.returncode == 4 and "dirty" in r.stdout, r.stdout)

    r = ca(env, "runs", "--json")
    check("ledger records runs", r.returncode == 0 and len(json.loads(r.stdout)) >= 10, r.stdout[:300])

    print(f"\n{'ALL PASS' if not FAILED else str(len(FAILED)) + ' FAILED'}")
    return 1 if FAILED else 0


def test_offline_contract():
    """pytest entry point: every check above must pass."""
    assert main() == 0, f"failed checks: {FAILED}"


if __name__ == "__main__":
    sys.exit(main())
