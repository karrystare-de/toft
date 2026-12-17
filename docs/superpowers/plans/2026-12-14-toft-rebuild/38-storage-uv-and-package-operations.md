# 38: `storage.uv` and package operations

**What to build:** The owner manages a project's packages and Python through storage, from the
CLI or VS Code's buttons: `toft storage add SCOPE polars`, `remove`, `upgrade`, `outdated`,
`sync`, `lock` and `python_pin`, and `storage.uv` for any other uv command on that project.
Each runs uv on the project and never beyond it, from the package index and never from the
package store, and records its exit code. A uv command that could reach outside the project is
refused before anything starts.

**Blocked by:** 37 The connected project template

**Status:** done

**Design:** "Storage as the Makefile", "Where work runs", "uv reads no config file",
"Network settings", "Tests"

**Port from:** Nothing: new in toft. The uv runner and the redaction of uv's output come from
debox `src/debox/storage/uv.py` at 1291f13 (built for runtimes), and the project's clean
variables from ticket 37.

## Acceptance criteria

- [x] `storage.uv SCOPE ARGS...` (S1) runs uv in the project's folder, on that project only.
  Its first argument must be a uv command, not an option (`INVALID_PARAMS`).
- [x] `storage.uv` refuses `uv tool`, `uv self`, `uv cache`, `uv python install` and
  `uv python uninstall`, and `--project`, `--directory` or `--cache-dir` pointing at another
  folder, with `UV_COMMAND_REFUSED` and a hint naming what it may run. Nothing starts for a
  refused command.
- [x] `storage.add SCOPE PKG...` and `storage.remove SCOPE PKG...` (S1) run `uv add` and
  `uv remove`, then sync; the project's `pyproject.toml` and `uv.lock` show the change.
- [x] `storage.sync SCOPE` and `storage.lock SCOPE` (S1) run `uv sync` and `uv lock`.
  `storage.upgrade SCOPE [PKG...]` (S1) upgrades the lock, every package or only the named
  ones, then syncs.
- [x] `storage.outdated SCOPE` (S0) lists the packages that have newer releases, with the
  installed and the newest version.
- [x] `storage.python_pin SCOPE VERSION` (S1) pins the project's Python, then syncs;
  `.python-version` shows the new version.
- [x] Each runs with the project's clean set of variables and `UV_NO_CONFIG=1`, so a user's
  `uv.toml` never applies, installs from the package index and never from the package store,
  and records its exit code. A uv command that fails fails the run with uv's exit code and its
  reason, and a hint.
- [x] uv's output is redacted before it reaches an error, a report, a run log or run history:
  the values of the proxy and index variables (`HTTPS_PROXY`, `UV_INDEX_URL`, a `name=URL`
  entry in `UV_INDEX`) never show. A test sets them with a fake password and finds it nowhere.
- [x] Every operation here refuses a scope that is not a project, a runtime included
  (`NOT_A_PROJECT`).
- [x] In a terminal, missing package names are asked for; scope names complete in the shell,
  `@last` works, and `--json` prints each result.
- [x] The storage README, the help text of each new operation and the ticket's status are
  updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 37: the project template makes VS Code buttons only for the
  operations there are (`template.BUTTONS`: lint, format, test). Add `sync`, `lock` and
  `add` (with a `promptString` input for the package) with their operations, and a test
  that each button's operation exists. A task already runs toft's own
  `uv sync --python <.python-version> --project ROOT` first (`projects._Project.run_task`):
  that sync is the only uv call that gets main's index variables (`UV_INDEX_VARIABLES`), and
  its output hides them (`projects.index_secrets`). `storage.sync` should be the same call.
- 2026-12-17, from ticket 38: every uv call in a project goes through `storage.uv.run_uv`
  (the sync too, `uv.sync`); `ProjectHandler.spawn_in` hides the index and proxy variables
  (`uv.network_secrets`, each index URL's path under its host included) in every run in a
  project, git and tasks included, and marks them secret. Every uv call gets main's index
  variables as they are, a named index's login (`UV_INDEX_<NAME>_PASSWORD`) included: uv add
  writes a `UV_INDEX` or `UV_DEFAULT_INDEX` index into `pyproject.toml` without its login,
  and toft keeps a `[[tool.uv.index]]` that names main's index. An index URL with a
  credential in its path is `INDEX_TOKEN_IN_PATH`; a login uv writes into `pyproject.toml` or
  `uv.lock` is taken back (`UV_WROTE_SECRET`). A project whose own `[tool.uv]`, `uv.toml`,
  sources, members or requirements point uv beyond it is `UV_CONFIG_REFUSED`, and so is one
  whose member or path source does, however deep (`uv.own_packages`). `uv.sync` runs
  in steps so the project's own code never sees the index: with it, `--no-install-local` and
  the build backends (`Project.build_requires`); without it, `--frozen --offline
  --no-build-isolation`. `storage.uv` refuses `uv sync`, `uv build` and a local
  `uv pip install`. `uv.dry_run` gives add, remove and upgrade their `dry_run`; it keeps
  copies and a marker in the project's temp folder, which `ProjectHandler.project` puts back
  when a dry run died (`DRY_RUN_RUNNING` while one runs). `core.packages.normal` is the
  PEP 503 name rule; notebook's drift uses it.
