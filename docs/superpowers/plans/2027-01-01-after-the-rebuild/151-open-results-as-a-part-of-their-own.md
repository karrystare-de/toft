# 151: Open results as a part of their own

**What to build:** Everything about a result that stays open moves into `src/toft/dispatch/_cursors.py`: keeping it, its next rows, its close, its idle time, and that its run ends exactly once, whether main or a worker holds it. `Cursors` is given the history, the calls in progress and a
way to ask for the executor; the Dispatcher's seven public methods pass on to it.

**Blocked by:** 149 Calls in progress as a part of their own

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (`_CursorRun`, `_Cursors`, 1644-1671, 2011-2228, 2398-2411, part of `close`), new `_cursors.py`, `dispatch/README.md`; tests: new `tests/unit/dispatch/test_cursors.py`, `test_execution.py:224` and `test_held_cursor.py:155` (the names they patch).

**Risk:** high: it is where Ctrl-C, threads, the garbage collector and history meet. Two commits at least: the move, then the edits. A fresh reviewer, told only this ticket, reads it before the merge.

**Changed lines (estimate):** about 150 edited, 305 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: `tests/unit/dispatch`, `tests/unit/runtimes`, `tests/unit/console/test_cursors.py`, `tests/unit/api`, `tests/unit/cli/test_fetch.py` and the tests of query, db and dataset are green, with the label `macos`; the workflow `Databases` too.
- [x] A press of Ctrl-C at any step of `next_batch` and `close_cursor` leaves the result open or ended, never in between (`test_interrupted.py:199`); the count of steps is in the pull request, no fewer than before.
- [x] `release` takes no lock and does nothing but queue, so the garbage collector may call it at any moment: a test calls it while another thread holds the lock.
- [x] Two threads that close one result: its run ends once. A result whose close fails ends its run as failed, and is gone.
- [x] `_close_open`, `_cursor_step` and `_executor_step` keep their marks; each taken off on purpose, a test fails (say which).
- [x] `tests/unit/runtimes/test_cursors.py`, which reaches for `d._executor`, is not edited.
- [x] `History.end` looks up the operation's `history_keys` and `result_names` itself, as `take` does; nobody hands it either. A test: a name that a
      result says, and that holds a secret's letters, is kept as it is for a call at another level and for a result that was open, as for any other.
- [x] The pull request has the label `macos` from its first commit.
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- From 147's review: `History.take` finds an operation's `history_keys` and `result_names` by its name, but `History.end` is handed them, and the line
  that looks them up stands twice (`History._imported`, `Dispatcher.finish_job`). Two callers leave out the names: `_recorded_here` and `_step`. So a
  table name that holds a secret's letters stays in history for a call here, and is redacted for the same call at another level and for a result that was
  open. It was so before 147 too. Have `end` look both up by `result.operation`. What history keeps changes with it, so it is a commit of its own, with
  the test that the criterion names.
- `Cursors` stands in `_cursors.py`; what a call gives as its result, which a step makes as a call does, stands in `_results.py`, as `_cursors.py` can't import
  the Dispatcher. A `Frame` writes the end of its own run (`write_end`, `write_cancelled`), for a call and for a step alike. The Dispatcher is 1,750 lines now.
- Who ends a run is who took the cursor out of the open ones, and nobody else. So a batch that `interrupt` stopped after another thread had closed its cursor
  writes no second end, as it did before: `cancelled`, over the first one.
- `Cursors` has a lock of its own, as it had before, and an RLock now: with a plain one a `__del__` that came in the middle of a look and used the session
  hung for good. For a while it had the Dispatcher's, as the other parts do. The review showed what that costs: a session asks both of its Dispatchers
  for a cursor, and one holds its lock while a handler starts, so a start of 3 s at personal held up each batch and call of the tenant's for 3 s.
  The Dispatcher's comes first, then this one, never the other way round. `release` takes none, as before.
- `Session.close_released` and `Session._cursor_step` count who uses a Dispatcher. A press between the count and the `try` that ends it left one too many, and
  an environment that the session left was never closed. They finish now what they count, and what they call a press stops at once as before.
- Found on the way: a press just after a source in main had opened left it open with nobody to close it, until the session ended. The cursor is known from the
  first step after that, and a call that Ctrl-C stops lets go of it (`Cursors.let_go`).
- Seen and left, as it was before: where a press stops the close of a dropped cursor as a Dispatcher closes, the others are let go of, and their runs have no
  end. A session is not touched by it: it closes its cursors first, in a call of its own, and the Dispatcher then those that a press left.
- For 174: `_release_idle` queues what was unused too long, and `_close_released` closes it, at a safe point only. `HeldCursor.idle_reason` says why.
