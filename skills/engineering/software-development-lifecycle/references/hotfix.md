# Hotfix: production first, the rest of the work after

_Load when the owner says hotfix, emergency or it's down, or tells you to merge now and
review after._

The same work gets done in a different order: **contain, fix, deploy, confirm, tell the
owner, then tests, review and the root cause.** This changes the order, not the risk lane
and not your authority. It does not let you widen the change, touch unrelated systems, or
bypass a protection the owner has not told you to bypass.

## Phase 1: stop the harm

1. **Name the target** in one line: which repo, service and environment. If that is
   unclear, or you are missing permission to contain, deploy, or merge before CI and
   review, ask for all of it in **one question now**, and keep diagnosing while you wait.
2. **Contain before you code** if harm is ongoing: pause the job, turn the feature off,
   stop the sender. Pause only the thing that is misbehaving, only by means you are
   authorized to use, then check that it stopped.
3. **Check the default branch.** The fix may already be merged and only need a deploy.
4. **Give yourself about three minutes to find the cause.** After that, make sure it is
   contained and keep digging.
5. **Pick the fastest lever that really fixes it:**
   - a configuration change through the normal tool, confirmed picked up by the service;
   - rolling back to the last good version, if a recent change caused it. Check first that
     data written since then still loads in the old version. Then revert the bad commit on
     the default branch, or the next deploy brings it back;
   - the smallest code patch that stops it.
6. **Before merging, run what takes seconds:** a syntax check, the linter on changed
   files, and the one test file that owns the code. A failure in the function you changed
   blocks the merge.
7. **Merging before CI or review needs the owner's words,** either now ("merge it", "skip
   review") or as a standing rule. "Fix it now" alone does not say that. If branch
   protection refuses, tell the owner what is blocking. Do not weaken it. Skip a slow hook
   by its name if the repo allows that, and write down each one you skipped. Never
   `--no-verify`.
8. **Deploy through the repo's own path,** and list any other commits that go out with
   yours.
9. **Confirm the symptom is gone,** not just that the deploy finished. If the fix did not
   work or made it worse, contain and roll back. Do not stack a second guess on top.
10. **Tell the owner:** live at what time, the evidence, what else went out, and that the
    follow-up work has started.

Post a short update at least every ten minutes while it is broken: what you found, what
you ruled out, what is next.

## Phase 2: finish it, same session

Keep this checklist in the PR body so it survives a context reset:

- [ ] CI is green on the merged commit
- [ ] A test that fails on the old code and passes on the new
- [ ] Every skipped check has now been run
- [ ] The lane's independent review has happened, plus the guard tests if it is Deep
- [ ] Review comments answered; real findings fixed in a follow-up PR
- [ ] The root-cause fix, if phase 1 was a patch or a rollback
- [ ] Anything paused is running again, or the owner knows it is not
- [ ] One closing message to the owner

## Merge now, review after

When the owner wants a normal change in quickly but nothing is broken, keep the narrow
patch and one regression test, merge on their word, verify it, and then work through the
review comments. Put extra cases and cleanup in a second PR.
