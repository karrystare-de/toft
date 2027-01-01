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
toft storage create work/2026-q4 --dry-run   # only says whether it would be made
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
`--under` (a group: whole segments, so `--under wor` is not `work`). A group that no scope is
in, of any kind, lists none and warns with the closest name (`GROUP_NOT_FOUND`). A scope's kind is set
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
| `project` | you (`--kind project`) | Your own code, worked on in VS Code, with its own venv. See Projects. |
| `lake` | you (`--kind lake`) | The dataset module's tables. See Lakes. |
| `runtime` | the runtimes module (`toft runtimes create NAME`) | A runtime, `runtimes/NAME`: a managed place to run jobs. See Runtimes and the package store. |
| `store` | the runtimes module, with the first runtime | The tenant's one package store, `runtimes/store`. |
| `temp` | storage, for each call that needs one | A call's scratch, removed afterwards. |

You create `folder`, `project` and `lake` scopes. Creating a `runtime` or `store` scope is
`KIND_RESERVED` for everyone but the runtimes module (the hint is
`toft runtimes create NAME`), and a `temp` scope for everyone. A temp scope is listed only
when asked for (`toft storage list --kind temp`), and never offered by completion or a hint.

## Scoped paths

A handler never builds a path. It asks storage for one:

```python
path = self.context.dispatch("storage.path", scope="work/q3", relative="raw/a.csv").value
text = path.read_text()
for entry in path.parent.iterdir():
    print(entry.relative, entry.stat().st_size)
```

`storage.path(scope, relative="", write=False)` returns a `toft.core.scoped_paths.ScopedPath`
as the call's value, and reports the scope, the relative path, the scope's `kind`, its level
(`scope_level`) and the level of what is under the path (`level`), whether it may write, and
where it is. No scope lies inside another, so `level` is the scope's own; one nobody
classified, and a temp scope, is `internal`. A reader rates the rows it reads by them
(files: a file's rows take `level`, a pattern's `scope_level`). A library that opens a path itself gets the path's read form
(`os_path_to_read()`) or, where it may write, its write form (`os_path_to_write()`); see the
core README, Paths. In a terminal, `toft storage path work/q3 raw/a.csv` prints the same report.
A handler that says `reads_only = True` asks `storage.read_path(scope, relative="")`: the same path,
never one to write, so what the console reads for a page is no run.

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
place and moved there in one rename. Anyone else writes with `storage.write_file`; a
path given to read refuses every write (`PATH_READ_ONLY`). From a tenant session, personal
is only read: a path into personal refuses every write with `PERSONAL_READ_ONLY`, and
`write=True` there is refused at once. So is `write=True` in an archived tenant
(`TENANT_ARCHIVED`).

A module that keeps files of its own may show a tenant what personal has of them (a saved
query's SQL): from a tenant it reads its own scope of personal's as `personal:<scope>`, never
to write. Any other scope named with the prefix, or asked for by another module or by you, is
`INVALID_NAME`: you read personal's scopes through `s.personal`. No job of a tenant takes a
path of personal's, not one of that module's either: the plan is refused
(`PERSONAL_NOT_COPIED`), and the hint has the Python that copies a file from there.

`OutsidePath` is the one other kind of path a handler takes: a path outside `TOFT_HOME`,
for the few operations that bring files in or send them out (see the core README, Paths).
`scripts/architecture.py` fails a module or plugin that opens, lists, makes or removes a
file or folder any other way.

## Writing files

`storage.write_file` writes bytes, or moves a staged file into place, in any scope it may
write in; `storage.mkdir` makes a folder. Each goes through a scoped path and writes
atomically: the bytes are written beside their place and moved there in one rename.

```python
context.dispatch("storage.write_file", b"id\n1\n", scope="work/q3", path="raw/a.csv")
context.dispatch(
    "storage.write_file", scope="work/q3", path="raw/big.parquet", staged=str(made_in_my_temp_scope)
)
```

```sh
toft storage mkdir work/q3 raw/2026
toft storage copy-in work/q3 ./a.csv --path raw/a.csv   # a terminal has no bytes: copy in
```

`staged` is a file inside one of the session's temp scopes (`storage.temp_create`, or
`storage.temp_take_over` for a job it finishes), moved, not copied; any other path, a folder
or a link is `NOT_STAGED`. A calling operation may name
where the file came from, `source_name` (a remote file's name, `b:c.csv`): storage does
nothing with it but keep it in the write's params, and the call's `files` rows show it as
`source` (see the dispatch README, "Files: sources and targets"). `if_exists` is `fail` (the
default: `FILE_EXISTS`, naming the file and free names), `overwrite` or `skip`; on Windows and
macOS a name that differs only in case counts as existing. Only `overwrite` ever replaces a
file: one that another program writes there while the call runs stays, and the write is
`FILE_EXISTS` (the move refuses it; on a volume without hard links outside Windows, exFAT for
one, a file that comes in the instant between the last look and the rename is still
replaced). A folder, or a link that leads nowhere, is `FILE_EXISTS` whatever `if_exists`
says.

**On Windows a file marked read-only stays as it is**, also with `overwrite`: the mark is what you
have there to say "not this one", and what is replaced doesn't go to the trash. A write and a
`copy_in` are both `FILE_READ_ONLY` then, in a dry run too, before anything is written *(2026-12-30,
ticket 99: a write called the file open in another program, and a copy of a folder replaced it)*.
The hint has the command that takes the mark away: `attrib -r PATH`, or one command for all of them
where a call would replace many (the message names the first ten). `skip` keeps them. A file of
toft's own is no such file: a lake's `lake.toml` is written all the same, and `copy_in` and
`context` replace those of a project's context package, which toft marks itself. `project_update`
refuses such a file as well, before it writes any, and a rename finishes without the project's
buttons (`BUTTONS_LEFT`). Linux and macOS ask the folder alone whether a file in it may be replaced,
and so does toft there.

The report has `path`, `scope`, `rel_path`, `size`, `sha256` and `action`: `written`,
`overwritten` or `skipped` (with the size and SHA-256 of what is on disk). `--overwrite` is not a
flag: the CLI points at `--if-exists overwrite`.

The tests come in this order, so a dry run says what the write would:

1. every name in the path: a character Windows forbids, a backslash, a trailing dot or space,
   a device name (`nul.txt`) or more than 255 bytes is `INVALID_NAME` on every platform, with
   one wording of the rule in the hint;
2. the gate: you write in your scopes, and any module may too; a module's own scope is its
   module's (`SCOPE_OWNED`); a lake is the dataset module's, which writes in place, so
   `write_file` into one is `LAKE_READ_ONLY` for everyone; a runtime or the store is
   `RUNTIME_MANAGED` for every caller, the runtimes module included; a temp scope is
   `TEMP_MANAGED`; a path that leaves the scope (`..`, a link, a junction, an 8.3 short name
   that leads out) is `PATH_OUTSIDE_SCOPE`;
3. the classification: data stricter than the scope is `CLASSIFICATION_BLOCKED`, whose hint has
   `--allow-classification LEVEL` and the `toft storage mark` that raises the scope;
   `allow_classification` lets one write through, and its run records the override. Your own
   bytes are `internal`; a module passes its data's level;
4. `if_exists`, and the folders above: a file where a folder must be is `NOT_A_FOLDER`; a
   path the system finds too long is `PATH_TOO_LONG` with the long-paths hint, and leaves no
   folder behind.

`dry_run=True` takes every step but the write: `action` is `would_write`,
`would_overwrite` or `would_skip`. Run history keeps `action` and `dry_run`, so
`toft runs list --where dry_run=true` finds dry runs. `storage.mkdir` takes the same names,
gate and folder rules, and reports whether it `created` the folder; a folder another program
holds (Windows) is `RESOURCE_BUSY` for both, with nothing made.

### Many files in one call

`storage.write_files` moves many staged files into a scope in one call, for a module that
unpacks or gathers many at once (`files.unpack`). It is hidden: the CLI and the facades leave
it out.

```python
context.dispatch(
    "storage.write_files",
    scope="work/q3",
    dir="in/2026",
    names=["a.csv", "d/b.csv"],  # each file's path under `dir`
    staged=str(folder_in_my_temp_scope),  # holds each file at its name
    classification="internal",
)
```

It takes `write_file`'s tests in the same order, each for every file before the next, so a
call that is refused has written nothing: every name (`INVALID_NAME`, saying which by its
place), the gate, the level, every target (`FILE_EXISTS`, whose hint offers `--if-exists` or
an empty folder, as each file keeps its own path; `NOT_A_FOLDER`), two names for one file or
a file another name needs as a folder (`INVALID_PARAMS`), and every staged file
(`NOT_STAGED`, `FILE_NOT_FOUND`; one a skip leaves alone is not needed). Then it moves them
one by one, and stops at a file that came meanwhile (`FILE_EXISTS`; only `overwrite` replaces
it). A failure once one is written makes the call **partial**: what was written stays, listed
in `written`, and the hint says how to trash it, or carry on with `--if-exists overwrite` after
an `overwrite` and `--if-exists skip` after the others. A failure before that fails the call,
and a full disk is `DISK_FULL`.

The report has `written` and `skipped` (paths in the scope), `written_count`,
`skipped_count` and `bytes`; run history keeps the counts and `bytes`, and `names` as how many
there were. `dry_run=True` needs no staged files and adds `actions`, what each file's write
would do. Moving 2,000 files takes about 10 seconds on Windows, testing them under one.

### The files of a job

A plugin's `download` defers one `storage.write_file` for each file (`Delivery.put`). Main writes
those that follow each other in parts of up to 100, each in one `storage.write_staged`: hidden, and
nothing a plugin calls. In `toft runs show` a download of 250 files has three such child runs, whose
params say where each file went and what the source calls it. The report's `files` are the same as with
a `write_file` for each. The first file that can't be written ends it; those before it stay.

## Copying in

`copy-in` brings a file or folder in, from outside toft or from another scope:

```sh
toft storage copy-in work/q3 ./exports/orders.csv                 # -> work/q3:orders.csv
toft storage copy-in work/q3 ./exports/orders.csv --path in/      # -> work/q3:in/orders.csv
toft storage copy-in work/q3 ./exports --path in/2026 --dry-run   # files, bytes, size first
toft storage copy-in work/q3 raw:2026/a.csv                       # SCOPE:PATH, from scope raw
toft storage copy-in work/q3 ./exports --if-exists overwrite      # merge into what is there
toft storage copy-in work/q3 D:/drop/today --mode move            # take it out of the drop
```

`--path` is where it goes, its new name with it; one that ends in `/` is the folder to put it in,
made if it is not there, and the source keeps its own name in it.

No terminal of Windows expands `*.csv`: give the folder, or one file at a time. A path may keep the
quotes that Explorer's "Copy as path" puts around it.

The source is an `OutsidePath`: one inside `TOFT_HOME` is `INSIDE_TOFT_HOME`, one in another
tenant's folder `OTHER_TENANT_PATH`. A scope's files are given as `SCOPE:PATH` and read in
any scope, at that scope's level, whatever the working folder (inside `TOFT_HOME` too): a
lower-case scope name, a colon, the path in it. A scope there is not is `SCOPE_NOT_FOUND`,
with the closest name. `C:\drop` is a drive, never scope `c`; an outside file whose name
holds a colon is given as `./x:y`.
The copy streams each file and is a regular file in the scope: it never makes a
link. In a copied folder, a link that leads to a file inside the folder is copied as that file,
and every other link (a folder link, a junction, one that leads out) is left out and listed in
`skipped_links`; `.git`, `.venv`, `node_modules` and `__pycache__` are left out too, and a repository
that stayed out is a `REPOSITORY_LEFT_OUT` warning, which names the way to take a project over whole
(see [Projects](#projects)). Each
name in the folder is tested as a write's (`INVALID_NAME`, named by its path under the
target), and so is one another program wrote decomposed (`cafe` and a combining accent):
toft spells every name composed, so it would copy its composed twin twice or find nothing.
Both are refused before anything is copied, and a dry run says the same. Data from outside
is `internal`; the level rule, the gate and the names are those of `write_file`, for every
file.

Everything is copied into a temp scope of the session first, then moved into place in one
rename. `--if-exists` is `fail` (the default, `FILE_EXISTS` with a free name for `--path`),
`overwrite` (a file is replaced, a folder merged: each file it replaces is kept until
the merge is done, and a merge that fails, or that you stop with Ctrl-C, is put back as it was; the
scope has the old file or the new one at every moment, also when toft is ended by force) or `skip`
(a file that is there stays, listed in `skipped`). A link, or a file where the source has a folder
(or the other way), is `FILE_EXISTS` whatever `--if-exists` says, before anything is copied. On
Windows a file marked read-only is `FILE_READ_ONLY`, and nothing is copied (see `write_file`
above). In a folder, `overwrite` replaces one that a program has open but lets others delete (VS
Code, polars): that program reads on in the old one. One that Excel has open is `RESOURCE_BUSY`, and
so is each open file on a disk that isn't NTFS, and any that is copied in by itself.

A copy over `StorageConfig.max_copy_bytes` (10 GiB) is `COPY_TOO_LARGE`, with sizes as people
read them (`orders holds 12.3 GiB, over the 10.0 GiB copy limit`). The report has `scope`,
`path`, `to`, `files`, `bytes`, `size`, `classification`, `mode` and `dry_run`; run
history keeps `files`, `bytes`, `classification`, `mode` and `dry_run` (`toft runs list
--where dry_run=true` finds dry runs), never a file's content.

### The size prompt and progress

In a terminal (stdin and stderr both), a copy over `StorageConfig.copy_warn_bytes` (1 GiB)
asks, after every test and before the first byte:

```text
Copy 3.4 GiB from ./exports into work/q3:exports? [y/N]
```

Anything but `y` is `COPY_NOT_CONFIRMED`, and nothing is copied. `--confirm` (`confirm=True`)
skips the question; a script, CI or a notebook is never asked, and goes on. `--dry-run` asks
nothing and reports `files`, `bytes`, `size`, `would_prompt` and `mode`. A copy over an eighth
of `copy_warn_bytes` shows `copying 1.2 GiB of 3.4 GiB (35%)` on a terminal's stderr, at most
once a second, then `copied 3.4 GiB`; never in a report or a log.

### Moving in

`--mode move` takes a file or folder from outside (a drop folder) and leaves nothing there:

- only from outside: `SCOPE:PATH` is `MOVE_NEEDS_OUTSIDE_SOURCE` (copy it, then trash the
  original); never into a temp scope (`MOVE_INTO_TEMP`); never a link, a junction or a folder
  holding one (`MOVE_SOURCE_HAS_LINKS`); never a file another name shares on `TOFT_HOME`'s
  volume (a hard link), alone or in a folder (`HARD_LINKED_FILE`, a copy's answer too); a
  folder only to a free name;
- on one disk it is a rename: nothing is copied, and the cap and the prompt don't apply. A
  file another program holds open is `RESOURCE_BUSY`, a rename refused for permission
  `MOVE_NOT_PERMITTED` (on Windows also a folder with an open file in it: Windows says the same of
  both, so the message names both); nothing moved. On POSIX the group and other write bits are cleared,
  and a file another user owns, alone or in the folder, is copied as across disks instead:
  a rename would keep them its owner, able to change it inside `TOFT_HOME`;
- across disks it copies, reading every file again to compare its SHA-256
  (`MOVE_VERIFY_FAILED`) and the source's size and change time and the folder's listing
  (`SOURCE_CHANGED`) before the original goes. Either leaves the original untouched and
  nothing in the scope. An original saved in the last ten minutes is read once more right before
  it goes, as its time alone can't tell a second save right after. One that `--if-exists skip`
  did not put in the scope stays. A file moved this way reports its `sha256`;
- an original that can't go (in use, read-only) makes the call PARTIAL with `ORIGINAL_KEPT`,
  naming where it still is (home as `~`): the copy in the scope is complete and verified.

A source file that can't be read is `SOURCE_NOT_READABLE` (or `RESOURCE_BUSY` when another
program holds it), named as the source or as `PATH (in SOURCE)`.

## Searching

`storage.path` reads in any scope, for anyone: lakes and module scopes too. `search` finds
files by name or by text, in one scope or every scope:

```sh
toft storage search --name "*.csv"
toft storage search --text widget --scope work/q3
toft storage search --name orders --newer-than 2d --min-bytes 1024 --limit 50
```

`--name` is a glob (`*.csv`), or words of the name in any order. `--text` is one text, its spaces
too, as a line of code has them. Both match in any case and with or without marks (`doi soat`
finds `Đối soát`). It shows up to 5 lines of each file, with their numbers; a file over 10 MiB is not
searched for text (`skipped_large`), nor a binary one (`skipped_binary`). `--newer-than`,
`--older-than`, `--min-bytes` and `--max-bytes` narrow it; `--limit` (200) caps the matches
and `truncated` says when it did. A search never enters a folder link or junction, and reads
a file link only when it stays in its scope (`skipped_links` counts the rest). A file or folder
that can't be opened ends no search: one that is open in Excel, `run_10:28.log` on Linux, one you
have no right to, or whose path is longer than the system allows. It is left out (`left_out`), and
the warning `FILES_LEFT_OUT` names the first three with why. It skips
`.git`, `.venv`, `node_modules` and `__pycache__`. A search of every scope leaves out
runtimes and the store; naming one searches it. A temp scope is `TEMP_MANAGED`.

`storage.entries` is hidden: the shell's Tab asks it for the paths in one folder of a scope
that start with what is typed, 200 at most (`truncated` says when there are more). A folder's
path ends in `/`. A link that leaves the scope is left out, and so is a dotted name until its
dot is typed. What can't be opened by its name is left out with the same warning as in a search.

## Looking through a scope

```sh
toft storage browse work/q3                      # its top folder: folders first, then files
toft storage browse work/q3 raw --name "*.csv"   # one folder of it, by part of a name or a glob
toft storage show work/q3 --size                 # what the whole scope takes
```

`browse` lists one folder, whoever owns the scope: each entry's `name`, `kind` (`folder`, `file`,
`link` or `other`), a file's `bytes`, how many `entries` a folder has (1,000 stands for any more),
and when it was `modified`. It shows 200 (`--limit`, up to 1,000);
`total` counts all there are, and `more` says that some were left out. A link is listed as one. It is
followed only to a place inside the scope (`browse work/q3 latest`), as every path is, and never
counted, there or by `show --size`. An entry toft can't look at, or can't open by its name, is still listed, and its
`why` says what is wrong. A temp scope is `TEMP_MANAGED`. The console's Storage screen reads
folders through it.

`show --size` holds no catalog while it counts, so other commands go on. When a folder in the scope
can't be read, it counts the rest and warns (`SIZE_INCOMPLETE`): the size is then too small. A
scope whose folder is gone counts 0, with the warning `SCOPE_FOLDER_MISSING`. On Windows a file that
a program still writes counts as large as it was when it was last closed; `browse` shows it as it is.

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
the folder makes sense without toft, and writes it again when `mark` changes them. A lake whose
folder is gone can still be marked, to archive it for one: toft says that the folder is missing
(`SCOPE_FOLDER_MISSING`, a warning) and doesn't make it again. A lake is made only in an empty
folder (`LAKE_FOLDER_NOT_EMPTY`). Every storage write inside a lake by anyone but the dataset
module is `LAKE_READ_ONLY`; you rename, move, mark and trash a whole lake yourself.

## Runtimes and the package store

A runtime is a managed place to run jobs, and the package store holds the wheels the
runtimes install from. Both are **sealed** scopes, owned by the `runtimes` module:

- **Who makes them.** Only the runtimes module, through `storage.create`: a runtime is
  `runtimes/NAME` (kind `runtime`), and the store is `runtimes/store` (kind `store`). From
  anyone else either kind is `KIND_RESERVED`. A runtime named `runtimes/store`, a store
  under any other name, or a runtime at any other depth is `INVALID_NAME`, with the right
  shape in the hint.
- **`runtimes/` is no scope.** It is a plain folder that holds the runtimes and the store
  side by side, so no scope sits inside another. `toft storage show runtimes` is
  `SCOPE_NOT_FOUND`, and nothing else is made, renamed or moved to `runtimes` or into it,
  inside a runtime or the store included (`SCOPE_RESERVED`, before any other refusal). No
  module may keep its own scope there: one that asks is refused when it registers
  (`MODULE_SCOPE_RESERVED`).
- **Who writes in them.** Only storage's own runtime operations, for the runtimes module.
  A path to write in one (`storage.path(write=True)`) is `RUNTIME_MANAGED` for every caller, the
  runtimes module included, and so is every other write storage makes there. Every route that
  makes, moves or removes a folder in `runtimes/` refuses anyone but the runtimes module
  (`RUNTIME_MANAGED`), so a folder scope there from before this rule is no way in either.
- **What you can do.** List and show them, and read the files in them:

  ```sh
  toft storage list --kind runtime
  toft storage list --kind store
  toft storage list --under runtimes
  toft storage show runtimes/default --json
  ```

  You can't write in them, mark them (`RUNTIME_MANAGED`), rename or move them, or trash one or a
  path in one (`SCOPE_OWNED`): only the runtimes module trashes them, when
  `toft runtimes remove NAME` removes a runtime.

### Runtime operations

Storage builds, inspects and starts runtimes with its `env_*` operations. They are hidden
(no CLI command, no help text, no completion), recorded in run history like any other call,
and `SCOPE_OWNED` for every caller but the runtimes module: you reach them through
`toft runtimes`. Storage may call `env_download` itself, as the child run its other
operations make to fetch what they need. Each takes a runtime (`runtimes/NAME`) and refuses
any other kind of scope with `NOT_A_RUNTIME`; `env_download` takes the store.

| Operation | What it does |
|---|---|
| `env_download(store, features, packages, runtime, refresh)` | The only operation that downloads packages for runtimes. It resolves the features against the checkout's `uv.lock` (`uv export`, then `uv pip compile --generate-hashes`), from the store first (`refresh=True`: the index first), adds the build backend's wheels, downloads only what the store lacks, and keeps a wheel only once it matches its hash. `store.toml` lists each wheel, its users and when a fetch last needed it (`fetched_at`); the report's `unused` names the wheels it needed that no runtime uses yet (what `env_gc_store` deletes later). Every install finds wheels only through the store's `index.html`, written right before it from the wheels whose bytes still match `store.toml`; uv checks each hash again as it installs. |
| `env_add(scope, features, packages, expires_after_days)` | `uv add` offline from the store, after a child `env_download`. `expires_after_days`: 1 or more sets the expiry, 0 clears it, none keeps it. With nothing new it builds a runtime whose `.venv` is gone, and puts back a package of what is asked for that lost a file. |
| `env_remove(scope, features, packages)` | `uv remove` offline. `db[oracle]` removes those extras and keeps the plugin; `db` removes the plugin. Removing a feature with extras (`db[oracle]`), or anything from a stale runtime, writes the project again and syncs. |
| `env_sync(scope)` | Writes the project from `runtime.toml` and runs `uv sync` offline. |
| `env_reset(scope, dry_run)` | Checks `runtime.toml` and fetches first, then deletes everything but `runtime.toml` and rebuilds. A failed check or fetch deletes nothing. |
| `env_doctor(scope)` | Runs the worker's doctor (`python -I -m toft.worker --doctor`) in the runtime: each feature's imports and versions. Its stdout must be exactly one JSON object of the doctor's shape (`toft`, `python`, `packages`, `failed`), whatever its exit code; anything else is `DOCTOR_FAILED`, saying what came instead (no answer, more than one, text after it, another shape). |
| `env_status(scope, look_inside)` | Reads the runtime's files only, starting nothing: its definition, whether `.venv` is built, what makes it stale, the versions its lock installs, `not_pinned` and `pin_now`. With `look_inside`, also the packages that are not whole in `.venv` (`damaged`), by the size of each file that their `RECORD` names. |
| `env_test(scope, plugin)` | Runs the plugin's tests from the checkout in the runtime, with the lock's pytest as a `uv run --with` overlay, never installed. |
| `env_gc_store(dry_run, gone, keep_days)` | Deletes the store's wheels no runtime that exists uses, and the wheel files `store.toml` does not record (a fetch that died), once their last fetch (for an unrecorded file: its write) is `keep_days` or more days ago (default 30; `toft runtimes gc` passes `keep_unused_days`). The younger ones stay, listed under `kept` with why. A wheel with no recorded fetch time counts as fetched now, and gets that time. It drops their records from `store.toml` and writes `index.html` again without them, under the store's lock. A wheel it can't delete keeps its record (`WHEEL_NOT_REMOVED`). `dry_run` lists `wheels` (`wheel`, `bytes`, `age_days`, `reason`) and their `bytes`; with it, `gone` counts those runtimes as removed already. |
| `env_spawn(scope, argv, temp, outlives_main=False)` | Starts the runtime's Python, isolated (`-I`), in the call's temp scope, with pipes for stdin, stdout and stderr, outside main's console group (a process group of its own on Windows, a session of its own elsewhere), so a Ctrl+C in main's terminal reaches main alone. On Windows it runs in a job object of its own (`procs`): `kill()` ends what it started. A cursor's (`outlives_main=False`) is held by main alone, so nothing in it outlives main. A job's (`outlives_main=True`) outlives main: its job object is named (`toft-job-<id>`) and held by the process itself, and what the process leaves running ends with it, and its stderr goes to `worker.log` in the temp scope. The report names every process it starts (`pid`, `started`, `job_object`), so a later session tells whether it runs and `toft runs cancel` ends it, and says whether it ends with main (`ends_with_main`: it does not outlive main, or main's own job object let it not break away). Its handle, a `procs.RuntimeProcess`, is the value. |

A runtime holds `runtime.toml`, its whole definition:

```toml
features = ["db[oracle]", "echo"]   # plugins, with their extras
packages = ["requests>=2.31"]       # plain libraries added by hand
expires_after_days = 7              # left out: it never expires
built_at = "2026-12-18T10:00:00+00:00"
python = "3.12"
source = "/home/you/toft"           # the checkout it was built from
lock_file = "9b1e..."               # that checkout's uv.lock, and the versions it takes from it
lock_pins = "c07a..."

[plugin_hashes]                     # each plugin's pyproject.toml when it was built
"echo" = "3f0c..."
```

and the files generated from it: `pyproject.toml` (`package = false`; `toft` without main's
extras and each plugin as editable path installs from the checkout main runs from; the lock's
versions as `constraint-dependencies`; locked for this system only), `uv.lock` and `.venv/`.
Main must run from a source checkout (`NOT_A_CHECKOUT` otherwise). A runtime built from
another checkout, whose plugins' `pyproject.toml` changed since, or that the checkout's `uv.lock`
gives other versions now (toft's own dependencies too, and never what others take), is **stale**:
`env_doctor` warns `RUNTIME_STALE`, `env_remove` rebuilds it, `env_test` refuses it (the
hint is `toft runtimes reset NAME`, with the runtime's name). One built before toft kept `lock_pins`
goes by the versions in its own `uv.lock`: when they are the checkout's, it is not stale.

A change of a runtime needs uv 0.13 or later (`UV_TOO_OLD`, with the version there is and how to update
it). It makes a runtime's or the store's folder again when it was deleted by hand, leaves out a plugin
that the checkout has no more (`FEATURE_GONE`, a warning), and installs again each package of the venv
that is not whole. When it fails, `changed` in its report says whether it had begun to change the
runtime.

uv reads every plugin's `pyproject.toml` whatever a runtime installs (the checkout is a uv
workspace, every plugin a member). So a plugin folder whose `pyproject.toml` uv can't read
(missing, not TOML, no `[project]` with a name and a version) stops every runtime:
`env_add`, `env_remove`, `env_sync`, `env_reset`, `env_download` and `env_test` refuse with
`BAD_PROCESSOR`, naming the file, before anything changes.

**uv reads no config file, and what it is told stays hidden.** Every uv run gets the clean
variables (`ENV_ALLOW` only, no `TOFT_*`, `TEMP`, `TMP` and `TMPDIR` in the tenant's
`temp/envs/`), `UV_NO_CONFIG=1` and the store's own cache (`runtimes/store/.uv-cache`); the
pip a download runs gets `PIP_CONFIG_FILE` set to the null device. So a `uv.toml` or a
`pip.conf` in your user folders never moves a runtime away from the lock. Main's index
variables (`UV_INDEX_URL`, `UV_EXTRA_INDEX_URL`, `UV_INDEX`, `UV_DEFAULT_INDEX`) reach only
the steps that may go online; their values and the proxy's (`HTTPS_PROXY`, `HTTP_PROXY`,
`ALL_PROXY`), the URL of a `name=URL` index included, are hidden from uv's output, every
error, report and run history. uv names files by their whole path: where its text reaches
an error, your home folder is written `~`. The pip a download runs searches the same indexes: the
default one as `PIP_INDEX_URL`, `UV_INDEX`'s and `UV_EXTRA_INDEX_URL`'s as
`PIP_EXTRA_INDEX_URL`, a named index with the login uv reads for it
(`UV_INDEX_<NAME>_USERNAME` and `_PASSWORD`) in its URL. These go in pip's variables only,
never in an argument, and are hidden the same way.

`env_spawn` starts the runtime's Python with the same clean variables, `TEMP`, `TMP` and
`TMPDIR` set to the call's temp scope (also its working folder), and nothing in that folder
on its path. `env_test` keeps the redacted end of a failed run's output in
`temp/envs/test-<runtime>-<plugin>.log`.

When the runtimes module trashes a runtime (`toft runtimes remove`, `toft runtimes gc`),
`storage.trash` also drops it from `store.toml`'s users, under the store's lock, and deletes
its `test-<runtime>-*.log` (never a longer runtime's: `test-dev-x-*` is `dev-x`'s). The report
says how many wheels named it (`store_wheels`) and which logs went (`test_logs`); a dry run
counts them and changes nothing. The runtime is in the trash before either happens, so a store
that is busy or can't be written is the warning `STORE_USERS_STALE` (gc counts only the
runtimes that exist, so it frees the same wheels), and a log that can't be deleted is
`TEST_LOG_LEFT`.

## Trash

`toft storage trash SCOPE [PATH]` moves a scope, or a file or folder in it, to the tenant's
`temp/trash/<id>/data`, with a row (id, scope, path, kind, deleted_at) and `origin.json`
beside it, and reports its trash id and the command that brings it back. A whole scope takes
its row with it. `--dry-run` lists what would go and its bytes, and moves nothing. A link in
the scope goes as the link, never what it leads to.

A trash, a restore, a `rename` or a `move` that was cut short (toft was killed, or the power went) is
finished by your next command, or it was never begun: nothing is lost between the two, and you have
nothing to repair. A scope's artifact follows when the next session opens or closes, also after a
Ctrl-C *(2026-12-30, ticket 99: one that was stopped right after the move kept its old name)*.

```sh
toft storage trash work/q3 raw/a.csv   # reports trash_id and "restore": "toft storage restore <id>"
toft storage restore 01J9ZK3M7TQ8V5R2X4N6B1C0DE
toft storage restore 01J9ZK3M7TQ8V5R2X4N6B1C0DE --as a-old.csv
toft storage gc --dry-run              # what is older than 7 days, with sizes
toft storage gc --older-than 0s        # empty all of it
toft storage trash                     # what is in it, oldest first (or: toft storage trash-list)
toft storage gc --only ID --older-than 0s   # empty that entry alone
```

At a terminal `gc` shows what would go and asks before it deletes; `--confirm` leaves the question out.

A scope's artifact is archived while the scope is in the trash, and only its restore makes it active
again: `toft artifacts set-status ID active` is `ARTIFACT_TRASHED`, with the restore's command as its
hint. (`storage.whereabouts` tells artifacts where scopes are, by their ids, and the dataset module what
became of a table, by its entry in the trash.)

`toft storage trash` with nothing after it is `trash_list`: every entry of the trash, oldest first,
as `gc` lists one (its id, scope, path, kind, size and age), and `trash_days`, how long the trash keeps
one. Each has

- `days_left`: the days it is still kept, a day that has begun among them. 0 is an entry that a plain
  `toft storage gc` would take now, by the same rule. toft empties nothing by itself, so it stays, and
  can be restored, until somebody runs that;
- `scope_id`, the id of the scope it is or came from (a name can be used again, an id never is);
- `lake_table`: true for a lake's table, and `lake`, the alias of its lake;
- `restored_by`, the module whose `restore` brings it back: `storage`, `dataset` for a lake's table
  (`toft dataset restore ID`, whose completion offers just those), or nothing for what is a module's
  own, a runtime too, which only that module brings back.

Looking leaves no run in run history. The console's page Trash (Storage, Doctor and backups) shows the
same, with Restore on each entry.

`restore TRASH_ID` puts the entry back where it was: a whole scope with its row, id,
classification and purpose (its artifact is made active again), a file or folder into its
scope, making the folders above it. A place that is taken again (a scope, a file, a folder
or a link at that name) is `RESTORE_CONFLICT`, which says what is there now (a file with its size, and
when it was changed; a scope, and when it was made). Its hint has a free name to give as
`--as NAME`, which keeps the entry in its group or folder and changes only its last name. A restore
never writes over anything: of two at once to one place, one comes back and the other stays in the
trash (`RESTORE_CONFLICT`), and so does one whose place another program took a moment ago.
An id the trash does not hold is `TRASH_NOT_FOUND`, with the closest id. A path whose scope
went is `SCOPE_NOT_FOUND`, and a lake's table whose lake went is `LAKE_NOT_FOUND`; when that is in the
trash too, the hint has the command that restores it first, and when it is there under another name by
now (renamed, or restored with `--as`), the refusal names that one. A lake comes back with its alias, or a
free one (`sales-2`, and a `note` says so) when another lake took it meanwhile.

A restore takes the gates and the classification rule a write there takes: a path comes back into your
scope for you or any module, into a module's scope for that module alone (`SCOPE_OWNED`); data
stricter than its scope is now (it is as strict as its scope was when it went to the trash) is
`CLASSIFICATION_BLOCKED`, and `--allow-classification LEVEL` lets it back once; a lake's
table comes back for the dataset module alone (`LAKE_READ_ONLY`); a whole runtime or the store for the
runtimes module alone, at its own shape (`runtimes/NAME`, `runtimes/store`), and a path in one never (`RUNTIME_MANAGED`). A
scope restored under a new name takes the placement rules `create` takes (no scope goes into
`runtimes/`: `SCOPE_RESERVED`). The move out of the trash is one rename, through a scoped
path: a link out of the scope is `PATH_OUTSIDE_SCOPE`. The trash is read through its guarded
folder: a trash folder that leads elsewhere is `PATH_OUTSIDE_SCOPE`, and a slot, its `data`
or its `origin.json` that is a link toft did not put there (only a trashed link's `data` is
one) is `TRASH_LINKED`; nothing is moved through it.

`gc` empties what went to the trash `StorageConfig.trash_days` (7) days ago or before, or
`--older-than AGE` (`12h`, `30m`, `0s`); `--dry-run` lists each entry with its size and age,
and the total (run history keeps the total and `dry_run`). `--only ID` (repeat it for more) takes only
the entries with these trash ids, of those that are old enough: so the console's question takes what it
named, and never what went to the trash while it stood there. `emptied` lists what this call deleted,
and `skipped` counts what it left out: an id that is not old enough (a `TRASH_KEPT` warning), one that
the trash does not hold (`TRASH_NOT_FOUND`, with the closest id when it is that with a slip), and an
entry that was restored, or emptied by another gc, before its turn came. `Tab` offers the ids, after
`restore` too. It deletes through the guarded delete (`tree.py`), never
following a link. An entry is first renamed `<id>.deleting`, so one that can't be removed all at once (a
file another program holds open) is never restored half: it stays with a `TRASH_NOT_EMPTIED`
warning, which says why, and the next gc finishes it. `emptied` and its sizes are of what is wholly
gone. What lies deeper than Windows' 260 letters goes too, whatever the system's setting: in the
trash a file lies some 40 letters deeper than it did in its scope.

The move is one rename, so it all goes or nothing does: a file another program holds open on
Windows (Excel, an editor) is `RESOURCE_BUSY`, and everything stays where it was. One held for a
blink, as a virus scanner, a sync program or an indexer holds each new file, is waited for, here
and in whatever else storage writes, renames or deletes: two seconds at most, in all of a call
and not for each file. While toft waits for one to move, another toft that uses storage in the same
level waits too, also one that only reads there (`list`, `show`, `search`): each looks first whether
a move was left half done.

A module's whole scope is refused (`SCOPE_OWNED`); a path in a lake is the dataset module's to drop
(`LAKE_READ_ONLY`); a runtime or the store, or a path in one, is the runtimes module's
(`SCOPE_OWNED`).

## Scopes are artifacts

Each `folder`, `project` and `lake` scope is an artifact (`scope`, `project`, `lake`) under
the scope's own id, so `toft artifacts find`, tags, links and `@last` reach it
(`src/toft/artifacts/README.md`). Storage keeps it in step through the artifacts module
(`registration.py`): `create` registers it, a module's own scope is registered on its first
write (when that fails the write goes on, and the call it is for warns `ARTIFACT_MISSING`), `rename` and `move` rename it, `mark` sets its classification and its description
(the purpose), and trashing the whole scope archives it (because it is `gone`: doctor makes
it active again if the scope comes back). `storage list` shows each scope's `id` and its
`artifact_type` (none for toft's own scopes: a runtime, a store, temp, which storage never
registers); the kind-to-type map is `ARTIFACT_TYPES` in `catalog.py`, the one place it is
kept.

The scope is written first, its artifact second. When registering a new scope fails, the
scope is undone (its row, its `lake.toml`, the folders it made) and the call fails with the
reason; when the undo fails too, the scope stays and the call warns `ARTIFACT_MISSING`. A
rename, mark or trash whose artifact update fails is done all the same, with an
`ARTIFACT_STALE`, `ARTIFACT_MISSING` or `ARTIFACT_ORPHANED` warning; `toft artifacts doctor
--repair` fixes each, asking storage to register or update the artifact through the hidden,
child-only `storage.sync_artifact SCOPE`. A name an orphaned artifact still holds (its scope
gone while it stayed active) is taken over: storage archives it when `artifacts.doctor` lists
it as `ARTIFACT_ORPHANED`, the one place that rule is kept.

Another module may make a project under an id it chose before (`storage.create` with `id`, child
calls only): asked again, it is the same project, whatever it is called by then. Before the first
file is written, storage keeps by that id what each will hold. So the hidden, child-only
`storage.since_made` can say which files are the owner's, before that module takes the project back.
The buttons in which a rename set the new name stay toft's.
And a making that is killed leaves nothing for good: the next call of that id takes its files away
and makes them anew, and the hidden, child-only `storage.clear_begun` takes them away when there is
to be no project. A file that was there before, or that was changed since, stays.

## Temp scopes and the sweep

A call that needs scratch space (a runtime call's files, an export staged before it moves)
gets a **temp scope**: a folder of its own, `temp/scopes/<id>/` in the tenant's folder (mode
0700), never in `files/`. Storage's hidden, child-only operations make and remove them; they
are S0, so they run in an archived tenant too, and they are no runs of their own. A read at
personal from a tenant session (`s.personal`) gets its temp scope where the session makes
its own, in the session's tenant (`TenantContext.temp_home`): toft's scratch for a call is no
write to personal, and personal's folder gets none.

- `storage.temp_create(purpose, session)` writes the row first (kind `temp`, the module it
  was made for, the session), then makes the folder, and gives the module a path to write
  in it. A crash leaves a row to sweep, never a folder nobody knows about.
- `storage.temp_discard(scope)` deletes the folder, then the row: only the module it was
  made for, in the session it belongs to (`SCOPE_OWNED`, `SESSION_MISMATCH`). A scope already
  gone is no error.
- `storage.temp_take_over(scope)` makes the temp scope of a job this session's: only for the
  runtimes module (`NOT_FOR_CALLER`), as the session finishes a job whose kernel is gone (the
  runtimes README, "Jobs outlive their kernel"), so the files the job staged can be moved
  into place and the scope discarded. The scope must be one the runtimes module made
  (`SCOPE_OWNED`), of a job whose worker and kernel are both gone and whose end nobody took,
  in this tenant and environment (`JOB_NOT_ENDED`), and its session must be gone
  (`SESSION_LIVE`): its lock is held as the row changes hands, so of two sessions at once one
  has it. Its report says `taken` and `from_session`; a scope already gone is `taken: false`.
  From then on each file moved out of the scope is kept on its row just before it moves. When
  this session dies too, before the write is recorded, the same write by the next session finds
  the file it moved: it counts as written, with its size and hash, neither missing from the
  temp scope (`NOT_STAGED`) nor in the way (`FILE_EXISTS`).
- `storage.temp_hold(session)` is the session's alone (`SESSION_ONLY` for a module): a
  notebook's or script's session takes its lock with it as it starts, before the sessions
  module records it, and keeps it until it shuts down. Taking it makes `temp/sessions/` and
  `temp/scopes/` (not through a link), so a call's scratch made and discarded later (a dry
  run's) leaves the tenant's folder as it was (an environment switch's new handlers
  take it before the old ones let go).
- `storage.temp_held(session)` is the backup module's alone (`NOT_FOR_CALLER`): which other
  sessions have the level open, by the locks they hold, for a restore, which needs the level
  to itself.
- `storage.temp_sweep(session, closing)` is the session's alone (`SESSION_ONLY` for a module).
- `storage.temp_finish(session)` is the sessions module's alone, as it finishes a session
  that is gone (`SESSIONS_MODULE_ONLY` for another; see the sessions README): it takes that
  session's lock at once or not at all, and discards all its temp scopes with no time limit,
  but those of its jobs still running, which every sweep keeps until the job ends.
  It keeps the lock until the sessions module, done finishing, runs
  `storage.temp_release(session)` (or the finishing session shuts down), so nobody else
  finishes the same session meanwhile. A session whose lock is held, in this process or
  another, is open or being finished, and is `SESSION_LIVE`: nothing of it is touched. A
  session never finishes itself (`SESSION_CURRENT`). `temp_release` lets go only of a lock
  its own `temp_finish` took (`released: false` otherwise), never a live session's.

A session's first temp operation (for a recorded session, `temp_hold` as it starts) takes
its lock, `temp/sessions/<session>.lock`, and holds it until the session shuts down; the OS drops it when the process dies. Every session (a CLI
command's too) **sweeps** when it opens and when it closes: it discards the temp scopes of
every session whose lock nobody holds (it ended or crashed), and its own when it closes,
once the calls it still runs on other threads have ended (never in the middle of a call). A
lock another process holds is a session that is open there, so its temp scopes stay. The
sweep also removes what no row owns: anything in `temp/scopes/` with no row, whatever its
name (a link as a link); anything in `temp/projects/` that names no project (one a trash
could not remove, or a crash left); and the `temp/inline/` folder of earlier versions. No
session's lock covers these, so one sweep at a time removes them (it holds
`temp/leftovers.lock`): another that runs at once leaves them to it, and never warns of a
folder the first one is removing. A lock file that can't be opened (a folder in its place, a
read-only file) stops no sweep: what it guards stays, and a warning names the file.

Every sweep skips the temp scope of a job the `sessions` catalog lists as running, whichever
session made it: a job outlives the kernel that started it, and works in its temp scope to
its end (see the runtimes README, "Jobs outlive their kernel"). The session that finishes the
job takes its scope over, moves its files and discards it.

The sweep when a session opens stops after about a second (`OPEN_BUDGET_S`), between two
deletions, so a big temp scope never holds up a session's start: the rest waits, its rows
as they were, for the next sweep (its report says `backlog`), and `temp/backlog` notes when
until a sweep finishes (one that leaves leftovers to another leaves the note too). The sweep
when a session closes has no limit. For a file that another program has open it waits two
seconds, in all, and only in its own session's temp scopes. What an earlier session left is
waited for at no start and at no end, or each command would be slower for as long as that file is
open: the next sweep tries again.

Everything is deleted through scoped paths, so a link or junction is removed as itself and
what it leads to is never touched; a folder swapped for a link while it is emptied is
refused. A read-only file is deleted as it is (git writes its objects read-only): on Windows
through `FileDispositionInfoEx`, which ignores the read-only mark, so a hard link to a file
elsewhere never makes that file writable (`ScopedPath.unlink(read_only_too=True)`). A folder the OS will not delete yet keeps its row, marked `discard_failed` with the
problem, and the call gets a `TEMP_NOT_REMOVED` warning with the fix, never an exception:

| Problem | Why | Fix |
|---|---|---|
| `TEMP_BUSY` | A file in it is still open (Windows error 32). | Close the session that holds it; the next toft command sweeps it. |
| `TEMP_ACCESS_DENIED` | toft may not delete a file in it. | Check the files' permissions; the next command tries again. |
| `PATH_OUTSIDE_SCOPE` | A link (or junction) on its way leads elsewhere: nothing is deleted through it. | Remove the link itself (the fix names it, inside `TOFT_HOME`); one inside the temp scope goes at the next sweep, as a link. |
| `TEMP_BAD_NAME` | Its row names no folder toft would make: nothing is deleted. | Remove the row (the fix names its id and the catalog). |
| `TEMP_READ_ONLY_LINK` | A read-only file in it is a hard link, and this Windows (before 10 1809, or not NTFS) can't delete it as it is: its read-only mark is the other file's too, so toft won't clear it. | Deleting it by hand (`del /f`) clears the other file's mark too; on Windows 10 1809 or later the next command removes it. |
| `TEMP_DISCARD_FAILED` | Anything else (a disk error, say). | The next command tries again; else delete it by hand. |

A fix never says to delete a folder that leads elsewhere through a link: whatever the
problem was, a link on the way at `temp/` or `temp/scopes/` makes the fix "remove the link
at ..." instead. `temp_discard`'s report has the problem (`report["problem"]`) and its
`TEMP_NOT_REMOVED` warning the fix.

The next sweep removes the folder once it is free. A sweep that fails never stops a session:
what stays is the doctor's to report, so a session logs it at debug level only.

The owner looks at a temp scope and does nothing else with it: `toft storage list --kind
temp` (one that stayed has its problem in `discard_problem`) and `toft storage show ID` (its
module, session and discard, and the `fix` of one that stayed) work, and `mark`, `rename`,
`move`, `trash`, `browse` and `path` are `TEMP_MANAGED`.

The code, by concern: `temp.py` makes, hands out and discards a temp scope; `temp_folders.py`
names what is in `temp/` and checks each path; `temp_locks.py` holds the session locks;
`temp_sweep.py` sweeps; `temp_problems.py` is the table of problems above, with their fixes;
`tree.py` deletes a tree through scoped paths; `gc` empties the trash with it too.

## Doctor

`storage.doctor` (S0, it only reads) is what `toft doctor` runs for storage. Each finding is
a warning whose hint is its fix:

- each temp scope that stayed, with its problem (above) and its fix;
- what no row owns in `temp/scopes/` or `temp/projects/`, and `temp/inline/`, that the
  sweep could not remove (`TEMP_LEFTOVER`), with the fix for it (a link: remove the link
  itself);
- a sweep that ran out of time when a session opened (`TEMP_BACKLOG`), until one finishes:
  nothing to do, since a session's sweep when it closes has no limit;
- `temp/`, `temp/scopes/`, `temp/sessions/`, `temp/projects/` or `temp/envs/` (uv's temp
  folder for runtimes) when it is a link that leads elsewhere (`TEMP_LINKED`): toft makes and
  sweeps nothing through it, and builds no runtime through `temp/envs/`; the fix names the
  link to remove;
- each scope whose folder was deleted or moved by hand (`SCOPE_FOLDER_MISSING`; all of them are in
  the report's `folders_missing`). Of a lake the dataset doctor says so (`LAKE_FOLDER_MISSING`), and
  this one says where its folder lies now (`LAKE_FOLDER_MOVED`), if a folder in `files/` that is no
  scope's holds that lake's `lake.toml`: move it back;
- each lake whose `lake.toml` is missing, unreadable, or says another alias, classification
  or purpose than its scope (`LAKE_TOML_DRIFT`), fixed by
  `toft storage mark SCOPE --alias ALIAS`. A lake whose folder is gone is not listed here;
- each lake whose `lake.toml` leads out of the lake through a link (`LAKE_TOML_LINKED`):
  toft never reads or writes it, so the fix is to remove the link, which it names, then run
  `toft storage mark`;
- each project with buttons of toft's in VS Code that call another project, or none
  (`PROJECT_BUTTONS_ELSEWHERE`, the report's `project_buttons`), as after a rename by an older toft;
  the fix is `project_update`;
- each project that lacks parts of the template (`PROJECT_TEMPLATE_GAPS`, the report's
  `project_gaps` naming them), fixed by `toft storage project_update SCOPE` (see "A project's
  life");
- each project whose git has a `.env` file, in a commit or staged for one (`ENV_FILE_IN_GIT`, the
  report's `env_in_git` naming them): take it out with `git rm --cached`, which keeps the file, and
  change every secret that was ever committed, as git's history keeps it;
- each project with a `.env` file that git would take with the next `git add .` (`ENV_FILE_OPEN`,
  `env_open`). One that a rule of your own lets in (`!.env`) stays let in: it is only said;
- each project with a wheel or a source archive in `dist/` that holds a `.env` file
  (`ENV_FILE_IN_BUILD`, `env_in_build`): delete it, and give it to nobody. Only the names in it are
  read, and a source archive over 20 MB is passed over, as its names can't be read quickly.

A missing VS Code `code` command is `notebook.doctor`'s note (`VSCODE_NOT_INSTALLED`), which
`toft doctor` shows once and does not count: only `storage.open` and `notebook open --vscode`
need `code`.

```sh
toft doctor              # every module's doctor; exit 5 when any finds something
toft storage doctor --json
```

## Projects

A project is a scope of kind `project` that holds your own code, with its own venv, worked
on in VS Code. toft runs what the project needs from main (its tasks, lint, format, test
and git) and records each run. **Nothing in the project can reach toft**: toft is not
installed in its venv, and every run toft starts there gets a clean set of variables.

```sh
toft storage create work/fx --kind project
toft storage create tools/fx --kind project --project '{"kind": "script", "dependencies": ["httpx>=0.27"]}'
toft storage lint work/fx
toft storage format work/fx --check
toft storage test work/fx -- -k rates
toft storage run work/fx load -- --day 2026-12-01
toft storage git work/fx status
toft storage add work/fx polars 'httpx>=0.27'
toft storage uv work/fx -- tree --depth 1
toft storage approve_secrets work/fx
toft storage debug work/fx test -- -k rates
toft storage project_status work/fx
toft storage open work/fx
```

### The template

`--project` takes a `ProjectConfig` as JSON: `python` (`3.12`), `dependencies`, `tasks`,
`env`, `secrets`, `purpose`, `classification` and `kind` (`library`, the default,
`component`, `prototype`, `experiment`, `benchmark` or `script`); `purpose` and
`classification` also fill the scope's own when the flags leave them out. The project's code
lives in a package named after the scope's last segment (`work/fx.rates` is `fx_rates`; a
name Python can't import, a standard module's or a dev tool's gets `p_` in front). It gets:

- `pyproject.toml`: a build setting (hatchling), so `uv sync` installs `src/<package>/` in
  editable mode; `[tool.uv.workspace]` with `members = []`, so the project is its own uv
  workspace (see "Packages and uv"); a `dev` group (ruff, pytest, pytest-cov, ipykernel, debugpy, each with a
  lower bound and a cap on the next major); `[tool.ruff]` (line length 100, `E F I B UP
  SIM`); `[tool.pytest.ini_options]` (`tests/`, coverage of the package); and
  `[tool.toft.tasks]` with `lint = "ruff check ."`, `format = "ruff format ."` and
  `test = "pytest"`. The config's tasks are added next to them and win on a clash;
- `src/<package>/`, `tests/` (a `conftest.py` and one passing test that imports the package),
  `notebooks/`, and `inputs/` and `outputs/`, kept as folders but their files git-ignored;
- `AGENTS.md`, which points coding agents at the context package (`.toft/docs/`) and the
  project's rules, and `CLAUDE.md`, which imports it;
- `README.md`, `CHANGELOG.md`, `.editorconfig`, `.python-version` and a `.gitignore` that
  also ignores `.toft/`, and each `.env` and `.env.*` in any folder but the three that show what
  goes in one (`.env.example`, `.env.sample`, `.env.template`);
- `.vscode/`: `settings.json` (the `.venv` interpreter, Test Explorer on `tests/`, ruff
  formatting on save, notebooks on the project's venv, caches hidden), `launch.json`
  ("Attach to a debug run toft started", on 127.0.0.1 and the project's own debug port,
  where `storage.debug` waits, and debugging the current test file), `tasks.json` (buttons for lint, format, test,
  sync, lock, add and debug, each calling `toft` by name from your own PATH, outside the
  project's venv; add asks for the package, debug for the task) and `extensions.json`
  (Python, Pylance, Ruff, Jupyter).

Each kind adds its extras: a library a `py.typed` and a CHANGELOG with its first version; a
script a `[project.scripts]` command for the package's `__main__`; a prototype or an
experiment a first notebook; a benchmark a `benchmarks/` folder with one benchmark, run by a
`bench` task. Every file is UTF-8 with `\n` line ends, and none holds a secret: no `.env`,
no value in `launch.json`.

**The project is given no pointer to toft.** No file git keeps holds a path of the machine:
no toft command's path, no `TOFT_HOME`, no tenant. The buttons name the project and its tenant
(`--tenant`), and `TOFT_HOME` when it is set: `.vscode/tasks.json` is this machine's own, git-ignored
and left out of the first commit. A process running as you could still find toft on disk (its default home is `~/.toft`): real
isolation is the runtimes' job.

Creation ends with `git init` (without git's template, so the project has no hooks) and one
first commit of the files toft wrote, made with hooks and fsmonitor off. A folder already at
the scope's place keeps its files (the report lists them under `kept`), so **a project that you have**
comes in as a clone: `git clone URL` into the tenant's files, then `create` with its folder's name.
One that is a Python project already (it has a `pyproject.toml`, a `setup.py` or a `setup.cfg`) keeps
its own package: toft adds no `src/<package>/` and no test of one, as setuptools would then build that
one alone. Nor does it add `inputs/`, `outputs/` and `notebooks/`: setuptools refuses to build a project
that has more folders at the top than its package. The report's `note` says where toft found the package (`fxtools/`, `src/fxtools/`), or which
table of the `pyproject.toml` says it, or that its code is in a place of its own (`setup.py` with
`lib/`, a single module), or that toft sees none. A folder that holds a `setup.py` and no
`pyproject.toml` gets one that builds the packages that are there. **Its own settings stay the only
ones:** toft adds no pytest settings to it, and no ruff settings when it has some, in whatever file
(`pytest.ini`, `tox.ini`, `setup.cfg`, `ruff.toml`), so the tests that ran before still run. uv
installs what `[project]` says and nothing else, so for a project that names its packages in a
`requirements.txt` or for Poetry the `note` has the command that takes them over (`uv add -r
requirements.txt`, `uvx migrate-to-uv`; run it in the project's folder). A folder that already
holds a git repository keeps it, and gets no commit: the report's `note` has the command that adds
the files toft wrote, and those alone. `git add .` is never the advice: it would take a `.env` file
too. One that git neither has nor ignores is an `ENV_FILE_OPEN` warning, with the lines for
`.gitignore`, and one that git has already is `ENV_FILE_IN_GIT`; `project_update`, `project_status` and
a `toft storage git SCOPE add` or `commit` say that too. toft tells such a file by its name,
and never reads one. git and uv must be installed
(`NOT_INSTALLED`, with where to get them). A create that fails part-way leaves no scope row,
no folder and no `.git`.

### A copy of its source

Promote takes a project to personal as text, without its git history. Two parts do that:

- the hidden, child-only `storage.source SCOPE` gives the text of each file the project's **last
  commit** holds, as its value (`{path: text}`): read out of git's own objects, so nothing that is
  not committed is in it (`uncommitted` counts those files), and no hook and no filter runs. It
  leaves out, each with why (`left_out`): what is in `inputs/` and `outputs/` (data), a `.env` file
  (not `.env.example`), a link, a submodule, a pointer of Git LFS, a file over 5 MB, one that is no
  UTF-8 text, and a name Windows can't hold or that differs from another only in case.
  `executable` names the files that git marks as programs, as a copy's are plain ones. A project
  with no commit is `NO_COMMIT`, and one of over 5,000 such files or 20 MB `SOURCE_TOO_LARGE`;
- `storage.create`, given such a value with `kind="project"`, makes a project of exactly those
  files instead of the template's, with one commit of toft's own ("First commit"). Its
  `launch.json` gets the new project's debug port, and VS Code's buttons are written for this
  machine when the files' `.gitignore` leaves them out. The folder must hold nothing yet
  (`PROJECT_FOLDER_NOT_EMPTY`), and run history keeps no word of what was given.

### Running things in a project

`toft storage run SCOPE TASK [ARGS...]` runs a `[tool.toft.tasks]` entry in the project's
folder and venv; the words after the task are passed on. toft first runs its own sync,
`uv sync --python VERSION --project ROOT`, with the version from the project's
`.python-version` (`3.12` or `3.12.4`; anything else, or no file, is `BAD_PROJECT`), then
`uv run --no-sync --project ROOT -- COMMAND`. A sync that changes nothing isn't shown, though uv says
some sixteen lines of it (it takes the project itself out and puts it in again): the task's own output
comes first. As soon as it does anything else, all of uv's words are shown, as they come: a package
that goes in or out, a new `uv.lock`, a warning. A sync that fails is `SYNC_FAILED`, below all that uv
said, and no task runs.

A venv belongs to the folder it was made in: `pytest` and its other programs hold that folder's path,
and don't start anywhere else. So after `storage rename`, `storage move`, `storage restore --as` or a
renamed tenant, the next sync (`toft storage sync`, or the one before a task) makes the venv again, with
a line that says so (`the venv of kinds/books was made for another folder: making it again`). The
rename itself stays quick, and needs no network. When the venv can't be made again (no network, a
program that holds the old one), the old one stays, and a line says what may not start in it. Until
that first sync, `uv run pytest` in a terminal of your own fails too.

A git worktree belongs to its repository's folder in the same way (a coding agent makes them, in
`.claude/worktrees/`): after such a move it is "not a git repository" any more. The rename says which
ones (`GIT_WORKTREES_LEFT`) and the command that mends them all, for example
`toft storage git books -- worktree repair .claude/worktrees/fix-a`.

`lint` (S0), `format` (S1; `--check` is passed to the task) and `test` (S0) run their tasks
the same way: `toft storage test SCOPE -- -k name`. Every word after `--` goes to the task,
options too, and toft's own flags work anywhere before it:
`toft storage test SCOPE --json -- -k name`. With no task in a
terminal, `run` lists the tasks and asks which to run; elsewhere it is `TASK_REQUIRED`, whose
hint names them. An unknown task is `TASK_NOT_FOUND`, with the closest name, the
`[tool.toft.tasks]` line to add, and `toft storage project_update SCOPE`, which adds the
default tasks to a project made before it had them. A task that fails is `TASK_FAILED`; its output goes to
stderr as it comes, so `--json` keeps stdout for the result. Run history keeps the task and
its exit code, never the words passed on.

`toft storage git SCOPE ARGS...` (S1) runs the machine's git in the project's folder with
hooks and fsmonitor off. The first word must be git's command: an option there (`-c`, `-C`)
is `INVALID_PARAMS`, so nothing can switch the hooks back on. `push` and `pull` use your own
git setup (its credential helper, your SSH agent): toft stores no git credentials.

A project's own git config is not trusted: one copied in can name commands git runs
(`diff.external`, a filter's `clean`, `core.sshCommand`, a remote's `uploadpack` and the
like). Before each call toft lists that config, `config.worktree` and includes too, and that of
each submodule, checked out or not (listing runs nothing). It refuses with
`GIT_CONFIG_RUNS_COMMAND` when one sets a key that runs a command, or includes a file from
outside the project; the hint names the keys and how to remove them. Your global
git config stays yours. `diff`, `log` and `show` also get `--no-ext-diff --no-textconv`, and
git never climbs above the project's folder to a repository it sits in. A `.git` *file*
that points to a repository elsewhere is not checked beyond its config.

Every run toft starts in a project gets only main's system variables (`PATH`, `HOME`, the
locale, proxies and the like), with toft's venv and any folder holding a `toft` command taken
off `PATH`, `UV_NO_CONFIG=1`, and `TEMP`, `TMP` and `TMPDIR` in the tenant's
`temp/projects/<scope id>/`; then, for its tasks (`run`, `lint`, `format`, `test` and
`debug`, not `command`, git or uv), the project's `[tool.toft.env]`. A folder left off `PATH`
takes its other programs with it: when it held the uv or git toft found (with toft installed
as a uv tool, `~/.local/bin` holds both toft and uv), the run gets them through
`temp/projects/<scope id>/bin/` (a link where the system allows one, a copy otherwise), and
warns `PATH_FOLDER_DROPPED`, naming the folder. Keep toft's command in a folder of its own to
give runs the folder's other programs. (Git for Windows' `git.exe` finds its install from
its own place, so a copy of it does not run: keep toft out of git's folder.) uv's index
variables (`UV_INDEX_URL`, `UV_EXTRA_INDEX_URL`, `UV_INDEX`, `UV_DEFAULT_INDEX`, and a named
index's login, `UV_INDEX_<NAME>_USERNAME` and `_PASSWORD`) go only to toft's own uv calls,
never to a task or git. The output of every run toft starts in a project hides their values
and the proxies' (`HTTP_PROXY`, `HTTPS_PROXY`, `ALL_PROXY`; not `NO_PROXY`), each index
URL's path under its host too (a file uv fetches lies below it), and so do its error, its
log and run history. uv writes an index's URL into `uv.lock`, path and all (only a login is
dropped), so an index URL whose path holds what looks like a credential (a token known by
its shape, or a long random piece of letters and digits) is refused before uv starts
(`INDEX_TOKEN_IN_PATH`): give the login in the URL's user part
(`https://user:token@host/simple`) or as `UV_INDEX_<NAME>_PASSWORD`. As a backstop, after
each uv call toft searches `pyproject.toml` and `uv.lock` for the index's logins; it puts
both back as they were and fails with `UV_WROTE_SECRET` when it finds one.

**The project's code never sees the index.** toft's sync runs in steps: with main's index
variables, `uv sync --no-install-local` locks and installs every package but the project's
own (the project, its workspace members, its path sources), and `uv pip install` puts their
build backends (`[build-system] requires`, and `editables`) in the venv; then, with none of
them and offline, `uv sync --frozen --offline --no-build-isolation` builds and installs the
project's own packages, and drops the backends. So a build hook in the project never reads
the index's login. Two things still run with the variables: a dependency published only as
an sdist is built in the first step, and uv builds the project itself to lock it when its
metadata is dynamic (`dynamic = ["version"]`).

No `TOFT_*` variable, no
session token, no `VIRTUAL_ENV`, no `PYTHON*` and no `GIT_*` gets through. `ProjectConfig`
refuses an `env` or `secrets` name toft reserves (`TOFT_*`, `UV_*`, `PYTHON*`, `LD_*`,
`DYLD_*`, or one of the system variables) with `INVALID_CONFIG`, and a hand-edited
`pyproject.toml` that does the same is `BAD_PROJECT`. A project whose `[tool.toft.secrets]`
asks for secrets is `SECRET_NOT_APPROVED` until you approve them (see "A project's life").
The project never installs from the package store.

### Packages and uv

```sh
toft storage add work/fx polars 'httpx>=0.27'   # uv add, then sync
toft storage remove work/fx httpx               # uv remove, then sync
toft storage sync work/fx                       # the venv from uv.lock
toft storage lock work/fx                       # uv.lock from pyproject.toml
toft storage upgrade work/fx [polars]           # every package (or those named), then sync
toft storage outdated work/fx                   # installed and newest version of each
toft storage python_pin work/fx 3.13            # .python-version, then sync
toft storage uv work/fx -- export -o requirements.txt
```

| Operation | Tier | What uv runs |
|---|---|---|
| `add SCOPE PKG...`, `remove SCOPE PKG...` | S1 | `uv add` / `uv remove --no-sync`, then toft's sync. `--dry-run` lists what would change in `uv.lock` (`changes`: name, before, after) and changes nothing |
| `sync SCOPE` | S1 | toft's own sync, the same one a task runs first (see "The project's code never sees the index") |
| `lock SCOPE` | S1 | `uv lock` |
| `upgrade SCOPE [PKG...]` | S1 | `uv lock --upgrade` (or `--upgrade-package PKG` each), then toft's sync. `--dry-run` as for `add` |
| `outdated SCOPE` | S0 | `uv pip list --outdated` on the project's venv (`VENV_MISSING` before a sync), without the project itself: the index may have another's package of its name |
| `python_pin SCOPE PYTHON` | S1 | `uv python pin PYTHON` (`3.13` or `3.13.1`; uv refuses one outside `requires-python`), then toft's sync. A version no Python answers, installed or to download, is `PYTHON_NOT_FOUND` before anything changes; a sync that fails puts the old pin back |
| `uv SCOPE ARGS...` | S1 | any uv command that stays on the project (below) |

Each runs in the project's folder with the run's clean variables, `UV_NO_CONFIG=1` (so no
`uv.toml` of yours or the project's applies), the project's Python from `.python-version`,
and the package index from main's variables; never the package store. A package is a plain
requirement (`polars`, `'httpx>=0.27'`): a URL, a path, an option or toft itself is
`INVALID_PARAMS`. The report and run history keep uv's exit code, when it fails too; a uv
command that fails is `UV_FAILED` (`SYNC_FAILED` for the sync) with the code and uv's reason, redacted, and its
full output stays above and in the run's log. With no package in a terminal, `add` and
`remove` ask for one.

**`sync` goes by uv's records, not by the files.** A package of which only the files are gone, deleted
by hand or by a virus scanner, stays gone: the sync ends well, and the import fails. No command of
uv's (0.13) tells of it, so neither can toft. `toft storage project_reset SCOPE` makes the venv again
*(2026-12-30, ticket 99)*.

**A dry run puts the files back, even after a crash.** uv has no dry run for `add` and
`remove`, so toft runs uv on the project's own files and puts them back. Before uv starts,
it copies `pyproject.toml` and `uv.lock`, then a marker, into
`temp/projects/<scope id>/dry-run/`, and holds a lock there while it runs. Each file goes
back the way toft writes every file: written beside, then moved over (`os.replace`). If the
process dies before that, the next operation on the project puts them back before it reads
them. One that comes while the dry run still runs is refused with `DRY_RUN_RUNNING`.

**`storage.uv` runs uv on the project alone.** Its first word is a uv command (an option
there is `INVALID_PARAMS`), and toft adds the project and its Python where the command takes
them (`uv pip` acts on the project's venv). It may run `add`, `remove`, `lock`, `tree`,
`export`, `version`, `pip` (`list`, `show`, `freeze`, `tree`, `check`, `install`,
`uninstall`), `python` (`list`, `find`, `pin`, `dir`), `workspace` and `help`. `add`,
`remove` and `version` run with `--no-sync`, and `add` and `remove` then run toft's own sync
(unless you gave `--no-sync` or `--frozen`).
Anything else is `UV_COMMAND_REFUSED`, before anything starts: `uv tool`, `uv self`,
`uv cache`, `uv python install`/`uninstall`, `uv run` (use `toft storage run`), `uv venv`
and `uv sync` (use `toft storage sync`), `uv build` and a `uv pip install` of a folder or an
sdist of this machine (each would build the project's own code with main's index variables;
a wheel's path is fine), `uv pip compile`/`sync`, and a command toft does not know. So are
the options that reach beyond the project: an index (`--index-url`, `--index`,
`--find-links`; it comes from main's variables), `--emit-index-url` (it would copy the
index's login into a file), `--target`, `--prefix`, `--system`, `--user`, `--active`,
`--config-file`, `--keyring-provider`, requirement files (`-r`, `-c`), and any option toft
does not know. A path (`--project`, `--directory`, `--cache-dir`, `--python`, `-o`, a
package's path, `-e`) must stay inside the project, links followed; a `file:` URL is
refused, and a network URL (`git+https://...`) is allowed. A word holding a variable uv
would fill in (`${HOME}`, `$HOME`, `%USERPROFILE%`) is refused too, as it could lead anywhere.

**The project's own uv settings can't point uv elsewhere either.** Before each uv call, a
task's sync included, toft reads the project's `pyproject.toml` and `uv.toml` and refuses
with `UV_CONFIG_REFUSED`, naming the keys (never their values), when one sets an index
(`index-url`, `extra-index-url`, `find-links`, or a `[[tool.uv.index]]` other than one
naming an index main's variables give, by its URL without a login and its name, as `uv add`
writes it for a `UV_INDEX` or `UV_DEFAULT_INDEX`), `cache-dir`,
`python-install-dir`, `keyring-provider` or the like in `[tool.uv]`, `[tool.uv.pip]` or
`uv.toml`; when a `[tool.uv.sources]` entry is a path outside the project or a `file:` git or
url source; when a workspace member climbs out (`..`) or matches a link out of it; when a
dependency comes from a folder or file of this machine (`outpkg @ ../outpkg`, a `file:` URL:
a package of the project's own comes in through a `[tool.uv.sources]` path); or when any
value holds a variable uv would fill in (`${HOME}`). uv would skip most of these under
`UV_NO_CONFIG=1`, but sources and workspace members still apply, and a project that seems to
use an index it does not is better refused than surprising. `.venv`, `uv.lock` and `dist`
must be the project's own, not links out of it.

The same holds for every package of the project's own that uv reaches: each workspace member
and each `[tool.uv.sources]` path, then theirs, however deep. Each one's `pyproject.toml`, and
the `uv.toml` beside it, is held to the rules above before toft follows it further, and the
error names its file: `UV_CONFIG_REFUSED ... libs/a/pyproject.toml tool.uv.sources.lib`. Such
a package's paths start from its own folder, so `{ path = "../b" }` from `libs/a` is
`libs/b`: allowed, as it stays in the project, also once its links are followed.

**Each project is its own uv workspace.** The template writes `[tool.uv.workspace]` with
`members = []`, so uv never takes a `pyproject.toml` above the project as its workspace (and
writes the venv and `uv.lock` there). A project without that table, under a folder whose
`pyproject.toml` has a `[tool.uv.workspace]`, is refused with `UV_WORKSPACE_OUTSIDE`, which
names that file.

These run from an argv list, never through a shell, and only in a project: any other scope,
a runtime's included, is `NOT_A_PROJECT`. An archived tenant runs nothing in a project, lint
and test included, as they change its venv and caches. The shell completes project names and
each project's tasks, and `@last` names the last project the tenant touched (the artifacts
module fills it).

Trashing a whole project also discards `temp/projects/<scope id>/`: it holds only caches
and the tools folder, and a restore makes a new one. One that will not go (a program holds a
file in it) is a `PROJECT_TEMP_LEFT` warning, with the problem; the trash is still done, and
the sweep removes the folder once it is free (see "Temp scopes and the sweep").

The project's temp folder is made, and deleted, as temp scopes are: each folder through the
checked one above it, and nothing through a link. A link at `temp/` or `temp/projects/` that
leads elsewhere refuses a run with `PATH_OUTSIDE_SCOPE` before it starts, and a trash warns
`PROJECT_TEMP_LEFT` (`PATH_OUTSIDE_SCOPE`) without deleting through it; both fixes name the
link to remove.

The boundary prevents mistakes, not hostile code: a project's code runs as you, without a
sandbox.

### A project's life

```sh
toft storage approve_secrets work/fx            # the secrets its pyproject.toml asks for
toft storage debug work/fx test -- -k rates     # waits on 127.0.0.1 for VS Code to attach
toft storage project_status work/fx             # Python, packages, git, last lint and test
toft storage project_reset work/fx              # caches cleared, venv made again (--dry-run)
toft storage build work/fx                      # sdist and wheel into dist/
toft storage command work/fx -- python -m pip --version
toft storage open work/fx                       # VS Code, with its code command
toft storage project_update work/fx --dry-run   # the template's parts it lacks
toft storage context work/fx                    # copies of its designs and tasks, for agents
```

| Operation | Tier | What it does |
|---|---|---|
| `approve_secrets SCOPE [--confirm] [--seen NAME=PROFILE ...]` | S1 | approves the secrets `[tool.toft.secrets]` asks for |
| `debug SCOPE TASK [ARGS...]` | S1 | runs a task under debugpy, waiting for VS Code to attach |
| `project_status SCOPE` | S0 | Python, packages, outdated ones, git branch and changes, the last lint and test |
| `project_reset SCOPE [--dry-run]` | S1 | clears the caches and makes the venv again from `uv.lock`; the old one stays until the new one is whole |
| `build SCOPE` | S1 | `uv build` into `dist/` |
| `command SCOPE ARGV...` | S2 | main's escape hatch: one program in the project's folder, recorded |
| `open SCOPE` | S0 | opens the project in VS Code |
| `project_update SCOPE [--dry-run]` | S1 | adds the template's parts the project lacks |
| `context SCOPE [--dry-run]` | S1 | writes its context package: read-only copies of what is linked to it |

**Secrets reach a project only through runs toft starts.** The project's `pyproject.toml`
names what it needs, a variable prefix and a vault profile each:

```toml
[tool.toft.secrets]
ERP = "erp-prod"
```

`approve_secrets` shows each prefix and profile and asks in a terminal (`[y/N]`); elsewhere
it needs `--confirm` (`CONFIRM_REQUIRED`, whose hint gives the command), and any answer but
yes changes nothing (`NOT_APPROVED`). The approval is of the table as it is: the report lists
the approvals `added` and `removed`, a changed profile in both, and approving it again
unchanged asks nothing. A page or a script that showed the table first gives what it showed
(`--seen ERP=erp-prod`, once for each): when the file asks for anything else by then, nothing is
approved (`SECRETS_CHANGED`). The project's own code can edit its `pyproject.toml`, so a changed
table needs approving again: until then its tasks are `SECRET_NOT_APPROVED`, naming each
prefix that changed. **Anything able to run toft in main can approve secrets**: a script, a
notebook or a coding agent running as you included. toft keeps the approvals in the storage
catalog, by the project's id. A profile this session can't use (`PROFILE_NOT_FOUND`, with
the closest name, `PROFILE_ARCHIVED`, or `PROFILE_WRONG_ENVIRONMENT`) is approved all the
same, with a warning saying so; a task then refuses it before its sync, with the same code.

A task (`run`, `lint`, `format`, `test`) and a debug run then get the approved secrets as
variables of that run alone, from the vault: `<PREFIX>_<SETTING>` for each of the profile's
settings and `<PREFIX>_SECRET` for its secret (`ERP_HOST`, `ERP_SECRET`). toft's own sync
before the task never gets them. The run's output, its error, its log and run history hide
each `<PREFIX>_SECRET`; a profile's settings (a host, a port) are not secrets. toft never
writes a secret into the project's files: no `.env`, no value in `launch.json`. A session
without the vault runs no task that asks for secrets (`NOT_AVAILABLE`).

**`debug`** runs the task as a task runs, under
`python -m debugpy --listen 127.0.0.1:PORT --wait-for-client`, with the project's approved
secrets: a task whose command starts with `python` gives debugpy the rest of its words, and
any other (`pytest`) runs as the module of its name (`-m pytest`). debugpy waits on
127.0.0.1 alone, never on another address of the machine. PORT is the project's own, chosen
once when the project is made (at random from 20000-29999, never one another project of the
tenant has), kept in the catalog and written into its `launch.json`, whose "Attach to a debug
run toft started" connects there; so two projects debug at once, and one's Attach never
joins the other's run. `--port N` waits on another port (1024-65535). debugpy asks no
password: while a run waits, any program of yours can attach to it. A port already taken is
`DEBUG_PORT_BUSY`, before anything starts, and so is one taken in between (two debug runs
started together): debugpy then says it can't listen. The run and its exit code are
recorded; a run that fails is `TASK_FAILED`, whose hint says to add debugpy only when the
project's venv lacks it. The template's dev group holds debugpy.

**`project_status`** reads the project's own files each time (`.python-version`, the venv's
`pyvenv.cfg`, `uv.lock`, git), so it stays right after you add a package from VS Code's
terminal. The outdated packages come from `storage.outdated`, and the last lint and test
results (their run, exit code and when they ended) from the runs toft started. What it
can't read is a warning, not a failure: `VENV_MISSING` before a sync, `NOT_LOCKED` with no
`uv.lock`, git's problem (`NOT_INSTALLED`, `NOT_A_REPOSITORY`, `GIT_CONFIG_RUNS_COMMAND`). It runs nothing a
project's git config names. A submodule at another commit is a change, and so is a changed file in its
folder. Where a submodule's own config names a command that git would run, its folder is not looked
into, and a warning says so (`GIT_CONFIG_RUNS_COMMAND`).

**Looking at projects.** Five hidden operations read projects for a page of the console. They write
nothing, record no run and ask nothing of the network: which packages have newer releases is what
the last `storage.outdated` said, with its time (the catalog's `project_outdated`), and git runs
with its optional locks off.

| Operation | What it gives |
|---|---|
| `projects [--brief]` | The level's projects: kind, purpose, Python, how the last lint and test ended, the parts of the template each lacks. The files of four projects are read at a time. One with a file that can't be read, or whose `pyproject.toml` has a value of another type than it should (`[[tool.toft.tasks]]`), has its `problem`, which names the file and the place in it, and is in the list all the same. `brief`: only what toft keeps of each, and no file of a project is read. |
| `projects_git` | Where git stands in each: the branch, a merge or a rebase that goes on (`doing`), how many files changed, and why the changed files in a submodule are not among them (`unseen`; null when they are). Git is asked of four projects at a time. |
| `project_look SCOPE` | One project: what `project_status` says, and its tasks, the secrets it asks for (each a variable's prefix, its profile's name and whether it is approved), its debug port, and the first 200,000 bytes of its README. Of the changed files 500 are named, and all counted. |
| `project_files SCOPE [--dir FOLDER] [--limit N]` | One folder of it, its folders first: 500 entries unless asked for more (5,000 at most), of how many (`total`). `.git`, `.venv`, other folders that can be built again and what git ignores are left out and counted (`left_out`); asking for `.git`, a venv or a cache is `FOLDER_LEFT_OUT`. A link is listed as one, and one that leads out of the project says so and does not open. |
| `project_place SCOPE` | What is at the place of a project that is not made yet: whether a folder is `there`, how much it `holds`, and whether it is a `git` repository. `create` takes such a folder over. A name that `create` refuses is refused here, with the same code. |

**Ending what runs.** A call that waits for a project's program (a task, `test`, `debug`, uv, git) is
ended with `runs.cancel` from another session of the same process, as a page of the console does. The
program ends with whatever it started: on Windows uv starts a project's command as a program that
would go on without it, so each runs in a job object of its own from its first moment
(`toft.dispatch.outside_programs.Together`), and ends at once. Elsewhere it is told to stop first.

- **The project is as it was.** When uv is ended while it changes the project, by a cancel or by
  Ctrl-C, toft puts `pyproject.toml`, `uv.lock` and `.python-version` back (`putback.py`). A file that
  you changed meanwhile stays, and a line in the log says so. A package that uv had half installed or
  half taken out is taken away, so that the next sync puts it in (`halfway.py`). When toft's own
  process dies too, a dry run or a reset is made good by the next operation on the project.
- **git leaves no lock of its own.** `.git/index.lock` of a git that was ended is deleted. One that was
  there before, or that another git holds, stays: `GIT_FAILED` then names it, and says what to do. The
  lock of the maintenance that git starts by itself (`objects/maintenance.lock`) is none of these: it
  holds up no git, and toft leaves it.
- **What can't be made good is not ended** (`NOT_CANCELLABLE`): a change of a runtime, `uv version`,
  the building step of `build`, `format` and `lint --fix`, and every git command but `add`, `fetch`,
  `push` and those that only read. Ctrl-C in a terminal still ends them.
- **What a project's own task wrote stays.** toft can't know what that was.
- **A program may leave its job object** when it asks to (`CREATE_BREAKAWAY_FROM_JOB` on Windows, a
  session of its own elsewhere). It then goes on after a cancel, as it does after Ctrl-C.
- **When toft's own process is killed** (a kernel that crashes, the console ended from the Task
  Manager), Windows ends the program with it. Elsewhere it goes on: a debug run waits for VS Code,
  and holds its port (`DEBUG_PORT_BUSY`). Attach from VS Code and stop it there, or end it by its
  process id: `lsof -i :PORT`, then `kill ID`.

**uv, git and VS Code are reached in one place**, `toft.dispatch.outside_programs`: `find` tells where one is, `run` runs
one to its end, or until it is told to end, and `ask` asks it one short question. Code in storage goes
through `outside_programs.current()` and never starts one itself; a runtime's worker (`procs.start`) and VS
Code's window (`toft.core.jupyter.launch`) are started elsewhere, as they go on. `projects.spawn` takes
the secrets out of what a program prints, above it. A test says what uv, git or `code` do with
`toft.testing.FakePrograms`, which the `programs` fixture of `tests/unit/storage` puts in their place;
what it says nothing of is this computer's own.

**`project_reset`** removes `.pytest_cache`, `.ruff_cache` and every `__pycache__` (a link named as one
is removed as itself, never followed), moves `.venv` to the project's temp folder, and runs toft's own
sync, which makes the venv from `uv.lock`. Once the new venv is whole the old one is deleted; when it
can't be made (no network, a mistake in `uv.lock`) or the call is ended, the old one is put back
(`rebuilding.py`). `--dry-run` lists them and removes nothing. A cache that it can't remove, or a venv
that it can't move, stops it with `RESET_BLOCKED`, before the sync, saying why (a file still open, as
VS Code's Python on the venv holds one; a file it may not delete) and how to free it. **`build`** runs
`uv build ROOT --out-dir ROOT/dist --offline --no-build-isolation` on the project's venv
during toft's sync, while the build backends are in it: the project's own code builds
without main's index variables. Its report lists the files it wrote. A project with no
`[build-system]` is `BUILD_SETTING_MISSING`. **No archive with a `.env` file in it is kept**
(`ENV_FILE_IN_BUILD`): a build backend goes by rules of its own, and what it makes is given to others.
toft looks at the names in what the build wrote, deletes an archive that holds such a file, and says
which it was and what keeps it out.

**`command`** is main's escape hatch (S2): one program, found by its name on the run's PATH
(the clean one: toft's folders are off it, so `toft` is `COMMAND_NOT_FOUND`) or by a path in
the project (`tools/fix.cmd`; a path out of it is `COMMAND_REFUSED`). It runs in the
project's folder with the clean variables, and neither the project's `[tool.toft.env]` nor
its secrets, straight from an argv list (no `uv run`, no shell). A name is looked up only in
the PATH's own folders: a relative entry, one holding a variable nothing filled in (`%TOOLS%`)
and a drive-relative name (`C:x`, in main's current folder) never find one. uv stays on its
PATH, so `command -- uv ...` goes around `storage.uv`'s refusals: that is why it is S2. Run history keeps the
program's name and exit code, never its words; a program that fails is `COMMAND_FAILED`.

**`open`** runs `code .` in the project's folder, giving VS Code main's variables but toft's
own (`TOFT_*`, a session's token among them) and main's venv (`VIRTUAL_ENV`, `UV` and `UV_*`,
and its folders on `PATH`), so VS Code's terminals and Python find the project's venv, not
main's. VS Code is your tool, and its buttons call your `toft` by name: when main's venv held
the only one on `PATH` (as under `uv run toft`), `PATH` starts with a folder holding that
launcher alone, `temp/projects/<scope id>/launcher` (no python, no pip). With no `toft` to
give, VS Code still opens, with a `TOFT_NOT_ON_PATH` warning. Without `code` it is
`NOT_INSTALLED`, with how to put it on PATH; every other operation works without it. A `code`
that can't start, does not end within 120 seconds, or fails is `OPEN_FAILED`, saying which.

**`project_update`** adds only what is missing: the build setting (naming the project's own package;
not where toft sees none), the `dev` group, the
ruff and pytest settings, the default tasks, `tests/` (its first test only when
`src/<package>/` is there), each missing `.vscode/` file, `AGENTS.md` and `CLAUDE.md`, the
`.gitignore` line of a `tasks.json` that names this machine, and the lines that keep `.env` files
out of git (`.env ignore lines`; a project made before 2026-12-29 lacks them). It asks git
whether another rule covers one already, such as `*.env`, and adds only what is not covered. These
go to the top of the file, after its first comment: git goes by the last rule that fits, so whatever
your own lines let in stays let in, and is said by its name (`ENV_FILE_OPEN`).
**It adds no setting where you have one**, in whatever file it is, and no pytest settings to a project
that was there before toft: `testpaths` would leave out the tests that lie outside `tests/`, and a
failing one would no longer show. The report's `left_out` names each such part, and why. A project that
toft made and that has tests elsewhere by now gets the settings without `testpaths`.
What it adds is the template's own text. It never changes a line the project has: a key goes at
the end of its table, a table at the end of the file, in the file's own line ends, and a file only
where there is none. One thing it does change: **the names in VS Code's buttons that are toft's own**
(`buttons` in the report). Each calls the project by its scope and tenant, and one made before
2026-12-30 names no tenant while there is only one. A rename, a move and a restore under another name
set them too, so that "toft: add" never goes to another project that has the old name by now; `storage
doctor` lists the buttons that do (`project_buttons`). A button is toft's when it is called so
(`toft: lint`), runs `toft`, and its words up to the project's name are toft's; what else you wrote in
it stays. One in which you put an option before the name (`storage add --dry-run shop`) is yours: you
change its name yourself. In a project whose git has `tasks.json` from before, the names show as a change: `toft
storage git SCOPE -- rm --cached .vscode/tasks.json` has git forget the file. An existing `launch.json` or `tasks.json` gets the template's entries it lacks (the
"Attach" configuration, the "toft: debug" button and its `task` input, found by name) after
its last entry, in its own indentation; your own entries and edits stay as they are. Each
addition is read back: a part that can't be added without changing a line (its table written
inline or with dotted keys) is listed under `by_hand`, with an `UPDATE_BY_HAND` warning. VS
Code allows comments in its files; toft reads plain JSON, so a `launch.json` or `tasks.json`
with comments is `BAD_PROJECT`, with what to add by hand (the doctor lists it as a gap). It
commits nothing; review it with `toft storage git SCOPE -- diff`. `--dry-run` lists what it
would add and writes nothing.

**`context`** writes a project's context package into its git-ignored `.toft/docs/`, for the
coding agents that work in it: they read the project's folder and nothing of toft.

```text
.toft/docs/README.md      what there is, and what was left out and why; it is written last
.toft/docs/designs/       a file for each design, named after its title in kebab case
.toft/docs/decisions/
.toft/docs/documents/     every other kind
.toft/docs/tasks.md       the open tasks, each with its description and its open subtasks
```

- **What is copied** is what is linked to the project, whichever way the link leads: `implements`
  to its design, `part_of` from a task. What only `mentions` it is counted and not copied. What is
  archived or superseded is named and not copied; what is in the trash is not named at all.
- **What is personal's is not copied into a tenant's project unless you pick it.** The answer names
  the documents and tasks of personal's that are linked to the project, or to a design it implements
  (`CONTEXT_PERSONAL_LEFT_OUT`; with `--json` as `personal_left_out`). The folder says only how many
  there are, and has no title of one, in a link neither. The original of a copy that `toft use` made
  is not among them, as the tenant has its text, unless you linked the two yourself.

  ```sh
  toft storage context orders --bring "My notes on SCN"       # and again at each refresh
  toft storage context orders --take-out "My notes on SCN"    # its copy goes
  ```

  Each takes a title or an id, more than once, and the shell completes them. toft keeps the choice
  in its own catalog, for this project. One that is linked later is not in it. A copy says in its
  first lines that it is personal's. In a project of personal's own everything linked is copied.
- **The texts are those of the documents' pages**, a draft too, which the copy says. What looks like
  a secret in one is hidden in the copy, with the `CONTEXT_SECRETS_HIDDEN` warning.
- **Run it again to refresh them.** Every file is written anew, and those of what is linked no more
  go. toft never reads them back, so an edit there is lost, which the first line of each says. By
  that line toft knows its own files; any other file there stays, with a warning.
- **Read-only** is a mark on each file (on Windows its read-only attribute), so that an editor says
  so before you type into a copy. Whoever may write in the folder may take it off: it is no lock.
- **It takes** 200 documents, 500 open tasks and 20 MB of text; the rest is named, with the
  `CONTEXT_CUT` warning.

- **git ignores the folder** by the `.toft/` line of the template's `.gitignore`. When a project has
  no such line, `CONTEXT_NOT_IGNORED` says which to add; the file is yours, so toft leaves it.

A new project has the folder with a `README.md` that says how to fill it. "Start a project" on a
design's page fills it at once.

## Config

`StorageConfig` holds what every module's config holds (`scope`, `catalog`), and:

| Field | Default | What it is |
|---|---|---|
| `trash_days` | 7 | `gc` empties what went to the trash this many days ago or before. |
| `max_copy_bytes` | 10 GiB | `copy_in` refuses a copy bigger than this (`COPY_TOO_LARGE`). |
| `copy_warn_bytes` | 1 GiB | `copy_in` asks in a terminal before a copy bigger than this. |

```python
import toft
from toft.storage.configs import StorageConfig

with toft.init(tenant="acme", storage=StorageConfig(max_copy_bytes=50 * 1024**3)) as s:
    s.dispatch("storage.copy_in", scope="work", source="D:/exports/big.parquet")
```

## Errors

| Code | When |
|---|---|
| `INVALID_NAME` | A scope name, or a name in a path, breaks the rule. |
| `SCOPE_NESTED` | A scope would sit inside another, or above one. |
| `SCOPE_EXISTS` | The name is taken (by a scope, or a file or folder at its place). |
| `SCOPE_NOT_FOUND` | No scope has the name; the hint has the closest one, says a module's scope is made on its first write, or that `runtimes` is a plain folder. |
| `SCOPE_FOLDER_MISSING` | A write into, or a `browse`, `rename` or `move` of, a scope whose folder was deleted or moved by hand (a warning of `show --size`, and of `mark` for a lake; a doctor finding). toft never makes it again: put it back, make an empty one, or trash the scope. Only a module's own scope comes back empty, with the module's next write. |
| `FOLDER_UNREADABLE` | `browse` of a folder the system does not let toft list, or `trash` of one, or of a scope or folder with one in it: nothing moves. The hint has the command that opens it. |
| `FOLDER_CLOSED` | `storage doctor`: you may not look into a scope's folder, as when a toft in a terminal opened "as administrator" made it. The hint has the command that gives it back. |
| `SIZE_INCOMPLETE` (warning) | `show --size` could not read every folder: the size is what the rest takes. |
| `SCOPE_RESERVED` | The name is a module's own scope, or `runtimes` or a name in it (only runtimes and the store sit there). The hint offers only names that would be taken. |
| `KIND_RESERVED` | `create` of a `temp` scope, or of a `runtime` or `store` scope by anyone but the runtimes module. |
| `KIND_FIXED` | `mark --kind`: a scope's kind never changes. |
| `SCOPE_OWNED` | A write inside a scope, or a rename, move or trash of a module's scope, that is its owner's alone; a trash of a runtime or the store, or of a path in one, by anyone but the runtimes module. |
| `RUNTIME_MANAGED` | A write in a runtime or the store (`storage.path --write`), `mark` of one, or a folder in `runtimes/` made, moved or trashed by anyone but the runtimes module: storage's own runtime operations alone change them. |
| `NOT_A_RUNTIME` | A runtime operation given a scope that is no runtime (or, for `env_download`, not the store). |
| `NOT_A_CHECKOUT` | A runtime operation while main does not run from a source checkout. |
| `BAD_PROCESSOR` | A plugin's `pyproject.toml` uv can't read: every operation that builds or changes a runtime refuses before anything changes. |
| `STORE_NOT_FOUND`, `STORE_BUSY`, `BAD_STORE_TOML` | The package store is not made yet; another process fills it; its `store.toml` can't be read. |
| `BAD_RUNTIME_TOML`, `FEATURE_UNKNOWN`, `NOT_IN_RUNTIME`, `PLUGIN_NOT_INSTALLED` | A runtime's definition can't be read; a feature names no plugin or extra in the checkout (the hint has the closest); what `env_remove` or `env_test` names is not in the runtime. |
| `ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `HASH_MISMATCH`, `UV_FAILED` | Features that can't be installed together; packages the store lacks and the index can't give (the hint names `toft runtimes download` and the proxy and index variables uv reads); a download that does not match its hash (none is kept), or a wheel in the store that changed after it was checked (nothing is installed); any other uv failure. |
| `UV_TOO_OLD` | A change of a runtime with a uv before 0.13, which can't read the store. The message has the version there is, the hint how to update it. Nothing changed. |
| `FEATURE_GONE` | (warning) A runtime held a plugin, or an extra of one, that the checkout has no more: it was built without it. |
| `RESOURCE_BUSY`, `RESET_FAILED` | `env_reset` could not delete a file in the runtime: one held open (close the session using it, then reset again), or another reason. |
| `RUNTIME_NOT_BUILT`, `RUNTIME_STALE`, `DOCTOR_FAILED`, `TESTS_FAILED` | A runtime with no `.venv` yet; one that no longer matches the checkout; a worker doctor that gave no answer; a plugin's tests that failed (the hint says where their output is). |
| `TEMP_SCOPE_GONE`, `NOT_A_TEMP_SCOPE`, `OTHER_TENANT_TEMP_SCOPE`, `SPAWN_FAILED` | `env_spawn`'s temp scope is gone (run the call again), is no temp scope, or is another tenant's; the runtime's Python can't start (run the call again: the machine may have been out of memory; then rebuild the runtime). |
| `PYTHON_NOT_SUPPORTED` | Windows: this Python creates processes in a way this toft doesn't know (a later 3.12 than it was tested with), so no runtime starts. Update toft, or run it with an earlier Python 3.12. |
| `LAKE_READ_ONLY` | A write inside a lake by anyone but the dataset module. |
| `ALIAS_TAKEN`, `INVALID_ALIAS`, `NOT_A_LAKE` | A lake's alias is taken, invalid, or given to another kind. |
| `LAKE_FOLDER_NOT_EMPTY` | A lake created where files already are. |
| `PATH_OUTSIDE_SCOPE` | A path that leaves its scope (`..`, a root, a drive, a link out). |
| `PATH_READ_ONLY`, `PERSONAL_READ_ONLY` | A write through a path given to read, or into personal from a tenant session. |
| `FILE_NOT_FOUND` | `trash` of a path that is not there; the hint has the closest name; a staged file that is gone; the source of `copy_in` that is not there, or can't be (a pattern, a name of 300 letters). |
| `FILE_EXISTS` | `write_file`, `mkdir` or `copy_in` onto a file that exists (`--if-exists fail`); the hint has free names. |
| `FILE_READ_ONLY` | Windows: a write or a copy with `--if-exists overwrite` onto a file marked read-only, or onto many; a `project_update` that would change one. |
| `NOT_A_FOLDER` | A file sits where a folder of the path must be; the message names it. Or `browse` of a file. |
| `NOT_STAGED` | `staged` is not a file in one of the session's temp scopes (its own, or a finished job's it took over). |
| `PATH_TOO_LONG` | The system finds the path too long; the hint says how to turn on long paths. No folder is left behind. Of a program that can't start (uv, a runtime's Python) it names a shorter `TOFT_HOME` alone, as Windows starts none from such a path, whatever its setting *(2026-12-30, ticket 99)*. |
| `CLASSIFICATION_BLOCKED` | Data stricter than the scope; pass `--allow-classification LEVEL` or raise the scope. |
| `NOT_A_FILE` | `copy_in` of a pipe or a device, or a folder holding one. |
| `SOURCE_NOT_READABLE` | `copy_in` could not read a source file: no permission. |
| `COPY_TOO_LARGE` | The copy is over `StorageConfig.max_copy_bytes`, or grew past it while it was copied. |
| `COPY_NOT_CONFIRMED` | The size prompt was not answered `y`; nothing was copied. |
| `COPY_STAGING_LOST`, `COPY_ROLLBACK_INCOMPLETE` | The staged copy changed during the copy; a failed merge could not put every file back (the hint says where the originals are). |
| `GIT_WORKTREES_LEFT` | (warning) `rename`, `move` or `restore --as` of a project with git worktrees, which don't find it at its new place. The hint has the command that mends them. |
| `REPOSITORY_LEFT_OUT` | (warning) `copy_in` of a folder left its `.git` out. The hint takes a project over with its history. |
| `MOVE_NEEDS_OUTSIDE_SOURCE`, `MOVE_INTO_TEMP`, `MOVE_SOURCE_HAS_LINKS` | A move of `SCOPE:PATH`, into a temp scope, or of a link or a folder holding one. |
| `MOVE_NOT_PERMITTED` | A move's rename was refused, or its source folder can't be read; nothing moved. |
| `MOVE_VERIFY_FAILED`, `SOURCE_CHANGED` | A move across disks found its copy unlike what it read, or the source changed meanwhile; the original is untouched. |
| `ORIGINAL_KEPT` (PARTIAL) | A move's copy is in place, but the original (or part of it) could not be deleted. |
| `MODE_NOT_CHANGED` (warning) | On POSIX, a moved file's group and other write bits could not be cleared. |
| `TRASH_NOT_FOUND` | `restore` of an id the trash does not hold (or one gc is emptying); the hint has the closest id. |
| `TRASH_LINKED` | `restore` found a link or junction in the trash where toft put none (the slot, its `data`, its `origin.json`); remove the link itself. |
| `RESTORE_CONFLICT` | `restore` to a place that is taken again; the hint has a free `--as NAME`. |
| `LAKE_NOT_FOUND` | `restore` of a lake's table whose lake went; restore the lake first. |
| `TRASH_NOT_EMPTIED` (warning) | `gc` left an item, or part of one, and says why: mostly another program holds a file of it open. The next gc removes it. |
| `FILE_IN_THE_WAY` | A file sits where a scope's folder, or a group above it, would be. |
| `RESOURCE_BUSY` | A file to move is open in another program; nothing moved. |
| `TEMP_MANAGED` | `mark`, `rename`, `move`, `trash` or `path` of a temp scope by its owner. |
| `NOT_A_TEMP_SCOPE` | `temp_discard` of a scope that is no temp scope. |
| `SESSION_MISMATCH` | A temp operation for another session than the Dispatcher's. |
| `SESSION_CURRENT` | `temp_finish` of the session itself. |
| `SESSION_ONLY` | `temp_sweep` or `temp_hold` dispatched by a module. |
| `SESSIONS_MODULE_ONLY` | `temp_finish` or `temp_release` by any caller but the sessions module. |
| `SESSION_LIVE` | `temp_finish` of a session whose lock is held, or `temp_take_over` of a temp scope of one: it is open, or being finished, here or in another process. |
| `JOB_NOT_ENDED` | `temp_take_over` of a temp scope of no job that ended and waits to be finished in this tenant and environment. |
| `NOT_FOR_CALLER` | `temp_take_over` by any module but runtimes. |
| `SESSION_IN_USE` | The session's lock is held by another process (a session copied there). |
| `TEMP_NOT_CREATED` | The temp scope's folder could not be made. |
| `TEMP_LOCK_FAILED` | A lock file in `temp/` could not be opened (a doctor finding too, for one that is no file or is read-only); the message names it (a session's, `temp/sessions/<session>.lock`, or `temp/leftovers.lock`). A session that can't take its own does not open; a sweep warns, leaves what the lock guards, and goes on; a job whose temp scope is behind it waits. |
| `TEMP_NOT_REMOVED` | A warning: a temp scope stayed (`TEMP_BUSY`, `TEMP_ACCESS_DENIED`, `PATH_OUTSIDE_SCOPE`, `TEMP_BAD_NAME`, `TEMP_READ_ONLY_LINK`, `TEMP_DISCARD_FAILED`). |
| `TEMP_LINKED` | A doctor finding: a folder of `temp/` is a link that leads elsewhere. |
| `TEMP_BACKLOG` | A doctor finding: the sweep when a session opened ran out of time; the rest waits for the next sweep. |
| `TEMP_BACKLOG_NOT_NOTED` | A sweep's warning: it could not write or remove `temp/backlog`. |
| `TEMP_LEFTOVER` | A doctor finding: something no row owns is still in `temp/scopes/` or `temp/projects/` (or `temp/inline/` is). |
| `MOVE_STRANDED` | A trash, a restore or a new name whose rows could not be written (a full disk), and that could not be undone. The next command finishes it. |
| `LAKE_FOLDER_MOVED` | A doctor finding: a lake's folder is not where it was, and lies in another folder of `files/`; move it back. |
| `LAKE_TOML_DRIFT` | A doctor finding: a lake's `lake.toml` is missing or out of step. |
| `LAKE_TOML_LINKED` | A doctor finding: a lake's `lake.toml` leads out of the lake through a link. |
| `NO_COMMIT`, `SOURCE_TOO_LARGE` | `source` of a project that has no commit, or of more files than can be looked through. |
| `PROJECT_FOLDER_NOT_EMPTY` | `create` of a project from given files, at a folder that holds some already. |
| `NOT_A_PROJECT` | A project operation on a scope of another kind, a runtime's included. |
| `NOT_INSTALLED` | git, uv or (for `open`) VS Code's `code` is not on PATH; the hint says where to get it. |
| `INVALID_CONFIG` | A `ProjectConfig` breaks a rule: a reserved `env` or `secrets` name, a bad task. |
| `BAD_PROJECT` | The project's `pyproject.toml` is gone, is no TOML (the message has the line, the hint the table that it is in), has something else where toft reads a table, has over 100 tables or lists in each other (uv reads some 80), begins with a byte order mark that its build can't read, or breaks a rule of `[tool.toft]`; its `.python-version` is missing or holds no single version, or (`project_update`) its `launch.json` or `tasks.json` is not plain JSON. |
| `TASK_REQUIRED`, `TASK_NOT_FOUND` | No task given, or one the project lacks; the hint names its tasks. |
| `SYNC_FAILED` | toft's `uv sync` could not make or sync the project's venv; the message has uv's exit code and reason, its full output is above, and no task ran. |
| `PYTHON_NOT_FOUND` | `python_pin` was given a version no Python answers, installed or to download; nothing changed. `toft storage uv SCOPE -- python list` lists them. |
| `UV_FAILED` | A uv command exited with an error; the message has its exit code and reason, its full output is above. |
| `UV_COMMAND_REFUSED` | `storage.uv` was given a command or option that reaches beyond the project; nothing started. The hint names what it may run. |
| `UV_CONFIG_REFUSED` | The project's `pyproject.toml` or `uv.toml`, or a member's or path source's, points uv beyond the project; the message names each file and key. |
| `INDEX_TOKEN_IN_PATH` | An index URL in main's variables holds what looks like a credential in its path, which uv would write into `uv.lock`; nothing started. Give the login in the URL's user part or as `UV_INDEX_<NAME>_USERNAME` and `_PASSWORD`. |
| `UV_WROTE_SECRET` | uv wrote an index's login into `pyproject.toml` or `uv.lock`; toft put both back as they were. |
| `DRY_RUN_RUNNING` | A dry run is running on the project, and its `pyproject.toml` and `uv.lock` are not back yet. Wait for it to end, then run again. |
| `UV_WORKSPACE_OUTSIDE` | uv would take a `pyproject.toml` above the project as its workspace; the hint names it. Add `[tool.uv.workspace]` with `members = []` to the project. |
| `VENV_MISSING` | `outdated` or `uv pip` before the project has a venv; `toft storage sync SCOPE` makes it. |
| `UV_OUTPUT_UNREADABLE` | `outdated` could not read uv's list (a uv older than 0.13?). |
| `TASK_FAILED`, `GIT_FAILED` | The task or git exited with an error; its output is above. When git found a lock file in the way (`.git/index.lock`), the hint names it: close the program whose git runs in the project, or delete the file when none does. |
| `EDITED_MEANWHILE` | You changed `pyproject.toml` while a dry run had uv write in it. Your change stays, with what uv wrote beside it: take out what you did not write, then run it again. |
| `PROJECT_TEMP_LEFT` (warning) | `trash` of a project could not remove its `temp/projects/<scope id>/` (the message says why); the sweep removes it once it is free, or the fix names the link to remove. |
| `PATH_FOLDER_DROPPED` (warning) | A folder of your `PATH` holds a `toft` command, so runs in a project don't get it; uv and git still reach them. |
| `GIT_CONFIG_RUNS_COMMAND` | The project's own git config, or a submodule's, sets a key that runs a command, or includes a file from outside the project; the hint names the keys. |
| `SECRET_NOT_APPROVED` | The project asks for secrets that are not approved as they are now; the message names each prefix, the hint gives `toft storage approve_secrets SCOPE`. |
| `SECRETS_CHANGED` | `approve_secrets --seen` of a table that is another one by now; nothing was approved. Look at it again, then approve what it asks for. |
| `CONFIRM_REQUIRED`, `NOT_APPROVED` | `approve_secrets` off a terminal without `--confirm`; any answer but yes. Nothing changed. |
| `NOT_AVAILABLE` | A task asks for secrets in a session without the vault. |
| `SECRET_ENV_INVALID` | The vault answered with a variable outside the project's prefixes (a bug); nothing ran. |
| `DEBUG_PORT_BUSY` | Something holds the port `debug` waits on (another debug run?), checked before it starts and read from debugpy's output after; wait on another with `--port`. |
| `RESET_BLOCKED` | `project_reset` could not remove a cache or move the venv out of the way (a program holds a file in it, or toft may not delete one); the message says which, nothing was synced. |
| `RESET_RUNNING` | The project's venv is being made again (a reset, or the first call after its folder moved), and is not whole yet. Wait for it to end, then run again. |
| `OLD_VENV_LEFT` (warning) | The new venv is there, but the old one could not be deleted from the project's temp folder. It is out of the project and only takes room; the next reset deletes it. |
| `BUILD_SETTING_MISSING` | `build` of a project with no `[build-system]`; `project_update` adds it, or, where toft can't tell what the package is, the hint has the lines to write yourself. |
| `ENV_FILE_IN_BUILD` | `build` made an archive with a `.env` file in it, which toft deleted; the hint says what keeps the file out. As a doctor finding: an older archive in `dist/` holds one, and is still there. |
| `COMMAND_NOT_FOUND`, `COMMAND_REFUSED` | `command` was given a program not on the run's PATH or in the project, or a path out of the project. |
| `COMMAND_FAILED` | The program `command` ran exited with an error; its output is above. |
| `OPEN_FAILED` | VS Code's `code` command could not start, did not end, or failed; open the folder from VS Code. |
| `TOFT_NOT_ON_PATH` (warning) | `open` found no `toft` for VS Code's buttons: run `uv sync --all-packages --extra all` in toft's checkout, then open the project again. |
| `NOT_LOCKED` (warning) | `project_status` of a project with no `uv.lock`. |
| `NOT_A_REPOSITORY` (warning) | `project_status` of a project whose folder has no git repository; `toft storage git SCOPE init` makes one. |
| `FOLDER_LEFT_OUT` | `project_files` was asked for git's own folder, a venv or a cache, which no page shows; open the project in VS Code. |
| `CONTEXT_RUNNING` | Another call is writing the same project's context package. |
| `CONTEXT_PLACE_TAKEN` | A link, or a file toft did not write, is where the context package goes (`.toft/docs`, a folder of it, its `README.md` or `tasks.md`); nothing was written. |
| `CONTEXT_NOT_WRITTEN` | A file of the context package could not be written (open in another program, or the disk is full); the next `context` writes every file anew. |
| `PERSONAL_NOT_LINKED` | `context --bring` or `--take-out` names something that is not linked, was not brought, or that two have; the hint lists what can be named. |
| `CONTEXT_PERSONAL_LEFT_OUT`, `CONTEXT_NOT_IGNORED` (warnings) | Personal's documents or tasks are linked and were not picked; git would commit the copies. |
| `CONTEXT_SECRETS_HIDDEN`, `CONTEXT_CUT`, `CONTEXT_OTHER_FILES` (warnings) | What looks like a secret is hidden in some copies; some of what is linked is not copied; files toft did not write are in the folder, and stayed. |
| `ENV_FILE_OPEN` | A doctor finding, and a warning of `create` and `project_update`: git neither has nor ignores a `.env` file, so `git add .` would take it. Put the lines it gives into `.gitignore` before you add anything, or, when a rule of your own lets the file in, take that out unless it is meant. |
| `ENV_FILE_IN_GIT` | A doctor finding, and a warning of `create`, `project_update`, `project_status` and of `git` with `add`, `stage` or `commit`: git has a `.env` file. Take it out (`git rm --cached`), and change a secret that was committed. |
| `UPDATE_BY_HAND` (warning) | `project_update` could not add a part without changing a line; add it by hand. |
| `PROJECT_BUTTONS_ELSEWHERE` | A doctor finding: buttons of toft's in a project's `.vscode/tasks.json` name another project, tenant or toft home, or no tenant while there are several; `project_update` sets them. |
| `BUTTONS_LEFT` | (warning) `rename`, `move` or `restore --as` of a project whose `.vscode/tasks.json` toft can't read (it has comments, say) or write (it is marked read-only on Windows): its buttons still have the old name. The project has its new one. |
| `PROJECT_TEMPLATE_GAPS` | A doctor finding: a project lacks parts of the template; `project_update` adds them. |
