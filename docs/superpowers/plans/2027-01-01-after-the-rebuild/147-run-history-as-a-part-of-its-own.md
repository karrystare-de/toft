# 147: Run history as a part of its own

**What to build:** How a run is written moves into `src/toft/dispatch/_history.py`: `History` with `begin`, `end`, `cancel` and `take` (a run that a
runtime ran). It knows that a store may fail or be busy, tries an end twice, and gives a warning in place of an error; the Dispatcher says when,
at the same places as now.

**Blocked by:** 144 One clock, 145 The Dispatcher's registry

**Status:** ready-for-agent

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (the run store's classes and `runs_told`, 1004-1043, 1164-1175, 1203-1210, 1365-1402, 1794-1999, 2574-2689), new `_history.py`, `dispatch/README.md`; tests: new `tests/unit/dispatch/test_history.py`,
`tests/unit/cli/test_cli.py:590` and `tests/unit/vault/test_overview.py:255` (the names they patch), `tests/unit/runs/test_rerun.py:74`.

**Risk:** middle. The order in `_dispatch` is the contract: began, the outcome, began there (a store that exists only once the call is over), a handed-on cursor, the end, what was left for the end. So `History` is an
object that is called at these places, no `with` block around them (map.md, "Designed twice").

**Changed lines (estimate):** about 140 edited, 350 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [ ] No visible change: `tests/unit/dispatch`, `tests/unit/runs`, `tests/unit/runtimes`, `tests/unit/tenants` and `tests/unit/session` are green on Linux, Windows and macOS (label `macos`).
- [ ] No method of `Dispatcher` calls the run store itself. `RunStore`, `RunStart`, `NullRunStore`, `Opener` and `runs_told` are imported from where they were.
- [ ] `test_rerun.py` presses Ctrl-C in the new file too. The pull request says how many steps it and `test_interrupted.py` tried before and after: no fewer.
- [ ] Each method that had `finishes` or `unbroken` has it still; taken off on purpose, a test fails (say which).
- [ ] With a store that fails at each of its methods in turn, the call stands and says `RUN_NOT_RECORDED`, as before; a secret that a child met is in no text that `History` hands to the store.
- [ ] `test_history.py` drives `History` with a store in memory, without a Dispatcher.
- [ ] The pull request has the label `macos` from its first commit.
- [ ] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [ ] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments
