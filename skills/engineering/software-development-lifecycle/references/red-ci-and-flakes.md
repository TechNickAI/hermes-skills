# Red CI, flaky tests and overloaded machines

_Load when a test fails that your change may not have caused._

## Find out whose failure it is

1. Read the actual error, not only the test name. If one error repeats across many tests,
   it is probably yours.
2. Run the test on your branch and on a clean copy of the current default branch, three
   times each.

| Your branch      | Default branch   | Meaning                                                           |
| ---------------- | ---------------- | ----------------------------------------------------------------- |
| Fails            | Passes           | Yours. Treat the failure as evidence, not a fixture to update     |
| Fails            | Fails            | The default branch is broken. See below                           |
| Passes sometimes | Passes sometimes | Flaky. See below                                                  |
| Passes           | Passes           | Difference in the CI environment, load, order, or merge with base |

CI usually tests your branch **merged with** the default branch. If only CI fails, merge
the default branch in locally and try again.

## The default branch is broken

It blocks everyone, so do not walk past it.

- Search open issues for the test's full name. If someone is on it, add any new evidence
  and link it from your PR.
- If not, open an issue with the first failing commit and the error, say you are on it,
  and fix it if that is within what you were asked to do. Otherwise tell the owner.
- If one merge caused it, reverting is usually the fastest repair. Reverting someone
  else's work needs their agreement or the repo's rule.
- Put `Fixes #<n>` in the PR, then check the default branch really went green.

## A flaky test

Rerunning until it passes hides the problem and makes every push a lottery. One rerun to
confirm it is flaky is fine.

- Fix it if the cause is quick to find: timing, shared state, test order, a real clock.
- Otherwise follow the repo's policy. If there is none, propose removing or quarantining
  it in **its own PR**, recording the failure, the coverage lost, and what should replace
  it.
- Do not remove the only test of a money, security or data-loss path to get a merge
  through. Fix that one, or ask.
- Never edit an unrelated test inside your feature PR.

## An overloaded machine

Different unrelated tests timing out on each run, crashed workers, or thousands passing
beside a worker error usually means load. Check the machine's load, run with fewer
workers, and do not run two large suites at once. Get the names of the failed tests before
you call it load.

## Reading results honestly

- Save the full log and the test command's own exit code. A wrapper, `tail` or `grep`
  reports its own.
- A skipped test is not a passed test. Database tests often skip quietly when no database
  is set.
- A PR with merge conflicts may get no CI at all. "No checks" is not slow CI.
- Do not edit files while a pre-push hook is testing them.
- When you wait on another process, wait on its process ID. A loop on `pgrep -f <pattern>`
  can match its own command line and wait forever.
