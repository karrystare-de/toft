# 37: The connected project template

**What to build:** `toft storage create NAME --kind project` makes a project of any kind that
opens in VS Code ready to work: its package installed in editable mode in the project's own
venv, tests wired to pytest, ruff formatting on save, notebooks on the project's venv, and git
holding one first commit. From day one, `toft storage lint`, `toft storage format --check` and
`toft storage test` pass, and `toft storage run SCOPE TASK` runs any project task with a clean
set of variables. Nothing in the project can reach toft.

**Blocked by:** 09 Runs and their logs, 10 Scopes and scoped paths

**Status:** done

**Design:** "The project template", "Running project tasks", "Storage as the Makefile",
"Where work runs", "Project boundary strength", "Project QoL", "Tests"

**Port from:** Not marked in the index. debox built the project scaffold, its clean variables
and `storage.run`: debox `src/debox/storage/projects.py`, `configs.py` (`ProjectConfig`) and
`handlers.py` at 1291f13, with `tests/unit/storage/test_projects.py`. debox plan Task 34
(planned, never built) lists the dev group, default tasks, lint, format, test and `storage.git`
tests to start from.

## Acceptance criteria

- [x] `toft storage create NAME --kind project` takes `ProjectConfig(python, dependencies,
  tasks, env, secrets, purpose, classification, kind)` and writes a `pyproject.toml` with a
  build setting (so `uv sync` installs `src/<package>/` in editable mode), a `dev` group (ruff,
  pytest, pytest-cov, ipykernel, debugpy, each with a lower bound and a cap on the next major),
  `[tool.ruff]` (line length 100, `E F I B UP SIM`), `[tool.pytest.ini_options]`
  (`testpaths = ["tests"]`, coverage of the package) and `[tool.toft.tasks]` with
  `lint = "ruff check ."`, `format = "ruff format ."` and `test = "pytest"`. Tasks passed in
  `ProjectConfig.tasks` are added next to them and win on a clash.
- [x] The project has `src/<package>/`, `tests/` with a `conftest.py` and one passing test that
  imports the package, `notebooks/`, `inputs/` and `outputs/` (git-ignored but kept as
  folders), `AGENTS.md` pointing coding agents at the context package (`.toft/docs/`) and the
  project's rules, a `CLAUDE.md` that imports it, `README.md`, `CHANGELOG.md`, `.editorconfig`,
  `.python-version`, and a `.gitignore` that also ignores `.toft/`.
- [x] `.vscode/` has `settings.json` (the project's `.venv` as the interpreter, Test Explorer on
  `tests/`, ruff as the formatter on save, notebooks on the project's venv, caches hidden),
  `launch.json` (debug the current test file), `tasks.json` (lint, format and test, each
  calling `toft` by name from the owner's PATH, outside the project's venv and variables) and
  `extensions.json` (Python, Pylance, Ruff, Jupyter). Unit tests read the generated files.
  *(Changed in review: sync, lock, add, a debug run and "attach" come with tickets 38 and 39;
  see Comments.)*
- [x] Each kind gets its extras: `library` is ready to build and version, with the CHANGELOG
  in use; `script` has a `[project.scripts]` entry for the package's `__main__`; `prototype`
  and `experiment` have a first notebook in `notebooks/`; `benchmark` has a `benchmarks/`
  folder with one benchmark run by a `bench` task.
- [x] Creation ends with `git init` and one first commit, made with hooks and fsmonitor off;
  the template adds no git hooks. Without git it fails with `NOT_INSTALLED` and a hint to
  install it. A create that fails part-way leaves no scope row, folder or `.git` behind.
- [x] `storage.run SCOPE TASK` runs a `[tool.toft.tasks]` entry in the project's folder and
  venv, records the task and its exit code (never its extra arguments) and fails with
  `TASK_FAILED` when the task does. With no task in a terminal it lists the tasks, the default
  ones included, and asks which to run; elsewhere the hint names them. An unknown task is
  `TASK_NOT_FOUND`, with a close-name suggestion and the `[tool.toft.tasks]` line to add.
- [x] `storage.lint SCOPE [ARGS...]` (S0), `storage.format SCOPE [--check]` (S1, `--check`
  passed to the task) and `storage.test SCOPE [ARGS...]` (S0) run the `lint`, `format` and
  `test` tasks, with extra arguments passed on (`toft storage test SCOPE -- -k name`). An
  integration test, marked as needing uv and the package index, shows a new project's `lint`,
  `format --check` and `test` passing straight away.
- [x] `storage.git SCOPE ARGS...` (S1) runs the machine's git in the project's folder with
  hooks and fsmonitor off. A first argument that is an option is refused (`INVALID_PARAMS`),
  so `-c` cannot switch hooks back on. Without git it is `NOT_INSTALLED` with a hint. `push`
  and `pull` use the owner's own git setup, and toft stores no git credentials.
- [x] Every run toft starts in a project gets a clean set of variables: no `TOFT_*`, no session
  token, toft not on its path, `UV_NO_CONFIG=1`, and `TEMP`, `TMP` and `TMPDIR` inside the
  tenant's `temp/`. `ProjectConfig` refuses `env` and `secrets` names toft reserves (`TOFT_*`,
  `UV_*`, `PYTHON*`, `LD_*`, `DYLD_*`) with `INVALID_CONFIG`. A project whose
  `[tool.toft.secrets]` asks for secrets is refused with `SECRET_NOT_APPROVED` until they are
  approved (ticket 39). The project never installs from the package store.
- [x] Every operation here refuses a scope that is not a project, a runtime included
  (`NOT_A_PROJECT`, hint: `toft storage create NAME --kind project`). No secret is ever written
  into a project's files: no `.env`, no `launch.json` value.
- [x] Scope and task names complete in the shell, `@last` works, and `--json` prints each
  result.
- [x] The storage README, the help text of each new operation and the ticket's status are
  updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, review fixes (standards and spec reviews):
  - `create` needs uv as well as git, beyond the spec's git: the project's venv is uv's to
    make, at the first run's sync, so without uv `create` is `NOT_INSTALLED`. It stays.
  - The project is given no pointer to toft. No file git keeps holds a machine path; the
    buttons call `toft` by name and name `--tenant` or `TOFT_HOME` only when toft would not
    take them by default, in a git-ignored `.vscode/tasks.json`. A process running as the
    owner could still find toft on disk: the design says so ("Project boundary strength").
  - Calls: the git config refusal covers the review's keys plus `alias.*`, `pager.*`,
    `difftool`/`mergetool` `cmd`, `interactive.diffFilter`, `protocol` `allow` and
    `core.alternateRefsCommand`; `core.fsmonitor` set to a boolean is allowed, and
    `GIT_CEILING_DIRECTORIES` stops git at the project (limit: a `.git` file pointing to a
    repository elsewhere is checked only through its config). Each run syncs first
    (`uv sync --python`), then `uv run --no-sync`, which costs what `uv run`'s own sync did.
    The tools folder links where it can and copies otherwise; Git for Windows' launcher does
    not run from a copy (README). The sync's output hides each index URL whole, as the design
    asks. The CLI splits argv at the first `--` itself, as argparse's handling of `--` varies
    across 3.12 patches.
  - Notes left in tickets 11 (sweep `temp/projects/<id>` with no live project), 38 and 39
    (their buttons).
