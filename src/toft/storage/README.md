# storage: scopes and the paths inside them

Everything toft holds lives in **scopes**: named folders in the tenant's `files/` folder,
each with a row in the storage catalog (`catalogs/storage.sqlite`). Storage manages the
folders and what each kind of scope offers; it never reads or reshapes the data in them.
Storage alone turns a scope's name into a path, and that path can never point outside its
scope.

## Scopes

A scope's name is its folder's path under `files/`: up to 8 `/`-separated segments, each
matching `^[a-z0-9][a-z0-9_.-]{0,99}$`, none a Windows reserved name (`con`, `nul`, `com1`,
... in any case, with any extension) and none ending in a dot, which Windows drops. Any other
name is `INVALID_NAME`, and the error never repeats it. `work/2026-q3` lives in
`files/work/2026-q3/`.

`/` only groups scopes: **no scope sits inside another.** `work/q3` and `work/q4` sit beside
each other in the group `work`, which is a plain folder. Creating, renaming or moving a scope
inside another scope, or above one (`work` while `work/q3` exists), is `SCOPE_NESTED`.

```sh
toft storage create work/2026-q3 --purpose "Q3 numbers"
toft storage create erp --kind lake --alias erp --classification restricted
toft storage list --under work
toft storage show work/2026-q3 --size
toft storage mark work/2026-q3 --status done
toft storage rename work/2026-q3 q3          # work/2026-q3 -> work/q3
toft storage move work/q3 --under archive    # work/q3 -> archive/q3
toft storage trash archive/q3 --dry-run
```

Each row holds the scope's kind, status (`open`, `done` or `archived`), classification
(`public`, `internal`, `confidential` or `restricted`), purpose, owner, and when it was
created and last changed; `list` shows them and filters by `--kind`, `--status` and
`--under` (a group: whole segments, so `--under wor` is not `work`). A scope's kind is set
when it is created and never changes (`KIND_FIXED`). A name in use is `SCOPE_EXISTS`, whose
hint offers free names (`work-2, work-3, work-4`); a rename or move into one says the
commands that take a free name. A folder already at the new scope's place is taken over, and
the report says so.

Every storage command takes `--json`, and the shell completes scope names (Tab after
`toft storage show`, or a terminal lists them when one is asked for).

### Kinds

| Kind | Who makes it | What it is |
|---|---|---|
| `folder` | you (`toft storage create NAME`, the default) | A plain folder for your files. |
| `project` | you (`--kind project`) | A folder for a project; its scaffold and commands come with the projects. |
| `lake` | you (`--kind lake`) | The dataset module's tables. See Lakes. |
| `runtime`, `store` | the runtimes module | A runtime's environment, and the package store. |
| `temp` | storage, for each call that needs one | A call's scratch, removed afterwards. |

Creating a `runtime`, `store` or `temp` scope is `KIND_RESERVED`: for a runtime the hint is
`toft runtimes create NAME`. A temp scope is listed only when asked for
(`toft storage list --kind temp`), and never offered by completion or a hint.

## Scoped paths

A handler never builds a path. It asks storage for one:

```python
path = self.context.dispatch("storage.path", scope="work/q3", relative="raw/a.csv").value
text = path.read_text()
for entry in path.parent.iterdir():
    print(entry.relative, entry.stat().st_size)
```

`storage.path(scope, relative="", write=False)` returns a `toft.core.scoped_paths.ScopedPath`
as the call's value, and reports the scope, the relative path, whether it may write, and
where it is. A library that opens a path itself gets the path's read form
(`os_path_to_read()`) or, where it may write, its write form (`os_path_to_write()`); see the
core README, Paths. In a terminal, `toft storage path work/q3 raw/a.csv` prints the same report.

