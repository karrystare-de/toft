# Working on toft

How to lint and test toft, and what CI does with a pull request. The rules for a change are in
[AGENTS.md](../AGENTS.md), and what toft is for is in [its README](../README.md).

## Set up, lint and test

From the checkout, once [uv](https://docs.astral.sh/uv/) is there:

```sh
uv sync --all-packages --extra all    # install main, every plugin and the dev tools
uv run ruff check . && uv run ruff format --check .
uv run python scripts/architecture.py                 # the import boundary (AGENTS.md)
uv run python scripts/gen_plugin_readmes.py --check   # every plugin's README is current
uv run python scripts/gen_kit_extras.py --check       # every kit has its extra, and its line in the index
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal
```

On a pull request CI runs all of them. While you work, run the tests of the code you are changing;
with no pull request yet, those your change can affect:

```sh
sel=$(uv run python scripts/affected_tests.py) && [ -n "$sel" ] && \
  uv run pytest -m "not integration and not e2e" -n logical --dist worksteal $sel
```

- `scripts/affected_tests.py` compares your branch, with its uncommitted and untracked files,
  with where it left `main`, and prints the tests to run: a module's own, a plugin's and those
  that import every plugin, with those that read each help and hint; every test for a change to a
  core package; and for a change to a document only the tests that read it.
- `scripts/architecture.py` prints one line for each import that breaks the boundary, and
  each file or folder a module or plugin opens from a path it did not get from storage,
  with its fix.
- `scripts/gen_plugin_readmes.py` rewrites each plugin's README above its notes markers from
  the plugin's files; `--check` names each README that is out of date and changes nothing.
- `ruff format` also formats the Python blocks in Markdown files such as this one.
- A test that stands still for three minutes is ended, with where each of its threads was. A
  parallel run names it (`worker 'gw1' crashed while running …`) and goes on with the others; a
  run without `-n` ends there. A stop in `pdb` has no limit.
- pytest refuses a marker the project hasn't declared. The markers are `integration` (needs a
  disposable database or an installed driver), `e2e` (builds a real runtime, or starts a real
  JupyterLab on 127.0.0.1: `tests/e2e/`), the engine markers `oracle`, `postgres`, `sftp` and `ews`,
  and `uv` (runs the real uv, which needs the package index: a new project's lint, format
  and tests, `tests/integration/test_project_template.py`).
- Every test gets its own temporary `TOFT_HOME` and backup folder, and `TOFT_TENANT` and
  `TOFT_ENVIRONMENT` are unset, so a test never touches your own `TOFT_HOME` or `~/.toft-backups`,
  and no test sees another's state. The user's
  folder (`HOME`, `USERPROFILE`) is one of the test run's own too. Only a program that a test
  starts with an environment without either could still find yours, on Linux and macOS.
- No test starts your VS Code: the real `toft.core.jupyter.launch`, or any process whose
  program is a `code` command, fails the test (the root `conftest.py`). A test that opens VS
  Code monkeypatches `jupyter.launch` with a fake of its own.
- A doctor's hint whose command the console can't open (no such operation, a flag it does not
  have) fails the test in which the doctor gives it (`_doctors_fixes_open` in the root
  `conftest.py`).

## CI

- CI runs the same lint, checks and tests on Linux and Windows for every pull request
  (on Linux the `sftp` and `ews` integration tests too, whose servers run in the test itself),
  and a `light main` job that installs main with no extras at all and imports every plugin
  with the drivers refused, and a `console front end` check of the console's page
  ([console/README.md](../console/README.md)) and that the committed build is its own. For a change
  that touches only the toolkit, and no document but a kit's own, those steps skip
  (`.github/scripts/ci_changes.py` decides); the toolkit's own workflow
  (`.github/workflows/toolkit.yml`) lints, tests and bundles it on Linux and Windows. The
  toolkit's checks: [toolkit/README.md](../toolkit/README.md).
- The `oracle` and `postgres` integration tests run in a workflow of their own
  (`.github/workflows/databases.yml`), on a real Oracle and PostgreSQL that it starts: when the db
  plugin or what it stands on changes, or by hand.
