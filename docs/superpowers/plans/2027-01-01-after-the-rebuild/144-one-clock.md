# 144: One clock

**What to build:** One place that says what time it is: `now()` in `toft.core.ages`, with `use_clock(clock)` to put another in its place, as
`toft.notebook.machine` does for the machine. Every function that is a module's own clock today asks it, and `toft.testing.clock_at(...)`
gives a test one clock for all of toft: still, and moved by hand.

**Blocked by:** nothing

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/core/ages.py` (its own line 38 too), `core/tenant.py` (285, 466), `core/README.md`; `dispatch/dispatcher.py` (`_now`), `planner.py` (`_local_now`),
`_ticketrun.py` (200), `http/connection.py` (78); the one-line clocks in `artifacts/catalog.py`, `sessions/catalog.py`, `storage/catalog.py`, `runs/catalog.py`,
`runtimes/common.py`, `vault/profiles.py`; `clock.py` of work, docs, day, inbox, schedule; `lookups/catalog.py`, `backup/base.py`; `src/toft/testing.py`;
tests: `tests/unit/core/test_ages.py`, the `clock` fixtures of day, inbox, schedule and work, `plugins/docs/tests/start_kit.py`.

**Risk:** low. A module that takes `now` by name at import (`from ... import now`) keeps working, as what varies is inside the function. Watch one
thing: `datetime.now().astimezone()` in `work/clock.py` and `planner.py` becomes `now().astimezone()`; both give the same moment in the hour that comes twice in autumn.

**Changed lines (estimate):** about 260. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: every suite is green. No test's expected value was loosened; the tests edited beside the named ones are in the comments.
- [x] `ages.now()` is in UTC and has its zone. `use_clock` gives the clock it replaced; `clock_at` puts that back when its block fails too.
- [x] A test through `inline_session` sets one clock and finds its day in a run's start, a task's row, a document's row and a session's row, from a thread of its own as well.
- [x] The fixtures of day, inbox, schedule and work patch no module's `now` any more. Those that only some tests patch still work as they are.
- [x] `new_id`, `time.monotonic`, file times and worker processes stay on the real clock, and `core/README.md` says so in one sentence.
- [x] A day of a call is still the call's own (`HandlerContext.called_at`): a job planned before midnight keeps its day (`tests/unit/dispatch/test_planned_in_main.py`).
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- **The first criterion was reworded after the review.** It said "no test but those named above was edited", which can't hold beside the fourth. With the product's change
  alone (`82c489af0`, CI green on `43df56623`) no test was edited. Once the four fixtures set the one clock, artifacts, backups, runs and profiles follow it too, and these
  tests, which stood on two clocks or need one that ticks or stands quite still, were edited by a line or a few each: `plugins/work/tests/` `test_moved.py` (2, and its helper
  `a_run`), `test_doctor.py` (3), `test_halfway.py`, `test_status.py`; `plugins/day/tests/` `test_backup.py`, `test_start.py` (2); `plugins/schedule/tests/test_halfway.py`.
  In day's `test_failures.py`, `test_week.py` and `test_week_finish.py` only the call of `clean_up` changed: it patches nothing any more.
- "Made" in `test_moved.py` comes from the id, which is on the computer's clock, so it is compared with `made_at` of that id and no more with the artifact's own time.
- toft tells a later change of an artifact by its time. A clock that stands still hides it, so inbox, schedule and work use a `TickingClock`, a millisecond later at each look.
  Ticket 191 mends the undo and may take it out.
- `artifacts/catalog.py` counts the hour of an undo by this clock as well (two lines that ticket 146 listed): its rows are written by it, and were forgotten at once.
- `plugins/docs/tests/start_kit.py` is as it was: `monkeypatch` puts its `later(monkeypatch)` back, which `use_clock` has no part in, and it works as it is.
