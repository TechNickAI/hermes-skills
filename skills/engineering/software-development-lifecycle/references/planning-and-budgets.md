# Planning, and when to stop iterating

_Load for a Deep plan, a production problem that needs the best fix, or review round 2 and
later._

## Measure the cause, then propose once

Before you pitch a fix, run the measurement that could prove your explanation wrong. Time
the real operation the way its caller runs it. List everything else that uses the same
resource. Then post one plan. Re-pitching after every discovery costs trust even when the
last version is right. If a later finding changes the plan, say so once, with the fact
that changed it.

When you build an earlier proposal, first check each part against the current code and
current production numbers, then build only what is still missing. An empty search or
metric means "unknown" until a search you know should match returns something.

## What a Deep plan contains

One page is usually enough. Post it before the build starts, including before you hand the
build to a subagent.

- The problem, how you know, and who notices.
- What already exists that you will reuse.
- The simplest option, and why the simpler ones you rejected fall short.
- Where new state lives, what identifies a record, and what happens on restart.
- How it fails, how anyone would know, and how you undo it.
- What you will check in production, and what result would prove the change wrong.

If the owner asked to approve the plan, wait. Otherwise post it and build.

## Round budgets

A round is one push followed by a full review. Budgets are 2 for Quick, 3 for Balanced and
5 for Deep. They exist because an AI reviewer can always find one more edge case, and a
few PRs that loop can take most of the time a repo spends waiting. Do not assume the big
changes are the ones that loop; measure your own repo with the command at the end of this
file.

At the budget:

- **Nothing serious open:** merge, if you may. Track smaller valid findings.
- **Something serious open:** do not merge. Work out which of these is true.
  - The change is too big. Split it and ship the safe part.
  - Reviewers disagree about something only the owner can decide. Ask one closed question
    with the tradeoff worked out.
  - The premise is wrong. Test the premise instead of fixing the next symptom.

**The clearest sign of a wrong premise is the same kind of bug in a new place each
round.** For example, "a stored copy can be stale" turning up in one reader after another
means the copy should not exist.

## Redesigning after the budget

1. Read every finding in full and name the mechanism they share. It is often code that
   infers a fact it could have read directly.
2. Look for something that states that fact: the vendor's API, an existing shared helper,
   an option the library already has switched off.
3. Write down what gets deleted, what replaces it, and what result would mean the new
   design has the same flaw.
4. Decide now what you will cut if that happens. After the findings arrive, one more patch
   always looks reasonable.
5. Start from the default branch and carry over only the parts that survive. Give the new
   design a full review, and say in the PR that an earlier design failed. Do not rename a
   patched branch to get a fresh budget.

Design documents loop the same way, because each revision adds text to question. Answer
findings by reusing or removing, not by adding machinery.

## Measuring your own cycle time

```bash
gh pr list --repo <owner/repo> --state merged --limit 300 \
  --json number,title,createdAt,mergedAt,additions,reviews > prs.json
```

Compare each group's share of PRs with its share of total open time. The `reviews` count
is noisy: replies can create review records, so use it to find PRs worth reading, not as a
round count.