- The `uv` integration tests do too (`.github/workflows/uv.yml`): projects and runtimes with the real
  uv and the package index, when `storage`, `runtimes` or what they stand on changes, or by hand. All
  of them run on Linux. On Windows two do: a project that is renamed and then runs its tests, and a
  call in a real runtime and worker (`tests/e2e/test_runtime_e2e.py`). On your computer:
  `uv run pytest -m "integration and uv" tests/integration`.
- The end-to-end tests (`tests/e2e/`: a real runtime, worker, JupyterLab, debugger) run on Linux, in
  the check `e2e`. So what toft does with real programs is seen on Linux, but for those two and for
  what the unit tests start themselves; on Windows and macOS try it by hand.
- Neither of the two is a required check, so look at them. A test there that skips itself, for want of
  its server or of uv, fails its workflow. An integration test that no workflow runs fails
  `tests/unit/core/test_ci_integration.py`.

CI runs the unit tests in parts, each on a runner of its own: thirteen for Windows, ten
for macOS, seven for Linux (`test (windows-latest, part 1 of 13)` and so on). The required checks
`test (ubuntu-latest)`, `test (windows-latest)` and `test (macos-latest)` pass once every part
of theirs has passed. CI runs the console's front end in three (`console front end, part 1 of 3`
and so on), and the check `console front end` passes once those have: `console/shards.ts` deals the
test files to them ([console/README.md](../console/README.md), "The tests in CI").

macOS runs after each merge to main, and on a pull request with the label `macos`, which starts a
run of its own: GitHub gives an account five macOS runners at once, and every open pull request
waited for them. Without the label a pull request's `test (macos-latest)` passes and says that
nothing was tested there. Main's runs are never cancelled by the next merge, so look at main's
after a merge: a fault that only macOS has shows there first.

`--part I/N` (the root `conftest.py`) runs only the test files dealt to part I of N, whole, by their
stored times in `tests/durations.json`: the longest file first, each to the part with the least time
so far. Each system has times of its own there, and a run goes by those of the system it is on, as a
file may take one system twice as long as another. Part 1 also runs the checks that are not tests,
so it starts with 1% of the whole time and gets less; so does Linux's last part, which runs the SFTP
and Exchange tests too, with 2%. A file longer than a part's share (the stored total over N) could
not fit in any part, so its tests are dealt one by one over every part, each by a hash of its id; no
file is that long today. A file with no stored time, a new one, is dealt with the others by an
estimate from its size, so a new test file needs no stored time to land well. A file whose tests are
all integration or end-to-end ones never runs in a part, so its stored time is 0. Every test runs in
exactly one part. To run one part as CI does (the same files as there only on the same system):

```sh
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal --part 2/13
```

### When the parts get slow

Look for the cause before you refresh the times or add a part:

- A slow runner takes up to twice as long as a usual one over any part: Linux runners alone come
  with processors that differ that much. That is no cause; run it again. The steps before the tests
  tell: they take each runner of a system about as long. One Windows runner took five times as long
  over each of them, and met the 15 minutes that a part is given.
- One test can take a third of a part. The slowest part is then the one that holds it, and that
  is another number on each branch, as a new file deals the others anew. Run the slow part with
  `--durations=20` on its own system: a test may cost ten times more there than on Windows.
- The estimates are rough, and tests get slower, so in time the parts drift apart: refresh the
  times when the same part is the slowest run after run, or many test files are new.

Each part names at the end of its log what it skipped, and why (`SKIPPED [6] ...`). Look there after
you wrote a skip: a rule that no runner can test, for want of a volume with 8.3 names or of an
account that is no administrator, is green everywhere and held nowhere.

Each part says how long its files took, the slowest first, at the end of its log ("Time of each
test file"). To refresh the stored times from what CI's last five green runs on `main` took, run
this and commit `tests/durations.json`:

```sh
uv run python scripts/refresh_durations.py
```

It reads those logs with GitHub's `gh`, signed in, and says how long the parts of each system took.
Give it the ids of runs to use those instead, a branch's too: three or more, so that one slow
runner does not count. A system that none of them has, as macOS in most pull requests' runs, keeps the
times that it had. When the file conflicts with another branch's, take either side and run it again.
