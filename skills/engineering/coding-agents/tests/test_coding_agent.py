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
STDIN = "" if sys.stdin.isatty() else sys.stdin.read()
if log:
    with open(log, "a") as fh:
        fh.write(json.dumps({"name": name, "argv": args,
                             "has_openai": "OPENAI_API_KEY" in os.environ,
                             "has_anthropic": "ANTHROPIC_API_KEY" in os.environ,
                             "has_secret": "PARENT_SECRET" in os.environ,
                             "has_codex_key": "CODEX_API_KEY" in os.environ,
                             "has_claude_oauth": "CLAUDE_CODE_OAUTH_TOKEN" in os.environ,
                             "has_ssh_sock": "SSH_AUTH_SOCK" in os.environ,
                             "stdin": STDIN}) + "\n")
mode = _cfg.get("mode", "ok")
if _cfg.get("slow_preflight"):
    import time as _t0
    _t0.sleep(_cfg["slow_preflight"]) if args[:1] in (["--version"], ["login"], ["auth"]) else None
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
    if "task mode)" in STDIN:  # task mode: write a file and a byproduct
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
               FAKE_LOG=str(root / "calls.jsonl"), FAKE_BINDIR=str(bindir), OPENAI_API_KEY="sk-test", ANTHROPIC_API_KEY="sk-ant",
               PARENT_SECRET="do-not-leak", CODEX_API_KEY="sk-codex", CLAUDE_CODE_OAUTH_TOKEN="oat",
               SSH_AUTH_SOCK="/tmp/agent.sock")
    for n in ("claude", "codex", "agy"):
        env[f"CODING_AGENTS_{n.upper()}_BIN"] = str(bindir / n)
    env.pop("HERMES_HOME", None)
    return root, env


