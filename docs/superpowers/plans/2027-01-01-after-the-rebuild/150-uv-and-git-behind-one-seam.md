# 150: uv and git behind one seam

**What to build:** Storage finds and runs the computer's programs through one interface, `Programs` in `src/toft/storage/programs.py`: `find`, `run` (to its end, or until it is told to end) and `ask` (one short question). The real one is as today;
`toft.testing.FakePrograms` is the other. Hiding secrets and keeping the last lines stay in `projects.spawn`, above the seam, so they are tested with the fake too.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "The inside" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the code is toft's own. Line numbers below are those of main at `b429f4be1`.

**Files:** new `src/toft/storage/programs.py`; `storage/projects.py` (167-174, 439-497, 685-703), `looking.py` (328), `source.py` (207), `lifecycle.py` (701), `storage/README.md`; `src/toft/testing.py`; tests: new `tests/unit/storage/test_programs.py`, the fakes and patches in `tests/unit/storage`
(13 files), `tests/unit/test_reads_programs.py` (its list of who reads a program).

**Risk:** middle. `Together` must be known to `waits_for` before the program starts, as an end may come first: so `run` makes it, tells it, then starts. `find` asks `toft.core.programs.find_program`
(pull request 277), never `shutil.which`.

**Changed lines (estimate):** about 470, 200 of them tests. Over 500, leave the last test files as they are: they go on working. A moved line counts once. A mover commits the move alone first, with nothing else in it, then the
edits, so a reviewer reads the first with `git show --color-moved=dimmed-zebra`.

## Acceptance criteria

- [ ] No visible change: `tests/unit/storage`, `tests/unit/runtimes`, `tests/unit/console`, `tests/unit/sweep` and `tests/e2e` are green with the label `macos`, and the workflow `uv` is green too (the real uv and git).
- [ ] In storage nothing else calls `find_program` or `subprocess.run`. Workers stay as they are (`procs.start`), and so does the start of VS Code (`core/jupyter.launch`); `find("code")` asks `core/jupyter.find_code`.
- [ ] No test in `tests/unit/storage` patches `spawn`, `find_uv`, `find_git`, `find_code` or `git_output`. Tests elsewhere that patch these names still work, unedited.
- [ ] With `FakePrograms`, a secret that uv prints is `<redacted>` in the terminal and in the run's log, by `projects.spawn`'s own code and not by the fake's.
- [ ] Ctrl-C and `runs.cancel` end a real program and all it started, on all three systems (`tests/unit/storage/test_procs.py`, `test_project_runs.py`).
- [ ] The root `conftest.py` still fails a test that would start the owner's real VS Code.
- [ ] No new module in `toft.core`, and no new operation, param, error code, message or config field.
- [ ] The README of each package that is touched, and this ticket's status, are updated (`Status: done`, criteria ticked).

## Comments
