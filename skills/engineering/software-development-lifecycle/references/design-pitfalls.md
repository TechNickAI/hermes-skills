# Design mistakes that keep coming back

_Load when designing background jobs, caches, long-running loops, dedupe or saved state._

## Before you design

Answer these in the plan or PR: what runs, how often, and for how many items? What does
that cost at today's volume? What gets created per item (a connection, a thread, a
request)? Is there a push or batch source instead of polling? What is lost on restart?

## Loops and services

- Do not block an async loop with synchronous network, disk or database calls.
- Share one client or pool. Do not open one per item.
- Bound every queue, cache and list on a long-lived object, and decide what happens at the
  limit.
- When a dependency is down, wait and retry inside the service. Exiting just makes the
  supervisor restart it into the same outage. Report the outage when it starts, and again
  now and then while it lasts.
- Optional work must not be able to stop essential work. Run it separately, and report its
  failures separately.

## Saved state

- State that must survive a restart cannot live in memory or in a key that expires sooner
  than a slow restart takes.
- Read a fact from the place that owns it. If you must keep a copy, know how it gets
  corrected.
- Save only complete answers. Caching a failed lookup turns a blip into a lasting fault.
- Save a permanent "no" only when later data cannot change it.
- "Only accept newer values" needs a way out, or one bad future value blocks everything
  after it.
- Write a new saved format so the previous version can still run: add first, switch
  readers, remove the old form later.
- When a read, a decision and a write can overlap with someone else's edit, use a
  transaction or a conditional update.
- For several writes that belong together, record the intent first, and test a crash
  between each one.

## Jobs

- Asked for ten items and got nine: that is a failure exit, with the missing one named.
- Catch the specific temporary errors you expect. Catching everything makes a broken job
  look healthy.
- Running it twice must be safe. Test it by running it twice.
- If a result depends on something that can change while the job runs, check it again
  before using the result.

## Notifications and matching

- Remember what you already sent, across restarts, or a restart loop becomes a message
  loop.
- One failed shared read is one report, not one per item.
- Silence the specific uninformative case, not the whole field.
- Match errors by code, not by the wording of the message.
- Before adding an alert, run its condition over past data. If it fires on ordinary days,
  it will be ignored on the bad one.
- When matching by name or pattern, run it over the full real list and read every hit.
