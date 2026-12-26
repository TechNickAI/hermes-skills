# Deploying, and proving it worked

_Load when you deploy, or when you say a fix works in production._

For upgrading or rebuilding a service people are using, load
`upgrade-a-live-service-safely`.

## Before the merge

- Know the deploy path, whether merging triggers it, and who is allowed to run it.
- Know how to undo it. If data or saved formats change, "revert the commit" may not be
  enough.
- **If the change promises to move a number, record the number now,** using a script you
  can run again. You cannot collect a "before" afterwards.
- Get the check ready during CI. An old checking script can pass while testing the old
  behavior, so read it against the new one.

## After the deploy: three separate facts

1. **The right version is there.** On the target, the deployed commit contains yours:
   `git merge-base --is-ancestor <your-merge-commit> <deployed-commit>`. If the target is
   not a git checkout, use its version endpoint or build label.
2. **The running process is using it.** The service started after the deploy. New files on
   disk do not change a process that is already running.
3. **The behavior changed.** Do the thing that used to fail, on the real path, and look at
   the result a user would see. Do not trigger real payments, messages or deletions to
   test; use the safe mode, or wait for a natural event and say you are waiting.

## Evidence that misleads

- **A quiet period.** If the bug came in bursts, zero errors in an hour may mean nothing
  triggered it. Count what should have triggered it, and show it no longer fails.
- **Errors from the old process.** Filter to after the restart.
- **A healthy status page.** It shows the service is up, not that your change works.
- **A before-and-after with different traffic.** Compare equal windows, and say how long
  they are.

## If it goes wrong

Return to the last good version, confirm the symptom is gone, tell the owner, then
diagnose. If a deploy fails for a reason unrelated to your change, the old version is
probably still running. Say that plainly, and do not keep retrying.

## Reporting

- **merged:** on the default branch; not running yet
- **deployed:** version and process confirmed; behavior not checked
- **verified:** you saw the behavior, and you say what you saw

If you skipped the live check, say so: "Merged and deployed. I have not checked it live."
