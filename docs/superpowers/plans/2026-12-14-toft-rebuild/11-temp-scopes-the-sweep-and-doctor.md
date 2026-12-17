# 11: Temp scopes, the sweep and Doctor

**What to build:** A call that needs scratch space gets a temp scope that storage creates and
throws away, so nothing is left behind once the call is over. Every session sweeps its own
leftovers, and those of sessions that are gone, when it opens and when it closes; a folder the
OS will not delete yet waits for the next sweep. `toft doctor` runs every module's doctor and
lists each finding with the command that fixes it, starting with `storage.doctor`.

**Blocked by:** 09 Runs and their logs, 10 Scopes and scoped paths

**Status:** done

**Design:** "Temp scopes", "Sessions", "Doctor", "The Dispatcher"

**Port from:** debox plan Task 11; debox `src/debox/storage/temp.py`, the temp and doctor
handlers in `src/debox/storage/handlers.py`, and `src/debox/cli/doctor.py` at 1291f13.

## Acceptance criteria

- [x] `storage.temp_create(purpose, session)` makes `tenants/<t>/temp/scopes/<id>/` at mode 0700
      and a row of kind `temp` naming the module it was made for and the session, the row
      written before the folder. `storage.temp_discard(scope)` deletes the folder, then the
      row, only for the module it was made for (`SCOPE_OWNED`) in the session that made it; a
      scope already gone is no error.
- [x] The temp operations are hidden and child-only (`CHILD_ONLY` at the top level), S0 (they
      run in an archived tenant) and not recorded as runs. A session or scope that is not the
      Dispatcher's `session_id` is `SESSION_MISMATCH`; `temp_sweep` dispatched by a module is
      `SESSION_ONLY`; `toft storage create --kind temp` is `KIND_RESERVED`; the owner can `list`
      and `show` temp scopes and nothing more (`TEMP_MANAGED`).
- [x] A session's first temp operation takes its lock (`temp/sessions/<id>.lock`), held until
      the session shuts down. Every session sweeps through `Dispatcher.session_call` (caller
      `session`) when it opens and when it closes, discarding its own leftovers and those of
      sessions whose lock nobody holds; a test with a second process holding its lock shows
      that process's temp scopes stay.
- [x] The sweep removes a folder in `temp/scopes/` that has no row, and the `temp/inline/`
      folder of earlier versions; a link there is removed as a link, never followed (a test
      links to an outside folder whose files survive).
- [x] A discard the OS refuses keeps the folder and its row, marked `discard_failed` with the
      problem: `TEMP_BUSY` (a file still open, Windows error 32), `TEMP_ACCESS_DENIED`,
      `TEMP_BAD_NAME` (nothing deleted) or `TEMP_DISCARD_FAILED`. The call gets a
      `TEMP_NOT_REMOVED` warning with the fix, no exception reaches the caller, and the next
      sweep removes the folder once it is free. A failing sweep never stops a session.
- [x] `storage.doctor` (S0) lists each kept temp scope with its problem and its fix (for a busy
      file: close the session that holds it; the next toft command sweeps it), and each lake
      whose `lake.toml` is missing or out of step with its scope (`LAKE_TOML_DRIFT`, fixed by
      `toft storage mark SCOPE --alias ALIAS`).
- [x] `toft doctor` runs every registered `<module>.doctor` with no params, in main and
      offline, and prints one line per doctor, each finding with its fix, and a summary. It
      exits 5 when any doctor finds something and 0 when all are clean; `--json` prints every
      doctor's result; with no tenant chosen it skips the tenant's doctors and says how to
      choose one.
- [x] The storage README explains temp scopes and the sweep, the README explains
      `toft doctor`, and ticket 11 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 37: a project's runs keep their temporary files, and the tools
  folder `bin/` (the uv and git toft found, when PATH lost their folder), in
  `tenants/<t>/temp/projects/<scope id>/`. `storage trash` of a whole project discards it,
  and a `PROJECT_TEMP_LEFT` warning says when it would not go. Add to the sweep a folder in
  `temp/projects/` whose id names no live project scope (no row, or a row of another kind),
  so one a trash could not remove, or a crash left, goes too.
- 2026-12-17, from ticket 11, answering 37: done. The sweep removes anything in
  `temp/projects/` that names no project scope (no row, or a row of another kind), through
  the same guarded delete as temp scopes, and `storage.doctor` lists what it could not
  remove (`TEMP_LEFTOVER`) or a `temp/projects/` that is a link (`TEMP_LINKED`). It reads
  the projects under the catalog's write lock, because `storage.create` makes the folder
  (the first commit) before the project's row is committed.
- 2026-12-17, fixed in ticket 11: `projects.discard_temp` and `projects.project_temp` acted
  by plain path (`shutil.rmtree`, `mkdir(parents=True)`), so with a link at `temp/` or
  `temp/projects/` a trash deleted a folder outside TOFT_HOME, and a run made its temp
  there. Now `discard_temp` deletes through `storage.tree`, so a trash warns
  `PROJECT_TEMP_LEFT` (`PATH_OUTSIDE_SCOPE`, naming the link) and deletes nothing through
  it; the trash itself is still done. `project_temp` and the tools folder `bin/` are made
  with `temp_folders.made`, so a run is `PATH_OUTSIDE_SCOPE` before it starts. A failed
  first commit removes its `.git` through `storage.tree` too, and `projects.remove_tree`
  (`shutil.rmtree`, which made a hard-linked read-only file writable) is gone. Tests: a
  link and a junction at `temp/` and at `temp/projects/` to an outside folder with a
  marker file, for a trash and a run.
- Known limit (ticket 11): on POSIX, deleting a live session's lock file lets another process
  lock a new file at that path. Windows refuses the delete.
