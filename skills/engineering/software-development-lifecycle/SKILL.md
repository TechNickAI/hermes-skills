---
name: software-development-lifecycle
description: >
  Use when changing a repo (code, config or docs) or fixing an outage or hotfix. Carries a
  change from request to verified deploy, matches planning, review and testing effort to
  what it could break, and stops review rounds that are not converging.
version: 1.0.0
license: MIT
metadata:
  hermes:
    requires:
      - git
      - "gh CLI, authenticated"
    tags: [software-development, planning, code-review, testing, delivery]
    related_skills:
      [
        address-pr-comments,
        multi-review,
        coding-agents,
        delegation-handoff,
        upgrade-a-live-service-safely,
      ]
    # referenced but not shipped here: github-pr-workflow (bundled with Hermes)
---

# Software Development Lifecycle

You own a change from the request until it is working where it is supposed to run, using
the least process that still gets it right.

Two failures shape this skill. **Effort lands in the wrong place:** a docs change goes
many review rounds while a risky one merges on a glance. **Finished work sits:** the code
is done and reviewed, and nobody merges, deploys or checks it. So pick the depth from the
risk, then finish.

This file is the whole procedure. Load a reference only when its trigger in the last
section fires.

## 1. Know what you were authorized to do

- **The request sets where you stop.** "Look into it", "plan it", "open a PR" and "ship
  it" are four different stopping points. Investigating is not permission to change code.
  For "look into it" or "plan it", do steps 1 and 2 of section 3, report what you found,
  and stop there.
- **Repo rules outrank this skill.** Read `AGENTS.md`, `CLAUDE.md`, `CONTRIBUTING.md` and
  any review rules before the first edit. They decide test commands, branch names, who
  merges and how deploys happen.
- **Merging and deploying are separate permissions.** Merge when the owner asked for the
  change to ship or has given standing permission in this repo, and the repo's rules allow
  it. Otherwise stop at a ready PR and say it is waiting on them. The same goes for
  deploying.
- **Ask only for decisions that are the owner's:** spending, security or access changes,
  deleting data, new infrastructure, or product behavior they did not specify. Ask one
  closed question and keep working on everything it does not block. Pick routine technical
  depth yourself.

## 2. Pick a lane

Choose from **what happens if this is wrong and how hard it is to undo**. Size and urgency
do not pick the lane. Say the lane in one sentence once you have seen the code it touches,
before you edit.

| Lane                   | What belongs here                                                                                                                                                    | What you do                                                                                                                                             | Review rounds |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------- |
| **Quick**              | Undone by a simple revert, and cannot change runtime behavior that matters: comments, plain docs, test-only changes, log text                                        | Build, check it yourself, PR                                                                                                                            | 2             |
| **Balanced** (default) | Ordinary code: a feature, service, job, page, schema addition, dependency upgrade                                                                                    | Intent in the PR body, self-review, one independent review aimed at the riskiest question                                                               | 3             |
| **Deep**               | Moves money, touches auth, secrets or personal data, deletes or migrates data, disarms a safety check, cannot be undone, or you cannot say what would prove it wrong | Written plan before building, self-review, several reviewers with different questions, every guard proven by breaking it, checked live after the deploy | 5             |

- Prompts, agent instructions and specs that others build from take the lane of whatever
  they control. They are not "just docs".
- Raise the lane if the work turns out riskier. Do not lower it midway.
- **Then read the clock.** The lane sets the minimum; the owner's urgency sets how much
  you add on top. Say how much review you plan ("one review pass, then merge") so they can
  correct it, and keep working; do not end a turn to wait for that. Give a time only if
  you have comparable runs to base it on, and never how long a person would take.
- **"Hotfix", "it's down", "emergency"** changes the order of the work, not the amount.
  Load `references/hotfix.md` now and follow it in place of sections 3 to 6 until the fix
  is live. The lane still sets how much review and testing follows.

## 3. Start

1. **Check it is not already done.** Fetch the default branch. Search open and merged PRs
   and issues by symptom and by the file you will edit, not only by name; another fix may
   use different words. If someone is on it, coordinate instead of duplicating.
2. **Reproduce the problem or measure the cause** before designing the fix. If you are
   building an older proposal, re-check it against current code: part of it may have
   shipped.
3. **Use a fresh branch from the current default branch,** following the repo's setup.
   Give the task its own clone or worktree if anyone else might use the checkout or it has
   changes that are not yours. Never work in another agent's checkout or in the running
   production tree.
4. **Plan the split now.** Over about 500 added non-test lines, or two concerns where one
   depends on the other, plan layers before writing code (`references/stacked-prs.md`).
5. **Limit the reading.** Once you are cleared to change code, read the functions you will
   change, their callers, and one test to copy. After roughly 10 minutes or 15 reads with
   no edit, write the first slice.

## 4. Build

- **Simplest design that is correct at today's scale.** Copy the pattern the repo already
  uses. Deleting a fragile mechanism beats guarding it. If the replacement is twice the
  size of what it replaces, cut before review.
- **Evidence before hardening.** Before adding a guard, retry, cache, fallback or alert,
  count how often that failure has really happened. If it never has, or needs two
  independent failures at once, leave it out. The exception is harm you cannot undo: one
  lost payment or leaked record is reason enough.
- **Fix the cause where it lives,** not with a workaround in the caller. If the real fix
  is much larger, ship the small one and start the real one straight after.
- **Add nothing nobody asked for.** No unrequested limits, off switches, "shadow mode" or
  extra notifications. If you think one is needed, say so before building it.
- **Fail loudly.** A failed read must not turn into a zero, an empty list or "off" that
  the program happily acts on.
- **Tests exercise the real code path** and fail without your change. For a bug, write the
  failing test first.

