# 147: Run history as a part of its own

**What to build:** How a run is written moves into `src/toft/dispatch/_history.py`: `History` with `begin`, `end`, `cancel` and `take` (a run that a
runtime ran). It knows that a store may fail or be busy, tries an end twice, and gives a warning in place of an error; the Dispatcher says when,
at the same places as now.

**Blocked by:** 144 One clock, 145 The Dispatcher's registry

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (the run store's classes and `runs_told`, 1004-1043, 1164-1175, 1203-1210, 1365-1402, 1794-1999, 2574-2689), new `_history.py`, `dispatch/README.md`; tests: new `tests/unit/dispatch/test_history.py`,
`tests/unit/cli/test_cli.py:590` and `tests/unit/vault/test_overview.py:255` (the names they patch), `tests/unit/runs/test_rerun.py:74`.

**Risk:** middle. The order in `_dispatch` is the contract: began, the outcome, began there (a store that exists only once the call is over), a handed-on cursor, the end, what was left for the end. So `History` is an
object that is called at these places, no `with` block around them (map.md, "Designed twice").

**Changed lines (estimate):** about 140 edited, 350 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: `tests/unit/dispatch`, `tests/unit/runs`, `tests/unit/runtimes`, `tests/unit/tenants` and `tests/unit/session` are green on Linux, Windows and macOS (label `macos`).
- [x] No method of `Dispatcher` calls the run store itself. `RunStore`, `RunStart`, `NullRunStore`, `Opener` and `runs_told` are imported from where they were.
- [x] `test_rerun.py` presses Ctrl-C in the new file too. The pull request says how many steps it and `test_interrupted.py` tried before and after: no fewer.
- [x] Each method that had `finishes` or `unbroken` has it still; taken off on purpose, a test fails (say which).
- [x] With a store that fails at each of its methods in turn, the call stands and says `RUN_NOT_RECORDED`, as before; a secret that a child met is in no text that `History` hands to the store.
- [x] `test_history.py` drives `History` with a store in memory, without a Dispatcher.
- [x] The pull request has the label `macos` from its first commit.
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- `History` has three things more than the ticket names, as the Dispatcher asked the store for them too: `kept_open` (the store is open once for a
  call), `drop_param` (a day that a plan had filled in) and `max_log_bytes`.
- It keeps nothing of its own, so it has no lock. `cancel` is handed the function that gives the log, not the log: one that can't be read would hide the
  Ctrl-C.
- `begin`, `end` and `cancel` hold no press themselves: the docstring says so. Who calls them is inside what `finishes`, but for `finish_job`, which may
  be done again.
- `_finished` and `_cancelled` stay in the Dispatcher: they take what `History` needs from the call in progress, and note whether its end was kept. So
  `test_cli.py:590` and `test_overview.py:255` patch what they did and are not edited.
- `test_interrupted.py` names no file for the steps it tries but for a planned call, and that one names five methods that stay. Its other tests press in
  the new file by themselves. `test_rerun.py` names the files: `_history` is among them, but its steps begin once a run's end
  is written, and that file has none after it.
- Each place was broken on purpose in a copy. Twelve were missed by the tests near them: `finishes` on `_close_open`,
  `unbroken` in `_after_end`, that what is left for the end comes after it, the names that a result says, whether an end or a cancel was kept, a day that is
  dropped though history has no such run, and the parent, tenant, session, opener and level of a run that a runtime ran. Each has a test now.
- For 149 and 151: `_level_of` is `run_level` now, and stands in `_history.py` (`profiles.py` has another `level_of`). `take` is told the `level` of a
  finished job, by its name. `tests/unit/dispatch/conftest.py` has `op()`, which makes a handler by its name, and a `RecordingStore` that fails as its
  `fails` says; `WholeStore` is one with `kept_open` and `param_dropped`.
