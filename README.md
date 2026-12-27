# toft

toft is a personal, local-first workspace for data engineering: the one place where the owner
develops, runs and keeps track of their daily work, under managed control. It keeps each
employer's work in its own sealed tenant, keeps what the owner learns in a personal level that
moves with them from job to job, and grows as their work does.

The name: a toft is the plot a house and its yard stand on. This one is the owner's own ground.

## Status

Early build. The plan builds toft ticket by ticket. So far there is:

- the repository skeleton, with its lint, tests and CI, and `toft --version`;
- the errors, params and configs every operation will use, and the catalog each module keeps
  its records in ([src/toft/core/README.md](src/toft/core/README.md));
- the versioned result contracts ([src/toft/contracts/README.md](src/toft/contracts/README.md));
- the instant toolkit ([toolkit/README.md](toolkit/README.md)): standalone kits and the `kit`
  command that bundles them, a uv project of its own.

toft rebuilds [debox](https://github.com/karrystare-de/debox) to a new design. It ports
debox's code where the design keeps it.

## Use it from a terminal

Every operation is a command, `toft <module> <operation>`, generated from its params:

```sh
uv run toft tenant create acme --display-name "Acme Corp"   # your first tenant, and personal
uv run toft tenant list
uv run toft sessions list                   # the open notebook and script sessions
uv run toft runs list --failed              # what ran, newest first: src/toft/runs/README.md
uv run toft today                           # tasks due, today's log, what runs and what failed
uv run toft today --standup                 # done, in progress, waiting and next, as lines to paste
uv run toft capture "Ask Bo about the lock" # a thought into the Inbox: plugins/inbox/README.md
uv run toft capture --window                # the same in a small window: src/toft/capture/README.md
uv run toft log "Restarted the slot"        # a line in today's daily log
uv run toft doctor                          # every module's doctor: each finding with its fix
uv run toft --json tenant show acme         # the result contract, for scripts
uv run toft tenant show --help              # every field, with its help
```

Tab completion calls `toft` by name, so put main's `.venv` on `PATH` first:

```sh
source .venv/bin/activate                   # Git Bash on Windows: source .venv/Scripts/activate
eval "$(toft completion bash)"              # zsh and PowerShell too: see the CLI's README
```

In a terminal `toft` asks for what is missing (a secret typed hidden); each error prints its
hint, and the exit code says what went wrong. The CLI's README:
[src/toft/cli/README.md](src/toft/cli/README.md).

## Use it in the browser

The console is toft's web app, over the same operations. Its first screen is Runs and jobs: live
and past runs with their logs, Cancel on a running job, and the open sessions. Notebooks shows a
tenant's JupyterLab in the page, with the jobs of the open notebook beside it. It answers on
`127.0.0.1` only, and only to the browser it opened:

```sh
uv run toft console                         # opens your browser; Ctrl-C stops it
cd ~/work                                   # or with a folder of yours as TOFT_HOME (run.bat on Windows):
/path/to/toft/run.sh -- tenant create acme  # any toft command there
/path/to/toft/run.sh acme                   # the console, opened at acme
```

What it shows, what it records and who can use it:
[src/toft/console/README.md](src/toft/console/README.md). Its page is written in `console/`:
[console/README.md](console/README.md).

## Use it from Python

A notebook or a script opens a session, then calls the operations through facades with real
signatures; results show as tables in a notebook and turn into Arrow:

```python
import toft

s = toft.init()  # the only employer tenant, or toft.init(tenant="acme")
rows = s.sessions.list()  # Rows: a table in a notebook; rows.to_arrow() is a pyarrow.Table
print(rows[0]["tenant"], rows.to_arrow().num_rows)
s.close()
```

`toft.<module>.<operation>?` in Jupyter shows the signature and each field's help. Sessions:
[src/toft/sessions/README.md](src/toft/sessions/README.md); facades and results:
[src/toft/api/README.md](src/toft/api/README.md).

## Set up, lint and test

toft needs [uv](https://docs.astral.sh/uv/); uv brings Python 3.12 if it is missing.

```sh
uv sync --all-packages --extra all    # install main, every plugin and the dev tools
uv run toft --version                  # prints toft's version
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
  with where it left `main`, and prints the test folders to run: a module's own tests, a
  plugin's tests and the tests that import every plugin, every test for a change to a core
  package, nothing for a change to the docs only.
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
- CI runs the same lint, checks and tests on Linux and Windows for every pull request
  (on Linux the `sftp` and `ews` integration tests too, whose servers run in the test itself),
  and a `light main` job that installs main with no extras at all and imports every plugin
  with the drivers refused, and a `console front end` check of the console's page
  ([console/README.md](console/README.md)) and that the committed build is its own. For a change that touches only the toolkit, those steps skip
  (`.github/scripts/ci_changes.py` decides); the toolkit's own workflow
  (`.github/workflows/toolkit.yml`) lints, tests and bundles it on Linux and Windows. The
  toolkit's checks: `toolkit/README.md`.
- The `oracle` and `postgres` integration tests run in a workflow of their own
  (`.github/workflows/databases.yml`), on a real Oracle and PostgreSQL that it starts: when the db
  plugin or what it stands on changes, or by hand.
- The `uv` integration tests do too (`.github/workflows/uv.yml`): projects and runtimes with the real
  uv and the package index, when `storage`, `runtimes` or what they stand on changes, or by hand. On
  your computer: `uv run pytest -m "integration and uv" tests/integration`.
- Neither of the two is a required check, so look at them. A test there that skips itself, for want of
  its server or of uv, fails its workflow. An integration test that no workflow runs fails
  `tests/unit/core/test_ci_integration.py`.

CI runs the unit tests in parts, each on a runner of its own: thirteen for Windows, ten
for macOS, seven for Linux (`test (windows-latest, part 1 of 13)` and so on). The required checks
`test (ubuntu-latest)`, `test (windows-latest)` and `test (macos-latest)` pass once every part
of theirs has passed. CI runs the console's front end in three (`console front end, part 1 of 3`
and so on), and the check `console front end` passes once those have: `console/shards.ts` deals the
test files to them ([console/README.md](console/README.md), "The tests in CI").

macOS runs after each merge to main, and on a pull request with the label `macos`, which starts a
run of its own: GitHub gives an account five macOS runners at once, and every open pull request
waited for them. Without the label a pull request's `test (macos-latest)` passes and says that
nothing was tested there. Main's runs are never cancelled by the next merge, so look at main's
after a merge: a fault that only macOS has shows there first.

`--part I/N` (the root `conftest.py`) runs only the test files dealt to part I of N, whole, by their
stored times in `tests/durations.json`: the longest file first, each to the part with the least time
so far. Each system has times of its own there, and a run goes by those of the system it is on, as a
file may take one system twice as long as another. Part 1 also runs the checks that are not tests, so it starts with 1% of the whole time and
gets less; so does Linux's last part, which runs the SFTP and Exchange tests too, with 2%. A file
longer than a part's share (the stored total over N) could not fit in any part, so its tests are
dealt one by one over every part, each by a hash of its id; no file is that long today. A file with
no stored time, a new one, is dealt with the others by an estimate from its size, so a new test file
needs no stored time to land well. A file whose tests are all integration or end-to-end ones never
runs in a part, so its stored time is 0. Every test runs in exactly one part. To run one part as CI
does (the same files as there only on the same system):

```sh
uv run pytest -m "not integration and not e2e" -n logical --dist worksteal --part 2/13
```

When parts get slow, look for the cause before you refresh the times or add a part:

- A slow runner takes up to twice as long as a usual one over any part: Linux runners alone come
  with processors that differ that much. That is no cause; run it again. The steps before the tests
  tell: they take each runner of a system about as long. One Windows runner took five times as long
  over each of them, and met the 15 minutes that a part is given.
- One test can take a third of a part. The slowest part is then the one that holds it, and that
  is another number on each branch, as a new file deals the others anew. Run the slow part with
  `--durations=20` on its own system: a test may cost ten times more there than on Windows.
- The estimates are rough, and tests get slower, so in time the parts drift apart: refresh the
  times when the same part is the slowest run after run, or many test files are new.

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

## Read

- [The design](docs/superpowers/specs/2026-12-13-toft-design.md): what toft is and how it works.
- [The glossary](GLOSSARY.md): the words toft uses, and the ones it avoids.
- [Decision records](docs/adr/): the hard-to-reverse choices and why.
- [The plan](docs/superpowers/plans/2026-12-14-toft-rebuild.md): the tickets in build order.
- [AGENTS.md](AGENTS.md): how to work on toft, for people and coding agents.
- [The instant toolkit](toolkit/README.md): standalone kits and the `kit` command.
