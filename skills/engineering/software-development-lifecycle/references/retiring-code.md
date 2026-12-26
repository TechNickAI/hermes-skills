# Removing a feature, service or code path

_Load when a change deletes something that used to run._

Deleting is good work, and the risk is in what still depends on it.

## Before deleting

1. **Prove nothing live uses it.** Look at saved records, queued jobs, schedules,
   configuration and outside callers, as well as code. A list of enabled features does not
   show saved work that could resume into the deleted code.
2. **Check that your search can find things.** "No log lines in 30 days" means nothing
   until the same query, pointed at something you know is busy, returns results.
3. **Search for every kind of reference:** imports, names in strings, configuration,
   schedules, dashboards, alerts, docs, test fixtures.
4. **Separate shared code.** If something live imports part of it, move that part to the
   live owner first, then delete the rest.
5. **If the replacement does not cover something the old one did, ask the owner.** Do not
   record a gap as accepted unless they accepted it.

Deleting stored data is a separate decision from deleting code. It needs the owner's yes
and a backup you have restored from.

## While deleting

- Delete the setting too. A leftover switch can turn the feature back on.
- Delete its alerts and monitors in the same change, or they will page someone about
  something that no longer exists.
- Keep any check that **refuses to start** the retired thing.
- One retired item per PR.
- Do not delete a test only because it used the old code. If it also protected behavior
  that stays, point it at the surviving code and break that code to prove the test still
  works. A test whose setup relied on the deleted feature may now check nothing.

## Order of the rollout

1. Stop new work from entering, and let queued work finish.
2. Stop and disable the service, then deploy the removal. Otherwise it restarts in a loop,
   looking for code that is gone.
3. Remove its configuration **after** the new version is confirmed running, unless the old
   version tolerates it missing.
4. Watch for leftover jobs that still name it. A brief burst can be normal; one that
   continues means a schedule still exists.

For a change that should only delete, run the same inputs through the old and new versions
and compare. Explain every difference. Two empty outputs are not a match.
