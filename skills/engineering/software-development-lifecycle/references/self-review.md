# Self-review before the first push

_Load on Balanced and Deep, after tests pass and before any reviewer sees the change._

Passing tests mean the checks found nothing they know how to look for. Commit first:
`git diff <base>...HEAD` leaves out anything uncommitted. Then read that diff with these
questions. For each finding, name the file and line and what would break. If you cannot
say what breaks, it is a preference.

## Did I add something nobody asked for?

- Can I point to the request, or to a measurement, behind every new limit, filter and
  threshold?
- Did I turn an offhand remark into a requirement?
- Did I ship it disabled, as a trial or in "shadow mode" when the owner asked for it to
  work?
- Did I add an off switch to my own safety check?
- Does it send people a message when nothing happened that they can act on?
- When asked to remove something, did I delete it, or only turn it off?
- Did I bring something back because a test failed? The test may be what is out of date.

## Will it fail loudly?

- For each read, call and parse: when it fails, does the program notice, and does the next
  decision get more careful or less?
- Does a missing setting silently mean "off"?
- Does something unreadable get treated as absent?
- Does "could not tell" become "no"?
- Does a command report success when it failed? Is anything reading its output anyway?
- Can a list be cut off at a page limit and still be used as if complete?
- Would the monitor look the same if its data source disappeared?
- Can cleanup code hide the original error?

## Does it work?

- **Is it connected?** Follow the calls from a real entry point to the new code. A
  definition and a test are not a caller.
- **Did every caller get the change?** Search for each changed signature, renamed symbol,
  literal and return value, tests and docs included.
- **Does a second path skip something?** If you went around a wrapper, list what else that
  wrapper did: logging, metrics, permission checks, retries.
- **Can the new condition ever be true?** Work out the largest value the input can reach
  and compare it with the threshold.
- **Is there another copy of this rule** that still has the old behavior?
- **Does the test run the real code,** or check a stub, a comment or the source text?
- **Did my manual check only pass because of something I set up by hand?** Try a clean
  directory and an empty input.
- **Do dates in fixtures expire?**
- **Can the test suite write to real data?** Redirect those paths before the first run.
- **Does saved data still load** in the previous version, if this gets rolled back? Will
  old and new versions run side by side during the deploy?
- **Do repeated calls to an outside service** use its batch endpoint, back off on errors
  and have a limit?
- **Can anything grow forever:** a cache, a queue, a list on a long-lived object?
- **Are secrets or personal data** in the diff, logs, fixtures or PR text?

## Is every claim in the PR true?

- Regenerate each number the way the code will really run.
- Check that comments, docs and the PR body describe the final version.
- Name skipped tests, and which run covers them.