## 5. Before the first push

1. **Run the tests that own the changed code, and read the result line.** "No tests ran"
   is a failure when code changed. So is trusting a pipeline that ends in `tail` or
   `grep`: the exit code you see is the filter's. For plain docs, run the repo's doc or
   lint check if it has one.
2. **Commit only your own paths,** and let the hooks run. A hook can reject the commit,
   rewrite files, or both, so check that the commit command succeeded, that
   `git show --stat HEAD` is your change, and that `git status --short` is clean. Never
   use `--no-verify`.
3. **Read your whole diff** against the base branch, including `git diff --stat`. Every
   file in it should be one you meant to change. On Balanced and Deep, work through
   `references/self-review.md`.
4. **Get the independent review** the lane calls for. Load `multi-review` or
   `coding-agents` if you have them. Without them, use a fresh subagent that sees the diff
   and the acceptance criteria but not your reasoning. If you have no way to get one, say
   so in the PR instead of implying it happened. Give each reviewer a **different
   question** and the context it cannot see: the owner's words, decisions already made,
   approaches already rejected.
5. **On Deep, break each guard on purpose** and watch its test go red
   (`references/proving-tests.md`).
6. **Fetch again, and search merged and open PRs again for the same fix.** If the default
   branch moved in files you rely on, read what landed, then merge or rebase.
7. **If anything changed since step 1, rerun the tests** and commit before you push.

## 6. Pull request and review

Say in the PR what changes for a user, why, the lane, what you ran, and what you did not
check. Then, on every PR, load `address-pr-comments` if you have it; it decides each
comment. The rules that matter most:

- **You classify findings; the reviewer's label does not.** Fix real defects a person
  could hit in normal use. Decline an implausible edge case when its fix adds complexity,
  with one line saying why it cannot happen.
- **One push per round.** Wait for CI and every reviewer on the current commit, fix it
  all, push once. Each push restarts every reviewer.
- **Fix the whole class.** Look for the same mistake in the rest of your change.
- **A finding about code you added for the last finding means that fix was wrong.** Take
  it out rather than guarding it.
- **When the budget runs out, or the same kind of bug shows up two rounds running, stop
  patching.** Split the change, question the premise, or ask the owner one closed question
  (`references/planning-and-budgets.md`). Running out of rounds never makes an open defect
  acceptable.

**Ready to merge** means, on the current commit: CI is green, every configured reviewer
has finished, no serious finding is open, no person's requested change is unanswered, and
it still merges cleanly. If you may merge, do it in this run, pinned to the commit that
was reviewed:

```bash
gh pr merge <n> --repo <owner/repo> --squash --match-head-commit <full-sha>
gh pr view <n> --repo <owner/repo> --json state,mergeCommit
```

Use the merge method the repo allows. Never bypass a required check on your own say-so.

## 7. While you wait

Do the next independent piece of work instead of polling. Tell the owner about results,
decisions you need and real risks, not about each review round. When you do report a wait,
name the exact thing outstanding: "CI is green; the review bot has not read the newest
commit yet", not "waiting on review".

## 8. Deploy, verify, report

- **Merged is not deployed, and deployed is not working.** Use the repo's own deploy path.
  If there isn't one you know, say so; do not copy files or restart services by hand.
- **Check the thing the change was for.** Confirm the running version contains your
  commit, then look at the behavior itself. Deep always gets this; other lanes get it
  whenever CI cannot show it, such as rendering, routing or configuration
  (`references/deploy-and-verify.md`).
- **If it made things worse,** go back to the last good version first, diagnose second.
- **Report where it landed:** written, pushed, merged, deployed or verified. Use only the
  word you have proof for. Include the PR, what you ran, what you declined, and what
  remains unchecked.

## 9. Before you end the turn

Account for everything you touched. In each workspace:

```bash
git status --short
git log --oneline @{u}..     # not on the upstream branch; an error means no upstream is set
```

A branch can track the default branch without being pushed, so confirm with
`git ls-remote origin <branch>`. Each piece is merged, or is an open PR with its blocker
named, or is reported as unfinished. Push work in progress as a draft PR if you are
allowed to push; never leave work you described as done sitting on one disk. After a
context reset, reload this skill before the next commit or reply.

## Load when

| Trigger                                                                          | Reference                            |
| -------------------------------------------------------------------------------- | ------------------------------------ |
| Owner says hotfix, emergency, it's down, or merge now and review after           | `references/hotfix.md`               |
| Deep plan; best fix for a production problem; round 2 or later; repeated finding | `references/planning-and-budgets.md` |
| Before a first push on Balanced or Deep                                          | `references/self-review.md`          |
| Adding a guard, or proving a test catches its removal                            | `references/proving-tests.md`        |
| Over ~500 added lines, or dependent concerns                                     | `references/stacked-prs.md`          |
| A test fails that your change may not have caused; flaky or overloaded CI        | `references/red-ci-and-flakes.md`    |
| Rebase trouble, hook-rejected commit, foreign files, lost work                   | `references/git-recovery.md`         |
| Handing coding to a subagent, or taking over its draft                           | `references/delegated-work.md`       |
| Removing a feature, service, setting or code path                                | `references/retiring-code.md`        |
| Background jobs, caches, long-running loops, dedupe, saved state                 | `references/design-pitfalls.md`      |
| Deploying, or proving a fix worked in production                                 | `references/deploy-and-verify.md`    |

## Common mistakes

1. Choosing the lane by diff size. Small changes break big things.
2. Running a stage so you can say you ran it. If it cannot change your mind, skip it.
3. Treating a reviewer's silence, a skipped check or a crashed review as approval.
4. Reporting "done" at merge.
5. Leaving a clean PR for someone else to notice.
