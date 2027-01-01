# 148: The list of modules is handed in

**What to build:** Whoever makes the tenant commands, a CLI call or a console may give the modules it has, as `Session(specs=...)` and `operations(specs)` already let one. With none given it is `toft.modules.MODULES`, read as late as
now. So a test gives its own list and patches nothing.

**Blocked by:** nothing

**Status:** done

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** `src/toft/session.py` (`TenantCommands`), `cli/main.py` (607, 609, 928, 985-1006), `cli/runners.py`, `cli/complete.py`; console: `command.py`, `levels.py` (`reader`, `passing`), `server.py`, `backs.py`, `changing.py`, `screens/` `base.py`, `commands.py`, `days.py`, `fields.py`,
`projects.py`, `runs.py`, `runtimes.py`, `scratch.py`, `storage.py`, `tenants.py`, `undoing.py`; `src/toft/testing.py` (`run_cli`, `inline_commands`, `inline_session`); the conftests of cli, runs, runtimes, vault, console, day, files, pipeline and toolkit, and the tests that patch beside them.

**Risk:** low. Two lists in one process: a console whose sessions have one and whose screens have another would offer a form that no session knows. So `Console` is given one list, and hands it to both.

**Changed lines (estimate):** about 330 (130 in the product, 40 in `testing.py`, the rest tests). A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [x] No visible change: every suite is green, `toft --help` and each completion are the same text.
- [x] Nothing under `src/toft/console` names `modules.MODULES` but the place that makes the `Console`. A screen asks `asked.modules`.
- [x] `toft --version` still imports no plugin (`tests/unit/core/test_light_main.py`, `tests/unit/test_modules.py`).
- [x] A test runs a CLI command, a Tab completion and a console page on a list of its own with nothing patched, and the word of a module that is not in the list is unknown in all three.
- [x] At most 30 patches of `MODULES` are left: tests of the list itself, and of `toft.init()`. Each of them stays as it is.
- [x] `toft.init()` and the facade have no new keyword.
- [x] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [x] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments

- 2027-01-01, as built: `TenantCommands`, `main` and a command of toft's own (`doctor`, `console`, the window of `capture`) take `specs`; `Console` is made with one list, which it has no default for, and nothing at all under
  `src/toft/console` names `modules.MODULES` (`tests/unit/test_given_modules.py` looks). 23 patches are left: 19 for `toft.init()` and a README's example, 4 in tests of the list itself.
- The tests took more lines than the estimate says (about 1,010 of 1,280): a session or a command that read the patched list without saying so is now given it, each on its line. The product has 200.
