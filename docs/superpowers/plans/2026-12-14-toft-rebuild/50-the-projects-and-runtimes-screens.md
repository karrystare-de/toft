# 50: The Projects and Runtimes screens

**What to build:** Screen 24 lists the level's projects and gives each a page with its status,
last lint and test results, git state, links, README and a read-only file tree, with buttons
for the project operations and "Open in VS Code". Screen 27 lists the runtimes with their
features, status, size and expiry, and lets the owner run a runtime's doctor or reset it.
Every button is a recorded dispatch whose output follows its run log.

**Blocked by:** 28 Runtime maintenance, explain and Doctor, 39 Project lifecycle operations, 46 The
console, with Runs and jobs, 47 Search and commands, and the Artifacts screen

**Status:** ready-for-agent

**Design:** "Project QoL", "Storage as the Makefile", "Secrets, debugging and VS Code",
"The `runtimes` module (main)", "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 24 lists the level's projects (kind, stage, purpose, last lint and test results,
  git branch) and has a "New project" form built from `ProjectConfig`'s typed params, which
  dispatches `storage.create --kind project`.
- [ ] A project's page shows `storage.project_status` (Python, packages, outdated ones, git
  branch and changes, the last lint and test results), its links (designs, tasks, initiative
  and other artifacts), its README rendered, and a read-only file tree.
- [ ] Buttons run lint, format, test, a project task picked from the project's list, sync,
  lock, add and remove a package, upgrade, outdated, Python pin, build, reset, a debug run and
  `project_update` (a dry run first, listing what it would add). Each is a recorded run whose
  output follows its run log, and a failure shows its code and hint (`TASK_FAILED`,
  `TASK_NOT_FOUND`, `UV_COMMAND_REFUSED`).
- [ ] "Approve secrets" shows secret names and vault profile names only, never a value, and
  approves only after the owner confirms.
- [ ] "Open in VS Code" dispatches `storage.open`; without the `code` command it shows
  `NOT_INSTALLED` with its hint, and every other button still works.
- [ ] Screen 27 lists the runtimes (`runtimes.list`: name, features, status, size, last used,
  expiry) and the store's size. A runtime's page shows `runtimes.show`: its `runtime.toml`,
  installed packages and versions, and recent runs.
- [ ] Doctor on a runtime dispatches `runtimes.doctor NAME` and shows each finding with its
  fix. Reset dispatches `runtimes.reset NAME` after a dry run that shows what it will rebuild.
  Both are recorded, and their progress follows the run log.
- [ ] Screen 27 shows `runtimes.doctor`'s findings for every runtime (stale, broken, expired,
  unused or half-removed runtimes, unpinned packages), each with its fix.
- [ ] No screen shows a secret.
- [ ] Matches the approved mockup (ticket 45).
- [ ] The README, the help text and the ticket's status are updated (`Status: done`, criteria
  ticked).
