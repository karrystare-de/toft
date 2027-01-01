# 149: Calls in progress as a part of their own

**What to build:** Who is calling, on which thread, and with which context moves into `src/toft/dispatch/_frames.py`: `Frames` with `running(module, frame)`, `now()`, `of(context)` and `context(module)`, and the marks that a handler
makes on its call (secrets, names, what is open). `HandlerContext` still asks the Dispatcher, which passes on.

**Blocked by:** 147 Run history as a part of its own

**Status:** ready-for-agent

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (`_Telling`, `_Frame`, 686-691, 1048-1175, 1212-1215, 1351-1354, 1685-1707, 2504-2683), new `_frames.py`, `dispatch/README.md`; tests: new `tests/unit/dispatch/test_frames.py`, `test_interrupted.py:330`.

**Risk:** middle. `_in` puts a frame on and takes it off around everything: taken off too early, a clean-up has no call, and its secrets are not hidden. Keep it one generator, moved unchanged.

**Changed lines (estimate):** about 170 edited, 215 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [ ] No visible change: `tests/unit/dispatch` (above all `test_planned_in_main.py`, `test_may_be_job.py`, `test_as_called.py`, `test_run_history.py`), `tests/unit/session`, `tests/unit/runtimes`, `tests/unit/console` and every plugin's tests are green, with the label `macos`.
- [ ] No method of `Dispatcher` reads the context variable, the list of calls or the contexts by themselves.
- [ ] A context that the Dispatcher did not make is refused in all twelve places with the code it has today.
- [ ] A thread that a handler started belongs to its call; one that could belong to two says whose it is or is refused; a secret that a thread nobody knows marks is taken out of every call (`test_planned_in_main.py` has these three).
- [ ] `HOLDS` in `test_interrupted.py` names `_in`'s new place, and the steps that it tries are no fewer than before (both counts in the pull request).
- [ ] The lock is the Dispatcher's own; `interrupted` is given in, and a call still ends by it from another thread (`tests/unit/runs/test_cancel_in_main.py`).
- [ ] The pull request has the label `macos` from its first commit.
- [ ] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [ ] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments
