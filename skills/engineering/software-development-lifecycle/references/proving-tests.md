# Proving a test catches the bug

_Load on Deep, or whenever you add a guard, a limit or a fallback._

A passing test says little until you have seen it fail for the right reason. Break the
code on purpose, watch the test go red, and put the code back.

## Two proofs

1. **The test fails on the old code.** Put the base version of the changed source files
   under your new tests. If they pass, they do not cover your change.
2. **Each guard's test fails without that guard.** Change the guard to the buggy behavior,
   one guard at a time.

## Do it without losing your work

Commit first, then work in a throwaway clone of that commit. That makes every mistake
free.

```bash
work=$(mktemp -d) && git clone --quiet --no-hardlinks . "$work/repo" && cd "$work/repo" \
  || echo "STOP: still in the original checkout"
# set up dependencies the way the repo does, then run the test: it must pass here first
```

Make the break with a script that stops if it matched nothing:

```python
import pathlib, sys
path, old, new = pathlib.Path(sys.argv[1]), sys.argv[2], sys.argv[3]
source = path.read_text()
assert source.count(old) == 1, f"expected one match, found {source.count(old)}"
path.write_text(source.replace(old, new))
```

Run the test, read the failure, then restore with `git checkout -- <file>`. That command
is safe **only in the throwaway clone**. In your working clone it deletes uncommitted
work. For the same reason, do not use `git stash` here: it hides your new tests along with
the fix.

## Read the result

- **Red on the assertion you wrote:** proven.
- **Red from a crash, a missing import or a setup error:** proves nothing. Break the
  behavior, not the syntax.
- **"No tests ran":** proves nothing. Check the path and the filter.
- **Green:** find out why before calling the test bad.
  - The edit did not apply, or changed a similar line elsewhere.
  - The example is one where right and wrong code agree. Add one that tells them apart.
  - An earlier check already rejects the example. Build one that reaches your guard.
  - A second guard does the same job. Break both together. If both are redundant, keep
    one.
  - The guarded case cannot happen. Delete the guard.
  - The error was caught and logged. Record the calls and assert on the record.

Break the place the guard is **called** as well as the guard itself. A helper with perfect
unit tests is useless if nothing calls it.

Avoid committed tests that assert on elapsed time; they fail on busy machines. Measure
speed once and put the number in the PR.