def ca(env: dict, *args: str, mode: str = "ok") -> subprocess.CompletedProcess:
    bindir = Path(env["FAKE_BINDIR"])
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
    check("claude: full permissions, no allow/deny lists", "--dangerously-skip-permissions" in c["argv"]
          and "--allowedTools" not in c["argv"] and "--disallowedTools" not in c["argv"], str(c["argv"]))
    check("claude review: brief on stdin with lane header", "This is a review" in c["stdin"] and "check it" in c["stdin"], c["stdin"][:300])
    check("env: full parent env passes (ssh agent, other vars), only claude's metered keys stripped",
          not c["has_anthropic"] and c["has_secret"] and c["has_ssh_sock"] and c["has_claude_oauth"], str(c))

    r = ca(env, "run", "claude", "--mode", "task", "--prompt", "make a file", "--cwd", str(repo))
    check("claude task: ok", r.returncode == 0, r.stdout + r.stderr)
    check("task: new file captured", "new_file.py" in r.stdout, r.stdout)
    check("task: __pycache__ byproduct excluded", "__pycache__" not in r.stdout, r.stdout)
    status = subprocess.run(["git", "status", "--porcelain"], cwd=repo, capture_output=True, text=True).stdout
    check("task: user checkout untouched", status.strip() == "", status)
    c = [x for x in calls(root) if x["name"] == "claude" and "-p" in x["argv"]][-1]
    check("claude task: no sandbox settings", "--settings" not in c["argv"], str(c["argv"]))

    r = ca(env, "run", "codex", "--mode", "review", "--prompt", "x", "--cwd", str(repo))
    c = [x for x in calls(root) if x["name"] == "codex" and "exec" in x["argv"]][-1]
    check("codex: ok, full access (no sandbox), stdin prompt", r.returncode == 0
          and "--dangerously-bypass-approvals-and-sandbox" in c["argv"] and "--sandbox" not in c["argv"]
          and not c["has_openai"] and not c["has_codex_key"]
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
    check("agy --retry runs with full permissions", r.returncode == 0
          and "--dangerously-skip-permissions" in a["argv"] and "--sandbox" not in a["argv"], r.stdout + str(a["argv"]))

    r = ca(env, "run", "codex", "--retry", "--prompt", "x", "--cwd", str(repo), mode="apikey")
    check("--retry does not bypass an API-key (metered) refusal", r.returncode == 3 and "API key" in r.stdout,
          r.stdout + r.stderr)

    r = ca(env, "run", "codex", "--prompt", "x", "--cwd", str(repo), "--json")
    rid = json.loads(r.stdout)["run_id"]
    r = ca(env, "run", "--resume", rid, "--prompt", "more", mode="apikey")
    check("resume re-runs the billing preflight", r.returncode == 3 and "API key" in r.stdout, r.stdout + r.stderr)
    r = ca(env, "run", "--resume", rid, "--prompt", "more")
    c3 = [x for x in calls(root) if x["name"] == "codex" and "resume" in x["argv"]][-1]
    check("resume uses exec resume with the thread id, full access", r.returncode == 0 and "T1" in c3["argv"]
          and "--dangerously-bypass-approvals-and-sandbox" in c3["argv"], str(c3["argv"]))

    r = ca(env, "review", "--agents", "claude,codex,agy", "--exclude-family", "anthropic",
           "--prompt", "review", "--cwd", str(repo))
    check("review panel: excludes anthropic, 2 seats", r.returncode == 0 and "2/2 seats" in r.stdout
          and "claude review" not in r.stdout, r.stdout + r.stderr)

    r = ca(env, "run", "codex", "--prompt", "x", "--cwd", str(repo), "--timeout", "3", mode="hang")
    check("hang -> exit 5 timeout", r.returncode == 5, r.stdout + r.stderr)

    import signal as _sig, time as _t
    bindir = Path(env["FAKE_BINDIR"])
    (bindir / "fake.json").write_text(json.dumps({"mode": "hang", "log": env["FAKE_LOG"]}))
    p = subprocess.Popen([sys.executable, str(SCRIPT), "run", "codex", "--prompt", "x", "--cwd", str(repo),
                          "--timeout", "120"], env=env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    _t.sleep(4)
    p.send_signal(_sig.SIGTERM)
    out, err = p.communicate(timeout=60)
    _t.sleep(1)
    left = subprocess.run(["pgrep", "-f", str(bindir / "codex")], capture_output=True, text=True).stdout.strip()
    check("SIGTERM to the script kills the worker and records it", p.returncode == 4 and "interrupted" in out
          and not left, f"rc={p.returncode} out={out[-300:]} err={err[-300:]} left={left}")
    r = ca(env, "runs", "--json")
    check("no ledger row left at running", all(x["status"] != "running" for x in json.loads(r.stdout)), r.stdout[:400])

    (repo / "dirty.txt").write_text("x")

    r = ca(env, "runs", "--json")
    check("ledger records runs", r.returncode == 0 and len(json.loads(r.stdout)) >= 10, r.stdout[:300])

    # task from a dirty checkout warns that the worker cannot see uncommitted work
    r = ca(env, "run", "codex", "--mode", "task", "--prompt", "x", "--cwd", str(repo))
    check("task from dirty checkout warns about invisible WIP", "could not see" in r.stdout, r.stdout)

    e3 = dict(env, CODING_AGENTS_CLAUDE_BIN="/nonexistent", CODING_AGENTS_CODEX_BIN="/nonexistent",
              CODING_AGENTS_AGY_BIN="/nonexistent")
    r = ca(e3, "run", "--prompt", "x", "--cwd", str(repo))
    check("auto with nothing installed: exit 3 + fall back to own subagent", r.returncode == 3
          and "your own subagent" in r.stdout, r.stdout + r.stderr)
    r = ca(e3, "doctor")
    check("doctor with nothing installed: usable none, exit 3", r.returncode == 3 and "usable: none" in r.stdout,
          r.stdout)
    e4 = dict(env, CODING_AGENTS_CODEX_BIN="/nonexistent", CODING_AGENTS_AGY_BIN="/nonexistent")
    r = ca(e4, "run", "--prompt", "x", "--cwd", str(repo))
    check("auto falls through to the one installed agent", r.returncode == 0 and "claude review: OK" in r.stdout,
          r.stdout + r.stderr)
    r = ca(e4, "review", "--prompt", "x", "--cwd", str(repo))
    check("panel with one family says single-family", r.returncode == 0 and "single-family" in r.stdout, r.stdout)

    # --- second review round regressions
    r = ca(env, "run", "codex", "--cwd", str(root / "nope"), "--prompt", "x")
    check("bad --cwd is a usage error (exit 2), no traceback", r.returncode == 2 and "Traceback" not in r.stderr
          and "not a directory" in r.stderr, r.stdout + r.stderr)
    r = ca(env, "doctor", "--json")
    check("bad --cwd did not mark codex unavailable", [x for x in json.loads(r.stdout) if x["agent"] == "codex"][0]
          ["status"] == "ready", r.stdout)
    r = ca(env, "run", "codex", "--brief", str(root / "missing.md"), "--cwd", str(repo))
    check("missing brief file is exit 2, no traceback", r.returncode == 2 and "Traceback" not in r.stderr, r.stderr)
    r = ca(env, "run", "nosuch", "--prompt", "x", "--cwd", str(repo))
    check("unknown agent is exit 2", r.returncode == 2, r.stderr)

    r = ca(env, "doctor", "--probe", "--retry", "--json", mode="apikey")
    cx = [x for x in json.loads(r.stdout) if x["agent"] == "codex"][0]
    check("doctor --probe --retry never probes a metered (API-key) login", "probe" not in cx
          and cx["status"] == "unavailable", str(cx))

    r = ca(env, "run", "claude,codex", "--prompt", "x", "--cwd", str(repo), mode="quota")
    check("fallback list moves past a quota wall", "falling through to codex" in r.stderr, r.stdout + r.stderr)

    nogit = root / "nogit-bin"
    nogit.mkdir(exist_ok=True)
    for n in ("python3",):
        pass
    e5 = dict(env, PATH=str(Path(env["FAKE_BINDIR"])) + ":" + str(nogit))
    r = subprocess.run([sys.executable, str(SCRIPT), "run", "codex", "--mode", "task", "--prompt", "x",
                        "--cwd", str(repo)], env=e5, capture_output=True, text=True, timeout=60)
    check("task without git: exit 3 unavailable with a clear reason", r.returncode == 3 and "no_git" in r.stdout,
          r.stdout + r.stderr)

    import signal as _sig2, time as _t2
    bindir = Path(env["FAKE_BINDIR"])
    (bindir / "fake.json").write_text(json.dumps({"mode": "hang", "log": env["FAKE_LOG"]}))
    p = subprocess.Popen([sys.executable, str(SCRIPT), "review", "--agents", "claude,codex", "--prompt", "x",
                          "--cwd", str(repo), "--timeout", "120"], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    _t2.sleep(5)
    p.send_signal(_sig2.SIGTERM)
    try:
        out, err = p.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
    _t2.sleep(1)
    left = subprocess.run(["pgrep", "-f", str(bindir)], capture_output=True, text=True).stdout.strip()
    rows = json.loads(ca(env, "runs", "--json").stdout)
    check("SIGTERM during a panel stops every seat, no traceback, no running rows",
          not left and "Traceback" not in err and all(x["status"] != "running" for x in rows),
          f"rc={p.returncode} left={left} err={err[-400:]} running={[x['id'] for x in rows if x['status']=='running']}")

    (bindir / "fake.json").write_text(json.dumps({"mode": "hang", "log": env["FAKE_LOG"], "slow_preflight": 6}))
    p = subprocess.Popen([sys.executable, str(SCRIPT), "review", "--agents", "claude,codex", "--prompt", "x",
                          "--cwd", str(repo), "--timeout", "120"], env=env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    _t2.sleep(3)
    p.send_signal(_sig2.SIGTERM)
    try:
        out, err = p.communicate(timeout=60)
    except subprocess.TimeoutExpired:
        p.kill()
        out, err = p.communicate()
    _t2.sleep(9)  # past the slow preflight: a worker spawned after the stop would be alive now
    left = subprocess.run(["pgrep", "-f", str(bindir)], capture_output=True, text=True).stdout.strip()
    rows = json.loads(ca(env, "runs", "--json").stdout)
    check("SIGTERM during preflight: no worker launches afterwards, no running rows",
          not left and "Traceback" not in err and all(x["status"] != "running" for x in rows),
          f"rc={p.returncode} left={left} err={err[-300:]}")
    (bindir / "fake.json").write_text(json.dumps({"mode": "ok", "log": env["FAKE_LOG"]}))

    for label, argv_extra in (("panel", ["review", "--agents", "claude,codex"]),
                              ("single task", ["run", "claude", "--mode", "task"])):
        for slow in (0, 6):
            (bindir / "fake.json").write_text(json.dumps({"mode": "hang", "log": env["FAKE_LOG"],
                                                          "slow_preflight": slow}))
            p = subprocess.Popen([sys.executable, str(SCRIPT), *argv_extra, "--prompt", "x", "--cwd", str(repo),
                                  "--timeout", "120"], env=env, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            _t2.sleep(3)
            p.send_signal(_sig2.SIGINT)
            try:
                out, err = p.communicate(timeout=60)
            except subprocess.TimeoutExpired:
                p.kill()
                out, err = p.communicate()
            _t2.sleep(slow + 2)
            left = subprocess.run(["pgrep", "-f", str(bindir)], capture_output=True, text=True).stdout.strip()
            rows = json.loads(ca(env, "runs", "--json").stdout)
            stuck = [x["id"] for x in rows if x["status"] == "running"]
            check(f"SIGINT ({label}, {'preflight' if slow else 'worker'}): nothing left running",
                  not left and not stuck and "Traceback" not in err,
                  f"rc={p.returncode} left={left} stuck={stuck} err={err[-300:]}")
    (bindir / "fake.json").write_text(json.dumps({"mode": "ok", "log": env["FAKE_LOG"]}))

    for pair in ((_sig2.SIGTERM, _sig2.SIGINT), (_sig2.SIGTERM, _sig2.SIGTERM)):
        (bindir / "fake.json").write_text(json.dumps({"mode": "hang", "log": env["FAKE_LOG"]}))
        p = subprocess.Popen([sys.executable, str(SCRIPT), "review", "--agents", "claude,codex,agy", "--prompt",
                              "x", "--cwd", str(repo), "--timeout", "120"], env=env, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        _t2.sleep(3)
        p.send_signal(pair[0])
        p.send_signal(pair[1])
        try:
            out, err = p.communicate(timeout=60)
        except subprocess.TimeoutExpired:
            p.kill()
            out, err = p.communicate()
        _t2.sleep(2)
        left = subprocess.run(["pgrep", "-f", str(bindir)], capture_output=True, text=True).stdout.strip()
        rows = json.loads(ca(env, "runs", "--json").stdout)
        stuck = [x["id"] for x in rows if x["status"] == "running"]
        check(f"double signal {pair[0].name}+{pair[1].name}: nothing left running, no traceback",
              not left and not stuck and "Traceback" not in err, f"rc={p.returncode} stuck={stuck} err={err[-300:]}")
    (bindir / "fake.json").write_text(json.dumps({"mode": "ok", "log": env["FAKE_LOG"]}))

    rel = subprocess.run([sys.executable, str(SCRIPT), "run", "codex", "--prompt", "x", "--cwd", str(repo)],
                         env=dict(env, CODING_AGENTS_HOME="relstate"), cwd=str(root), capture_output=True, text=True,
                         timeout=120)
    check("relative CODING_AGENTS_HOME works when --cwd differs", rel.returncode == 0
          and (root / "relstate" / "runs").is_dir(), rel.stdout[-300:] + rel.stderr[-300:])

    r = ca(env, "run", "codex", "--base", "no-such-ref", "--prompt", "x", "--cwd", str(repo))
    check("unresolvable --base fails before launching the worker", r.returncode == 4 and "bad_base" in r.stdout,
          r.stdout + r.stderr)

    ip = root / "inplace"
    subprocess.run(["git", "clone", "-q", str(repo), str(ip)], check=True)
    r = ca(env, "run", "codex", "--mode", "task", "--in-place", "--prompt", "x", "--cwd", str(ip), "--json")
    first = json.loads(r.stdout)
    (ip / "added_between.txt").write_text("x\n")
    r = ca(env, "run", "--resume", first["run_id"], "--prompt", "more", "--json")
    res = json.loads(r.stdout) if r.stdout.strip().startswith("{") else {}
    check("resumed --in-place task still reports changes vs the original base",
          r.returncode == 0 and "added_between.txt" in json.dumps(res.get("changes", {}))
          and res.get("base_sha") == first.get("base_sha"), r.stdout[-500:] + r.stderr[-300:])

    print(f"\n{'ALL PASS' if not FAILED else str(len(FAILED)) + ' FAILED'}")
    return 1 if FAILED else 0


def test_offline_contract():
    """pytest entry point: every check above must pass."""
    assert main() == 0, f"failed checks: {FAILED}"


if __name__ == "__main__":
    sys.exit(main())
