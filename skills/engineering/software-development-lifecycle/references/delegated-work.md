# Handing coding to a subagent

_Load before you delegate a build, or when you take over a draft._

Use `delegation-handoff` for the general method, and `coding-agents` for Claude Code,
Codex or Antigravity. This is what changes for code.

**You still own the change.** A subagent's report is a claim. The lane, the review, the
merge and the deploy check stay with you.

## The brief

A subagent sees none of your conversation. Write down:

- the goal and the exact point to stop, such as "pushed branch, no PR";
- the owner's words, decisions already made, and approaches already rejected;
- the repo, base commit, its own clone, and which files it may change;
- the design, if you have picked one, so it does not stop to ask;
- acceptance checks it must run and show;
- "commit after each numbered item", so a cut-off run leaves something usable.

With several at once, give them all one shared file with the names, the exact data passed
between parts, and who owns which files. Hand over a real sample of that data early so the
next one is not blocked.

## When it comes back

```bash
git -C <clone> status --short
git -C <clone> log --oneline origin/main..HEAD
git ls-remote origin <branch>
```

- Read the diff. Run the tests yourself. Check each requirement in the code, especially
  one you sent midway; a running subagent may never have seen it.
- Look for work it finished but did not commit or push.
- Search the whole test tree for names it removed.
- When it moved code into a background task, find where that task's errors now go.
- A faithful port carries over the old code's bugs. Review it like new code.
- Take out unrelated changes, above all anything that turns a feature on.

## When it comes back unfinished

- Send the first gap back to the same subagent, with the exact list and the answers to
  whatever stopped it.
- If the second attempt is also unfinished, finish it yourself from its clone. A third one
  rereads everything and usually stalls in the same place.
- If a decision reversed the original goal, write one new brief that says it replaces the
  old one. Two conflicting instructions make it stop.

Never amend or rebase a commit another subagent is building on. After the last part lands,
run the whole thing together; separately green parts can still disagree.
