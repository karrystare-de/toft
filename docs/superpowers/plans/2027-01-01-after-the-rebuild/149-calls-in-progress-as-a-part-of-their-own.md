# 149: Calls in progress as a part of their own

**What to build:** Who is calling, on which thread, and with which context moves into `src/toft/dispatch/_frames.py`: `Frames` with `running(module, frame)`, `now()`, `of(context)` and `context(module)`, and the marks that a handler
makes on its call (secrets, names, what is open). `HandlerContext` still asks the Dispatcher, which passes on.

**Blocked by:** 147 Run history as a part of its own

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (`_Telling`, `_Frame`, 686-691, 1048-1175, 1212-1215, 1351-1354, 1685-1707, 2504-2683), new `_frames.py`, `dispatch/README.md`; tests: new `tests/unit/dispatch/test_frames.py`, `test_interrupted.py:330`.

**Risk:** middle. `_in` puts a frame on and takes it off around everything: taken off too early, a clean-up has no call, and its secrets are not hidden. Keep it one generator, moved unchanged.

**Changed lines (estimate):** about 170 edited, 215 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: `tests/unit/dispatch` (above all `test_planned_in_main.py`, `test_may_be_job.py`, `test_as_called.py`, `test_run_history.py`), `tests/unit/session`, `tests/unit/runtimes`, `tests/unit/console` and every plugin's tests are green, with the label `macos`.
- [x] No method of `Dispatcher` reads the context variable, the list of calls or the contexts by themselves.
- [x] A context that the Dispatcher did not make is refused in all twelve places with the code it has today.
- [x] A thread that a handler started belongs to its call; one that could belong to two says whose it is or is refused; a secret that a thread nobody knows marks is taken out of every call (`test_planned_in_main.py` has these three).
- [x] `HOLDS` in `test_interrupted.py` names `_in`'s new place, and the steps that it tries are no fewer than before (both counts in the pull request).
- [x] The lock is the Dispatcher's own; `interrupted` is given in, and a call still ends by it from another thread (`tests/unit/runs/test_cancel_in_main.py`).
- [x] The pull request has the label `macos` from its first commit.
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- `Frames` has three things more than the ticket names: `refuse_forged` (a context that is not genuine), `join` (a thread that a handler started, for the one child it
  makes) and `forget_contexts` (the Dispatcher closes). `caught`, which catches a call's log, stands beside the class.
- `context` takes what makes a context as its second argument, `context(module, make)`, and does not keep it: it is the Dispatcher's own method, and a closed
  Dispatcher would stay in memory until the garbage collector comes. A test holds that it goes at once, as before.
- `waits_for` and `drop_day` stay in the Dispatcher: what they do is for `programs.py` and for the history. So ten of the twelve places that
  refuse a context are there, each as it was, and two in `Frames`.
- `Dispatcher._context` stays too, as one line: `toft.testing` and three test files call it.
- One thing is better than before. A press of Ctrl-C right after a child's call had joined another thread's call left main in that one. `join` takes it back.
- `test_rerun.py` names its files as well, so `_frames` is among them: five of its 57 steps are in `running`.
- Seen and left as it was, as main does the same; one mend for both comes right after this ticket. Two in main run a call outside what `finishes`:
  - `Dispatcher.at_home` runs in a handler's block, which a press stops. A Ctrl-C at some steps of `running` there leaves main inside the dead call: what main calls
    next is a child of that run, at that call's time, and keeps no log of its own.
  - `Dispatcher.finish_job`: a Ctrl-C at some steps of either of its two `running` leaves that job's call in the list for as long as the Dispatcher lives. Until then a
    thread in no call may be taken for the job's. And where it is the second, in the module of the job's operation, a planned call of that module whose
    handler calls toft from a plain thread is refused with `THREAD_HAS_NO_CALL`. No handler of toft's own that is planned in main (`pipeline.run`, `echo.trip`) starts a thread.
- For 151: `_CursorRun.frame` is a `Frame`. A step runs in `Frames.running(module, frame)` and `caught(frame)`, both from `_frames.py`, and its end is told with
  `frame.scrub`, `frame.log()` and `frame.telling`. It needs no `now` and no `of`.
