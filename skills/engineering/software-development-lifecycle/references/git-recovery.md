# Git trouble and recovery

_Load for a rejected commit, a messy rebase, unfamiliar files in a commit, or work that
seems to be gone._

Before anything risky, save a pointer: `git branch backup/<name>`. It costs nothing.

## The commit did not happen

A hook can reject the commit, rewrite your files, or both. After a rejection `git log -1`
still succeeds and shows the previous commit, so check that HEAD moved.

```bash
before=$(git rev-parse HEAD)
git add <your paths> && git commit -m "..."
[ "$(git rev-parse HEAD)" != "$before" ] && echo committed || echo "NOT committed"
git show --stat HEAD        # are these only your files?
git status --short          # did a hook leave rewritten files behind?
```

If the commit was rejected and files changed, add the same paths and commit again. Do not
use `--amend` after a rejected commit: there is no new commit, so you would rewrite the
previous one.

Chain steps with `&&`, never `;`, so a push or a reply cannot run after a failed commit.

## The push did not happen

```bash
git ls-remote origin refs/heads/<branch>   # must equal: git rev-parse HEAD
```

Check this before you open a PR, reply "fixed in <sha>", or call it pushed. "Everything
up-to-date" after a rejected commit means the fix is still only on your machine.

## Your branch conflicts with changes you already made

The earlier PR was probably squash-merged, so git is replaying commits whose content
already landed. Check by content: `git show origin/main:<file>`. Then move only the new
commits:

```bash
git rebase --onto origin/main <last-commit-already-merged> <branch>
git diff --stat origin/main...<branch>     # only your remaining work
```

## Merging the default branch into a reviewed PR

- Resolve only the listed conflicts, then search the new code from the default branch for
  callers of anything you removed or changed. A clean merge does not find those.
- For a shared list or table, keep both sides' entries.
- For a generated file, take the default branch's copy and rerun the generator. Never
  merge it by hand.
- Compare your PR's own diff before and after. Every difference should come from a
  conflict you resolved. Tell the reviewer what changed.

## Two PRs that change the same behavior

List every new field and state from each side, and check it against the other side's code,
including readers outside the conflict. Look for lines left unreachable after a `return`.
Then run both sides' tests on the merged result.

## Scripted edits that delete too much

- Require exactly one match before replacing. A replace that matches nothing fails
  silently.
- Read `git diff --stat` afterwards. An unexpected number of deletions means it went
  wrong.
- Restore one lost block from `git show origin/main:<path>`.

## Work seems to be gone

`git reflog` lists where the branch has been; `git branch rescue <sha>` brings a commit
back. Check `git stash list` too. Look at the default branch with
`git show origin/main:<path>` rather than by resetting your own checkout.

## The checkout changed under you

If you are on a branch you did not switch to, another agent is using that directory. Do
not switch, stash or reset. Make your own clone and continue there.

Force-push only your own branch, only when needed, and with
`--force-with-lease=<branch>:<sha-you-last-saw>`.