The relative path takes `/` or `\` between names. It refuses, with `PATH_OUTSIDE_SCOPE`:

- `..`, a root (`/etc`, `\`), a drive (`C:\x`, `C:x`), UNC (`\\host\share`) and Windows'
  device and long forms (`\\?\C:\x`, `\\.\CON`);
- a link or junction that leads out of the scope, to another scope, out of `TOFT_HOME` or
  into another tenant's folder, whenever it was made: every use resolves the path again, so
  a link planted after storage gave the path is refused at the use it would redirect;
- a scope whose own folder, or a group above it, is a link that leads elsewhere.

A name Windows refuses or changes (`CON`, `nul.txt`, `a.csv.`, `a.csv `, a stream
`a.csv:s`) is `INVALID_NAME`. Neither error repeats the path. Names are kept composed
(Unicode NFC): `café` typed with a combining accent names the same file as `café`.

A path may write only when it was asked for with `write=True`, which storage grants only to
the scope's **owner**: a module in its own scope, the dataset module in a lake, and you, at
the top level, in your own scopes. Every write is atomic: the file is written beside its
place and moved there with `os.replace`. Anyone else writes with `storage.write_file`; a
path given to read refuses every write (`PATH_READ_ONLY`). From a tenant session, personal
is only read: a path into personal refuses every write with `PERSONAL_READ_ONLY`, and
`write=True` there is refused at once. So is `write=True` in an archived tenant
(`TENANT_ARCHIVED`).

`OutsidePath` is the one other kind of path a handler takes: a path outside `TOFT_HOME`,
for the few operations that bring files in or send them out (see the core README, Paths).
`scripts/architecture.py` fails a module or plugin that opens, lists, makes or removes a
file or folder any other way.

## Module scopes

A module that keeps files of its own (`ModuleSpec(owns_scope=True)`) gets a scope named
after it (`ModuleSpec.scope`), made by storage on the module's first write
(`storage.path(scope, relative, write=True)`), with `owner=<module>`. A read before then makes
nothing: it is `SCOPE_NOT_FOUND`, with a hint that the module makes the scope on its first
write.

- only the module writes inside it: `write=True` from anyone else, a trash of a path in it,
  and the like are `SCOPE_OWNED`, whose hint names the module and its operations that change
  things (`notes.add, notes.edit`);
- you cannot rename, move or trash it (`SCOPE_OWNED`), nor change its kind; you can `mark`
  it (its status, classification and purpose say what it is, not what it holds);
- its name is the module's: creating or renaming a scope to it is `SCOPE_RESERVED`;
- reads are open to everyone.

## Lakes

A lake is a scope of kind `lake`, owned by the `dataset` module, which writes its tables.
Its alias names it in queries: by default its last segment with dots as `_`
(`sales/2026.q3` is `2026_q3`). An alias is unique (`ALIAS_TAKEN`, with free ones) and
matches `^[a-z0-9][a-z0-9_-]{0,99}$` without being one of DuckDB's own names (`main`,
`memory`, `temp`, ...; `INVALID_ALIAS`). Only a lake has one (`NOT_A_LAKE`).

Storage writes `lake.toml` (alias, classification, purpose) into the lake's folder whole, so
the folder makes sense without toft, and writes it again when `mark` changes them. A lake is
made only in an empty folder (`LAKE_FOLDER_NOT_EMPTY`). Every storage write inside a lake by
anyone but the dataset module is `LAKE_READ_ONLY`; you rename, move, mark and trash a whole
lake yourself.

## Trash

`toft storage trash SCOPE [PATH]` moves a scope, or a file or folder in it, to the tenant's
`temp/trash/<id>/data`, with a row (id, scope, path, kind, deleted_at) and `origin.json`
beside it, and reports its trash id. A whole scope takes its row with it. `--dry-run` lists what would go and its bytes, and moves
nothing. A link in the scope goes as the link, never what it leads to.

The move is one rename, so it all goes or nothing does: a file another program holds open on
Windows (Excel, an editor) is `RESOURCE_BUSY`, and everything stays where it was. A module's
whole scope is refused (`SCOPE_OWNED`); a path in a lake is the dataset module's to drop
(`LAKE_READ_ONLY`).

## Temp scopes and the sweep

A call that needs scratch space (a runtime call's files, an export staged before it moves)
gets a **temp scope**: a folder of its own, `temp/scopes/<id>/` in the tenant's folder (mode
0700), never in `files/`. Storage's hidden, child-only operations make and remove them; they
are S0, so they run in an archived tenant too, and they are no runs of their own.

- `storage.temp_create(purpose, session)` writes the row first (kind `temp`, the module it
  was made for, the session), then makes the folder, and gives the module a path to write
  in it. A crash leaves a row to sweep, never a folder nobody knows about.
- `storage.temp_discard(scope)` deletes the folder, then the row: only the module it was
  made for, in the session that made it (`SCOPE_OWNED`, `SESSION_MISMATCH`). A scope already
  gone is no error.
- `storage.temp_sweep(session, closing)` is the session's alone (`SESSION_ONLY` for a module).

A session's first temp operation takes its lock, `temp/sessions/<session>.lock`, and holds it
until the session shuts down; the OS drops it when the process dies. Every session (a CLI
command's too) **sweeps** when it opens and when it closes: it discards the temp scopes of
every session whose lock nobody holds (it ended or crashed), and its own when it closes,
once the calls it still runs on other threads have ended (never in the middle of a call). A
lock another process holds is a session that is open there, so its temp scopes stay. The
sweep also removes what no row owns: anything in `temp/scopes/` with no row, whatever its
name (a link as a link), and the `temp/inline/` folder of earlier versions.

The sweep when a session opens stops after about a second (`OPEN_BUDGET_S`), between two
deletions, so a big temp scope never holds up a session's start: the rest waits, its rows
as they were, for the next sweep (its report says `backlog`), and `temp/backlog` notes when
until a sweep finishes. The sweep when a session closes has no limit.

Everything is deleted through scoped paths, so a link or junction is removed as itself and
what it leads to is never touched; a folder swapped for a link while it is emptied is
refused. A folder the OS will not delete yet keeps its row, marked `discard_failed` with the
problem, and the call gets a `TEMP_NOT_REMOVED` warning with the fix, never an exception:

| Problem | Why | Fix |
|---|---|---|
| `TEMP_BUSY` | A file in it is still open (Windows error 32). | Close the session that holds it; the next toft command sweeps it. |
| `TEMP_ACCESS_DENIED` | toft may not delete a file in it. | Check the files' permissions; the next command tries again. |
| `PATH_OUTSIDE_SCOPE` | A link (or junction) on its way leads elsewhere: nothing is deleted through it. | Remove the link itself (the fix names it, inside `TOFT_HOME`); one inside the temp scope goes at the next sweep, as a link. |
| `TEMP_BAD_NAME` | Its row names no folder toft would make: nothing is deleted. | Remove the row (the fix names its id and the catalog). |
| `TEMP_DISCARD_FAILED` | Anything else (a disk error, say). | The next command tries again; else delete it by hand. |

A fix never says to delete a folder that leads elsewhere through a link: whatever the
problem was, a link on the way at `temp/` or `temp/scopes/` makes the fix "remove the link
at ..." instead. `temp_discard`'s report has the problem (`report["problem"]`) and its
`TEMP_NOT_REMOVED` warning the fix.

The next sweep removes the folder once it is free. A sweep that fails never stops a session:
what stays is the doctor's to report, so a session logs it at debug level only.

The owner looks at a temp scope and does nothing else with it: `toft storage list --kind
temp` and `toft storage show ID` (its module, session and discard) work, and `mark`,
`rename`, `move`, `trash` and `path` are `TEMP_MANAGED`.

The code, by concern: `temp.py` makes, hands out and discards a temp scope; `temp_folders.py`
names what is in `temp/` and checks each path; `temp_locks.py` holds the session locks;
`temp_sweep.py` sweeps; `temp_problems.py` is the table of problems above, with their fixes;
`tree.py` deletes a tree through scoped paths (emptying the trash will use it too).

## Doctor

`storage.doctor` (S0, it only reads) is what `toft doctor` runs for storage. Each finding is
a warning whose hint is its fix:

- each temp scope that stayed, with its problem (above) and its fix;
- what no row owns in `temp/scopes/`, and `temp/inline/`, that the sweep could not remove
  (`TEMP_LEFTOVER`), with the fix for it (a link: remove the link itself);
- a sweep that ran out of time when a session opened (`TEMP_BACKLOG`), until one finishes:
  nothing to do, since a session's sweep when it closes has no limit;
- `temp/`, `temp/scopes/` or `temp/sessions/` when it is a link that leads elsewhere
  (`TEMP_LINKED`): toft makes and sweeps nothing through it, and the fix names the link to
  remove;
- each lake whose `lake.toml` is missing, unreadable, or says another alias, classification
  or purpose than its scope (`LAKE_TOML_DRIFT`), fixed by
  `toft storage mark SCOPE --alias ALIAS`. A lake whose folder is gone is not listed;
- each lake whose `lake.toml` leads out of the lake through a link (`LAKE_TOML_LINKED`):
  toft never reads or writes it, so the fix is to remove the link, which it names, then run
  `toft storage mark`.

```sh
toft doctor              # every module's doctor; exit 5 when any finds something
toft storage doctor --json
```

## Config

`StorageConfig` holds what every module's config holds (`scope`, `catalog`); the limits of
the trash and of copies come with the operations that read them.

## Errors

| Code | When |
|---|---|
| `INVALID_NAME` | A scope name, or a name in a path, breaks the rule. |
| `SCOPE_NESTED` | A scope would sit inside another, or above one. |
| `SCOPE_EXISTS` | The name is taken (by a scope, or a file or folder at its place). |
| `SCOPE_NOT_FOUND` | No scope has the name; the hint has the closest one, or says a module's scope is made on its first write. |
| `SCOPE_RESERVED` | The name is a module's own scope. |
| `KIND_RESERVED` | `create` of a `runtime`, `store` or `temp` scope. |
| `KIND_FIXED` | `mark --kind`: a scope's kind never changes. |
| `SCOPE_OWNED` | A write inside a scope, or a rename, move or trash of a module's scope, that is its owner's alone. |
| `LAKE_READ_ONLY` | A write inside a lake by anyone but the dataset module. |
| `ALIAS_TAKEN`, `INVALID_ALIAS`, `NOT_A_LAKE` | A lake's alias is taken, invalid, or given to another kind. |
| `LAKE_FOLDER_NOT_EMPTY` | A lake created where files already are. |
| `PATH_OUTSIDE_SCOPE` | A path that leaves its scope (`..`, a root, a drive, a link out). |
| `PATH_READ_ONLY`, `PERSONAL_READ_ONLY` | A write through a path given to read, or into personal from a tenant session. |
| `FILE_NOT_FOUND` | `trash` of a path that is not there; the hint has the closest name. |
| `FILE_IN_THE_WAY` | A file sits where a scope's folder, or a group above it, would be. |
| `RESOURCE_BUSY` | A file to move is open in another program; nothing moved. |
| `TEMP_MANAGED` | `mark`, `rename`, `move`, `trash` or `path` of a temp scope by its owner. |
| `NOT_A_TEMP_SCOPE` | `temp_discard` of a scope that is no temp scope. |
| `SESSION_MISMATCH` | A temp operation for another session than the Dispatcher's. |
| `SESSION_ONLY` | `temp_sweep` dispatched by a module. |
| `SESSION_IN_USE` | The session's lock is held by another process (a session copied there). |
| `TEMP_NOT_CREATED`, `TEMP_LOCK_FAILED` | The temp scope's folder, or the session's lock, could not be made. |
| `TEMP_NOT_REMOVED` | A warning: a temp scope stayed (`TEMP_BUSY`, `TEMP_ACCESS_DENIED`, `PATH_OUTSIDE_SCOPE`, `TEMP_BAD_NAME`, `TEMP_DISCARD_FAILED`). |
| `TEMP_LINKED` | A doctor finding: a folder of `temp/` is a link that leads elsewhere. |
| `TEMP_BACKLOG` | A doctor finding: the sweep when a session opened ran out of time; the rest waits for the next sweep. |
| `TEMP_BACKLOG_NOT_NOTED` | A sweep's warning: it could not write or remove `temp/backlog`. |
| `TEMP_LEFTOVER` | A doctor finding: something no temp scope's row owns is still in `temp/scopes/` (or `temp/inline/` is). |
| `LAKE_TOML_DRIFT` | A doctor finding: a lake's `lake.toml` is missing or out of step. |
| `LAKE_TOML_LINKED` | A doctor finding: a lake's `lake.toml` leads out of the lake through a link. |
