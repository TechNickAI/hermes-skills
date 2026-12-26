# Splitting big changes into stacked PRs

_Load when a change will pass about 500 added non-test lines, or has two concerns where
one depends on the other._

A stack is a chain of small PRs, each based on the one below. Reviewers see one idea at a
time and you do not wait for each merge before starting the next. Unrelated work gets
separate PRs, not a stack. A single idea under about 500 lines stays one PR.

## Plan the layers first

- Things others depend on go at the bottom: types, schema, shared helpers. Callers go
  above, then the interface and docs.
- Aim for 200 to 500 added lines per layer. If you cannot describe a layer in one
  sentence, split it.
- Each layer passes its tests **without the ones above it**. Check out each one and run
  them.
- Connect new code to its caller in the same layer where you can. Otherwise say in the PR
  which layer uses it, or a reviewer will rightly call it dead code.
- Write down what passes between layers: file shape, field names, who produces each input.

## With plain git

```bash
git fetch origin
git switch -c topic/schema origin/main
# commit layer 1, then:
git switch -c topic/logic
# commit layer 2, then:
git push -u origin topic/schema topic/logic
gh pr create --base main --head topic/schema --title "..." --body-file schema.md
gh pr create --base topic/schema --head topic/logic --title "..." --body-file logic.md
```

Some CI and review bots only run on PRs into the default branch. Check that the upper PR
really got its checks; "no checks" is not a pass.

GitHub's `gh stack` extension automates the restacking. It is worth using if the repo has
stacked PRs enabled. Read `gh stack --help` for the installed version first, and always
name the base branch, because it may otherwise pick up whichever branch the clone was on.

## Changing and merging

- Fix a finding in the layer that owns the code, then rebase the layers above.
- Collect findings across the whole stack and push once.
- **Merge from the bottom up.** Do not delete a merged branch until the PR above it points
  at the default branch.
- After a squash merge, the next layer still holds the old copies of those commits. Move
  only its own commits:

```bash
git fetch origin
git rebase --onto origin/main <old-tip-of-merged-layer> topic/logic
git log --oneline origin/main..topic/logic     # only this layer's commits
git push --force-with-lease origin topic/logic
gh pr edit <n> --repo <owner/repo> --base main
```

- The rebased layer is a new commit, so CI and review on the old one do not carry over.
- Building on someone else's open PR: use their remote branch, check whether it moved
  before each push, and never rewrite it.

## A pipeline is not done until it runs end to end

If the layers form one pipeline, run the whole chain on realistic data after the last
merge, in its dry-run mode if it has one. Each layer's CI only proves its own examples.
Look for an input nothing produces, a field one side treats as optional, and a result
category that is always empty.
