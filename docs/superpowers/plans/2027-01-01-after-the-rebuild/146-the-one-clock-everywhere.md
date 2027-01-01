# 146: The one clock everywhere

**What to build:** The other 45 places that read `datetime.now` themselves ask `toft.core.ages.now()`, in the console, the managing modules and seven plugins.
Then ruff refuses a new one (rule `TID251`), so that a test that sets the clock has set it for everything.

**Blocked by:** 144 One clock

**Status:** ready-for-agent

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** console: `backs.py`, `columns.py`, `doctors.py`, `server.py`, `sizes.py`, `starts.py`, `screens/library.py`, `screens/undoing.py`; `capture/drawn.py`; `runs/` `logs.py`, `presets.py`, `reading.py`;
`runtimes/` `doctor.py`, `ensure.py`, `maintenance.py`; `storage/` `context.py`, `envhandlers.py`, `reading.py`, `trash.py`; `session.py:1543`; plugins dataset (5), db, files (3), pipeline (5), query (2),
schedule `zones.py` (2), toolkit; `pyproject.toml`; `AGENTS.md` (the ruff rules, and one sentence); tests: `tests/unit/console/test_answers.py` (9 patches).

**Risk:** low, but wide. Something may compare a row's time with a file's own or with one that an id says (`runs/reading.py:169`, `work/moved.py:145`, two `tally.py`): these mix two clocks in a test that
sets one. They do so today; do not hide it, say which.

**Changed lines (estimate):** about 330 (170 in the product). A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [ ] No visible change: every suite is green. The console's `answers.json` is not changed.
- [ ] `ruff check` refuses `datetime.now`, by any name it is imported as, in `src` and `plugins/*/src`. Two places may: `ages.py`, and `testing.server_certificate`, as TLS looks at the real day.
- [ ] It also refuses `ages.use_clock` outside `testing.py`: only a test puts another clock in the place of the computer's.
- [ ] A name filled from a time without a zone (`db/params.py:178`, `capture/drawn.py:359`) is filled with the same text as before.
- [ ] `test_answers.py` sets one clock where it patched up to five.
- [ ] A test sets the clock a year on and asks the console and the CLI for the day, a run's age, what the trash still holds and what an undo may still take back: all four go by it.
- [ ] "But for the places that ticket 146 lists" is gone from `core/README.md` and from `clock_at` in `testing.py`.
- [ ] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [ ] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments
