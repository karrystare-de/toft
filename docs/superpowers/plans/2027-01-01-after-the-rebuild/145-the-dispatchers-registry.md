# 145: The Dispatcher's registry

**What to build:** What is registered, and whether it may be, moves out of the Dispatcher into `src/toft/dispatch/_registry.py`: `Registry` with
`register`, `handler`, `operations`, `modules` and `executor_module`, and behind it every rule that a module's spec is checked by. The Dispatcher
has one and asks it; its own methods of these names stay, one line each.

**Blocked by:** nothing

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/dispatch/dispatcher.py` (540-669, 1735-1752, 2287-2317, 2707, 2801-2984), new `_registry.py`, `dispatch/README.md`; tests: new
`tests/unit/dispatch/test_registry.py`, `test_register.py:81` (the name it patches moves).

**Risk:** low: no run, no signal, no thread is in it. `_unknown` asks `CallRules` whether it is in a runtime: give it that answer, not the whole Dispatcher.

**Changed lines (estimate):** about 120 edited, 365 moved. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: `tests/unit/dispatch`, `tests/unit/session`, `tests/unit/cli`, `tests/unit/console` and every plugin's tests are green; of the old tests only `test_register.py` was edited, one line.
- [x] No method of `Dispatcher` fills or reads `_ops` or `_specs` any more.
- [x] A refused spec registers nothing, as before, and each refusal has the same code, message and hint.
- [x] The registry uses the Dispatcher's own lock, given to it. It makes none.
- [x] What others import still comes from `toft.dispatch.dispatcher` (`_operation_info` for `tests/unit/cli/test_spell.py` too).
- [x] `test_registry.py` tests it with no Dispatcher, no tenant and no run store.
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- `Registry` has two methods more than the ticket names: `spec(module)`, which refuses an unknown module, and `find(operation)`, None for an
  unknown one. `find` takes no lock, as the looks at the dict that it replaces took none: who asks may hold a catalog's.
- It is given `CallRules` itself: that says both whether this is a runtime and how an unknown operation is refused there.
- In `test_register.py` two lines changed: the one that patches, and the import of the module that it names. `test_fetch.py` has one new test.
- `CLI_COMMANDS` and `RUNTIMES_FOLDER` come from `toft.dispatch`, as before. Nobody took them from `toft.dispatch.dispatcher`, which has them no more.
- For 147, 149 and 151: `_internal` is `internal_error` now and stands in `_registry.py`, from where `dispatcher.py` imports it.
