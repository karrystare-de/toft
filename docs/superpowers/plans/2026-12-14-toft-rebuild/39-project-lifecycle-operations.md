# 39: Project lifecycle operations

**What to build:** The rest of a project's life runs through storage. The owner approves the
secrets a project asks for, and from then on its tasks, tests and debug runs get them;
`toft storage debug SCOPE TASK` starts a task waiting for VS Code to attach. `project_status`
shows where the project stands, `project_reset` rebuilds its venv, `build` makes its
distributions, `command` is main's recorded escape hatch, `open` opens it in VS Code, and
`project_update` gives an older project the template's missing parts. `toft doctor` reports
projects with template gaps and a missing `code` command.

**Blocked by:** 11 Temp scopes, the sweep and Doctor, 19 The vault, 38 `storage.uv` and package
operations

**Status:** ready-for-agent

**Design:** "Storage as the Makefile", "Secrets, debugging and VS Code", "Project boundary
strength", "Project QoL", "Doctor", "Tests"

**Port from:** Not marked in the index. debox built `storage.approve_secrets` and passing
approved secrets to a project run (debox `src/debox/storage/handlers.py` and `projects.py` at
1291f13, with `tests/unit/storage/test_projects.py`). debox plan Task 34 (planned, never
built) has `project_update` and the Doctor finding.

## Acceptance criteria

- [ ] `storage.approve_secrets SCOPE` (S1) shows the secret names and vault profile names the
  project's `pyproject.toml` asks for and, in a terminal, asks to approve them. Off a terminal
  it needs `confirm=True` (`CONFIRM_REQUIRED`, the hint naming `--confirm`); a "no" changes
  nothing (`NOT_APPROVED`). Its report lists the approvals added and removed.
- [ ] A project task, test or debug run gets exactly its approved secrets from the vault, as
  variables of that run, and nothing else from toft. A changed `[tool.toft.secrets]` needs
  approval again (`SECRET_NOT_APPROVED`, hint: `toft storage approve_secrets SCOPE`). A test
  plants a secret and finds it in no output, error, run history, run log or project file.
- [ ] `storage.debug SCOPE TASK` (S1) runs the task under debugpy, listening on `127.0.0.1`
  and waiting for a client, with the approved secrets; the template's "attach" configuration
  in `launch.json` connects to it. The run and its exit code are recorded.
- [ ] `storage.project_status SCOPE` (S0) reads the project's own files (the lock,
  `pyproject.toml`, git): Python, packages, outdated ones, git branch and changes, and the last
  `lint` and `test` results of runs toft started. It stays right after a package is added from
  VS Code's terminal.
- [ ] `storage.project_reset SCOPE` (S1) clears caches and rebuilds `.venv` from the lock.
  `storage.build SCOPE` (S1) runs `uv build` into `dist/`.
- [ ] `storage.command SCOPE ARGV...` (S2) runs one command in the project's folder with the
  project's clean set of variables, recorded with its exit code.
- [ ] `storage.open SCOPE` (S0) opens the project in VS Code with the `code` command. Without
  it, it fails with `NOT_INSTALLED` and a hint, and every other project operation still works.
- [ ] `storage.project_update SCOPE [--dry-run]` (S1) adds only the template's missing parts
  (the build setting, the `dev` group, the ruff and pytest settings, the default tasks,
  `tests/`, `.vscode/` and the agent files), never changes a line the project already has, and
  commits nothing. `--dry-run` lists what it would add and writes nothing. `TASK_NOT_FOUND`'s
  hint now also names `toft storage project_update SCOPE`.
- [ ] `toft doctor` lists each project whose template is missing parts, with its
  `toft storage project_update SCOPE` command, and notes a missing VS Code `code` command (a
  note only); it exits 5 when it finds anything.
- [ ] Every operation here refuses a scope that is not a project, a runtime included
  (`NOT_A_PROJECT`). Scope and task names complete in the shell, `@last` works, and `--json`
  prints each result.
- [ ] The storage README (stating that anything able to run toft in main can approve
  secrets), the help text of each new operation and the ticket's status are updated
  (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 37: the project template makes VS Code buttons only for the
  operations there are (`template.BUTTONS`: lint, format, test), and `launch.json` only
  debugs the current test file. With `storage.debug`, add a "debug a task" button (a
  `promptString` input for the task) and launch.json's "Attach to a debug run toft started"
  (`debugpy`, `attach`, `127.0.0.1`, the port debug waits on), and a test that each button's
  operation exists. The SECRET_NOT_APPROVED hint already names
  `toft storage approve_secrets SCOPE`.
