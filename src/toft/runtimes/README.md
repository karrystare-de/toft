# runtimes: where jobs run

A **runtime** is a managed place to run jobs, built from the features and kits picked for
it: `toft` and its plugins, where the `db[oracle]` feature brings oracledb and a kit brings
its own libraries. It holds nothing worth keeping and can be rebuilt at any time. Main stays
light, because drivers live only in runtimes. A runtime is the scope `runtimes/NAME`; the
runtimes beside it install from one package store, `runtimes/store`.

The runtimes module keeps a catalog of the runtimes (`catalogs/runtimes.sqlite`) and makes and
changes them through storage's runtime operations (`storage.env_*`, see the storage README,
"Runtime operations"), as child runs. It never runs uv, starts a process or touches a
runtime's folder itself. Each runtime is also an artifact of type `runtime`, so `@last` and
the shell's completion find it.

You rarely need to make one by hand: the module's **runtime executor** runs every runtime
call (an operation its plugin marks `runs_in="runtime"`) in a runtime, choosing one that has
the call's features, or installing them, or building one, first (see "How a call runs"). To
make and change runtimes yourself:

```sh
toft runtimes plugins                         # the features and kits a runtime can install
toft runtimes create dev --features "db[oracle]" --features dataset --dry-run
toft runtimes create dev --features "db[oracle]" --features dataset
toft runtimes install dev "db[postgres]" --kit fixedwidth --package "requests>=2.31"
toft runtimes install dev --expires-after 30  # it expires 30 days after its last build
toft runtimes install dev --package attrs --dry-run   # what it would add; changes nothing
toft runtimes uninstall dev "db[oracle]" --package requests
toft runtimes reset dev --dry-run             # what a rebuild would delete
toft runtimes reset dev                       # rebuild it from its runtime.toml
toft runtimes download "db[oracle]" --kit fixedwidth   # fill the store before going offline
toft runtimes list                            # status, features, packages, when built
toft runtimes show dev                        # what it holds, installed versions, pins
toft runtimes show @last --json               # the runtime last made or changed
toft runtimes doctor                          # each runtime's first problem, with its fix
toft runtimes doctor dev                      # the worker's own doctor, run inside dev
toft runtimes test dev dataset                # the dataset plugin's tests, run in dev
toft runtimes remove dev --dry-run            # what removing it would trash
toft runtimes remove dev                      # trash it; a terminal asks first
toft storage gc --older-than 0s               # free the disk now: empty the whole trash
toft runtimes gc --dry-run                    # what gc would remove, and why
toft runtimes gc                              # a terminal shows the same, and asks
toft runtimes explain storage.trash work/2026-q3   # what a call would need and be allowed
```

Quote a feature with extras (`"db[oracle]"`): zsh reads the brackets as a pattern. A list
param takes several values as words (`install dev "db[oracle]" dataset`), as a repeated flag
(`--features db --features dataset`) or as one JSON list (`'["db[oracle]", "dataset"]'`).
A required param you leave out is asked for in a terminal. Every command takes `--json`, and
Tab completes runtime names, features (`--features`), kits (`--kit`) and the plugin `test`
runs.

In Python: `s.runtimes.create(name="dev", features=["db[oracle]"])`,
`s.runtimes.install(name="dev", kit=["fixedwidth"])`, `s.runtimes.show(name="@last")`.
A result shows as a table in a notebook and gives `to_arrow()`.

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `plugins [--kind plugin\|kit] [--internal]` | S0 | The plugins (`[tool.toft]`) and kits (`[tool.kit]`) of the checkout main runs from, one row per feature with its one-line help. `--internal` adds the plugins only tests use (`echo`). |
| `create NAME [--features F ...] [--expires-after DAYS] [--dry-run]` | S1 | Make a runtime: the package store if it is missing, the scope `runtimes/NAME`, its catalog row, its artifact, then installs toft and the features. The dry run says what it would install and its expiry. |
| `install NAME [FEATURES...] [--kit K ...] [--package P ...] [--expires-after DAYS] [--dry-run]` | S1 | Add features, kits or plain libraries (`storage.env_add`), or set the expiry (`0`: never). |
| `uninstall NAME [FEATURES...] [--kit K ...] [--package P ...] [--dry-run]` | S1 | Remove them (`storage.env_remove`). Removing the feature `db[oracle]` keeps `db`; removing `db` removes the plugin. |
| `reset NAME [--dry-run]` | S1 | Rebuild the runtime from its `runtime.toml` (`storage.env_reset`): everything else in its folder is deleted and made again, with newer releases of packages that have no exact version. Its expiry starts again. The dry run lists what would be deleted. |
| `download [FEATURES...] [--kit K ...] [--package P ...]` | S1 | Fill the package store ahead of time (`storage.env_download`), e.g. before going offline: the wheels the features, kits and packages need, and toft's own. Makes the store if it is missing. When some of them no runtime uses yet, the `note` counts them, says `gc` deletes them `keep_unused_days` after the download, and names the install that keeps them (`toft runtimes install NAME "db[oracle]" ...`). |
| `list` | S0 | Every runtime from the catalog: status, whether it is `stale` (behind the checkout, which its next call mends first), features and packages (lists in `--json` and `to_arrow()`), how and for whom it was made, when built, when it expires, when last used, the last error's code, and its size on disk (`size`, readable, in the table; `bytes` too in `--json`), from `storage.show --size`. One storage can't measure is a `SIZE_UNKNOWN` warning, whose hint fits why: a half-removed runtime says to finish the remove, a folder that is gone says to remove the runtime. |
| `show NAME` | S0 | The catalog row, whose it is (`owner`), whether it is the default one (`is_default`), then what storage reads from the runtime: its `runtime.toml` (its text in `definition`), the installed versions, each package `pinned` or `not pinned` by the workspace lock, and what no longer matches the checkout (`RUNTIME_STALE`); then its last 10 runs (`recent_runs`, from `runs.list --where runtime=NAME`). |
| `doctor [NAME]` | S0 | Without a name: each runtime's first problem and the package store's size, each with the command that fixes it (see "Maintenance"). With a name: the worker's own doctor in that runtime (`storage.env_doctor`), under a use lock. |
| `overview` | S0, hidden | Every runtime with whose it is, whether it is the default one and what `doctor` finds wrong with it, but for the sizes, which are slow to count: the console's list. `name` gives one alone. It records no run and makes no catalog. |
| `whereabouts` | S0, hidden | Whether runtimes are there, by their names or the ids of their artifacts: what artifacts asks for a pin and for Recent. |
| `test NAME PLUGIN` | S1 | Run a plugin's tests in the runtime (`storage.env_test`), under a use lock; the log goes to the tenant's temp folder. A plugin the checkout lacks is `FEATURE_UNKNOWN`, with the close names. |
| `remove NAME [--dry-run]` | S2 | Trash the runtime: its scope, its store users, its test logs, its artifact and its row. Refuses `default` (`DEFAULT_RESET_ONLY`). |
| `gc [--dry-run]` | S1 | Remove expired, unused and orphaned runtimes, finish a remove that stopped, and delete the store's wheels no runtime uses (see "Maintenance"). |
| `explain OPERATION [--FLAG VALUE ...] [--params KEY=VALUE ...]` | S0 | What a call would need and be allowed, without running it (see "Explain"). |

### Features, kits and packages

- A **feature** is a plugin with its extras: `db`, `db[oracle]`, `dataset`. It marks the
  plugin's operations as runnable in the runtime. Names are normalized (`DB[Oracle]` is
  `db[oracle]`); the `run` extra is always installed, so `db[run]` is `db`.
- A **kit** is a toolkit tool or utility: `--kit fixedwidth` is the feature
  `toolkit[fixedwidth]`, which installs the toolkit plugin and what the kit needs. A kit that
  needs only what main has runs in main, with no runtime (`toft toolkit list` says where each
  runs).
- A **package** is a plain library from the index (`--package "requests>=2.31"`). It marks
  nothing as runnable, and the workspace lock does not pin it unless the spec gives one
  exact version: `show` marks it `not pinned`. A URL, a path, an option or a part of toft is
  refused (`INVALID_PARAMS`, by position: `--package #2`), and never written anywhere.

An unknown feature or kit is `FEATURE_UNKNOWN` with the closest names. When the runtime holds it, from
when the checkout had it, the hint names `toft runtimes uninstall NAME FEATURE`. A call that doesn't
need it goes on: the runtime's next build leaves it out, with a warning (`FEATURE_GONE`). A plugin or kit whose
`pyproject.toml` can't be used is left out of the catalog with a `BAD_PROCESSOR` warning that
names the file and how to restore it.

- A **kit** that is broken, or a plugin whose `pyproject.toml` uv can still read (it lacks
  only `[tool.toft]`), blocks only itself: every other feature still installs.
- A **plugin** folder whose `pyproject.toml` uv can't read (missing, not TOML, or no
  `[project]` with a name and a version) stops every change to every runtime until it is
  fixed or the folder is gone. A runtime installs toft from the checkout, which is a uv
  workspace with every plugin as a member, and uv reads every member's `pyproject.toml`
  whatever it installs. So `create`, `install`, `uninstall`, `reset` and `download` refuse
  with `BAD_PROCESSOR` before anything changes, and a ready runtime stays ready. `plugins`,
  `list` and `show` still work. main's own `uv sync` and `uv run` fail the same way.

### A runtime's status

| Status | Meaning |
|---|---|
| `building` | A change is under way. |
| `ready` | The last change worked. |
| `broken` | The last change failed part way, or was stopped (Ctrl-C): `last_error_code` says why. Run the install again to finish it, or rebuild it: `toft runtimes reset NAME`. |
| `expired` | Past its expiry: never chosen for a call. A call that sees one marks it; `default` and pipeline runtimes are rebuilt instead. |

A change first marks the runtime `building`, runs storage's operation, then reads the runtime
back (`storage.env_status`) into the catalog. When storage says that it changed nothing
(`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `UV_TOO_OLD`, a wheel of the store that is not what it was),
the runtime keeps its status; any other failure marks it `broken`. The code goes into `last_error_code` either way. A create that fails keeps the
runtime, broken, and its hint is the `toft runtimes install` command that finishes it. When
storage refused that create, the runtime's folder holds no `runtime.toml` yet: `reset` then
builds it with toft alone, ready to install into.

A create stopped before its catalog row was written leaves `runtimes/NAME` behind: creating
that name again takes it over (`RUNTIME_ADOPTED`). A runtime artifact left by a runtime whose
row is gone is archived and replaced (`ARTIFACT_REPLACED`). Both are warnings; nothing is
lost.

### The catalog

`catalogs/runtimes.sqlite` holds one row per runtime: `name`, `scope`, `status`, `made_by`
(`manual`: by hand; `auto`: by a call, `default` and the `auto-*` runtimes; `pipeline`: for
a pipeline) with
`made_for` (`pipeline:` and its id, or `draft:` and its name while it was never saved; no two
runtimes have the same: see "A pipeline's own runtime"), `features`, `packages`, `toft_version` (main's, when it last
changed the runtime), `built_at`, `expires_at`, `created_at`, `last_used_at` and
`last_error_code`. Storage's `runtime.toml` in the runtime's folder is the definition; the
row is what the module knows of it.

## How a call runs

No first-party plugin has a runtime operation yet; the internal test plugin `echo` has
(it is not on the CLI). From Python, in a session that registers it:

```python
import toft_echo
from toft.modules import MODULES
from toft.session import Session

with Session("acme", specs=(*MODULES, toft_echo.MODULE)) as s:
    said = s.echo.say(text="hi")  # the first runtime call: it makes `default` first
    print(said["text"], said["runtime"])  # hi default
```

A runtime call runs as one job:

1. a temp scope for the call (`storage.temp_create`), which the worker works in;
2. the plan: the features it needs, main's answers, children and deferred writes;
3. a runtime chosen and made ready (below), and held for the call;
4. the worker, `python -m toft.worker` in the runtime (`storage.env_spawn`), starts, and main
   writes the job's grant record to the `sessions` catalog: its ticket id, the deferred
   writes it may ask for (none that holds a secret), and the worker's identity (pid and
   start time; on Windows its job object's name). The worker gets one ticket and sends one
   result back, and keeps that result in the temp scope too (`result.json`). What it prints
   goes to its log (`worker.log` in the temp scope), redacted, which main follows to your
   stderr (in a notebook, the cell's output) and keeps as the run's log:
   `toft runs log RUN_ID`;
5. main takes the job's end, once; the effects the worker asked for are applied in main, and
   the call's value is read memory-mapped from its file in the temp scope (the scope goes
   once the value is released: `del` it, and the next call of any kind, or the end of the
   one running, gives it back);
6. the worker is gone (killed if it still runs, with what it started), the runtime is free
   and the temp scope is discarded.

The report and run history gain `runtime` (where it ran), `installed` (what was installed for
it, comma separated) and `ticket_id`, under keys the operation's own report does not use; a
listing still shows as a table, and `--json` shows them. The ticket itself, which carries
the call's secrets, is never written anywhere.

Ctrl-C during a call kills the worker and what it started, records the run `cancelled`,
discards the temp scope and frees the runtime. When an operation keeps how the call's runs end
(`Handler.ends_with`: a pipeline's run), or the job has handed all its rows to a lake table, the
worker is told to stop first and has 5 s to say how far it got (`toft.dispatch.progress`,
`toft.dispatch.writes`); a second Ctrl-C kills it at once. A job that had done its work by then ends
as it would have, `success` with its rows, and Ctrl-C goes on after that. So does a call that gets
Ctrl-C while main takes the job's answer in, for 10 s at most; a run that is `cancelled` after that
names the lake tables that the job had written to, as any other does.

### Jobs outlive their kernel

A job keeps running when its kernel restarts, or main is killed mid-call: its worker is not
tied to main (on Windows it runs in a job object of its own that outlives main; on POSIX it
leads a session of its own). It runs to its end and keeps its result in its temp scope. The
next session to open, or to make a call, finishes it (`runtimes.collect`): it takes over the
job's temp scope (`storage.temp_take_over`), reads the result by ticket id, holds it
against the grant record (`TICKET_MISMATCH` for another ticket; an effect without a free grant
is never applied), applies the effects through the normal gates, takes the job's end, tells of it
(run history, and the operation that keeps how its runs end) and discards the temp scope. Two
sessions finishing the same job apply its effects once. Until all of its end was told the job's
temp scope stays, whoever sweeps, and the session that started it does not expire; a session that
finishes that one hands such jobs to the one that resumes, and `toft sessions list` shows each
session's running jobs.

On Windows, what a job's worker leaves running ends with it, whether its kernel still runs or
not: a program that a handler opens from a job (an editor, `os.startfile`) closes as the call
ends. Open such a program from an operation that runs in main.

A kernel killed just as it starts a worker leaves nothing: the worker ends too (before it has
the call, it can't outlive its kernel), the run is `interrupted`, and the next session's sweep
takes the temp scope. Nothing of the call ran, so run it again.

The session says a line on stderr for each job it finished (in a notebook, under the cell),
and one while a job takes longer than 1.5 s:

```text
toft: finished db.download, left by a session that is gone: 3 files in raw:orders
toft: warning: db.download, left by a session that is gone, ended partial (1 file in raw:orders). See why: toft runs show 01JF3ZK8Q2N4V6W8Y0A2C4E6G8
```

So a download whose kernel was killed still lands where the call said, and its run is
`success`. Its files are judged as they are moved, as for any job: `if_exists` decides about a
file made in the meantime (`fail` leaves it and the run is `partial`, `FILE_EXISTS`), and the
scope's classification still holds. `runtimes.collect` reports each run it finished, with the
`files` it wrote.

So it is too for a kernel that is killed just after its job ended, while it writes that down: the
next session goes on where it stopped, and the run ends as the job did. When a live kernel can't
write a part of it (another program holds a catalog), the call has its result and says so
(`END_NOT_RECORDED`), and the session's next call writes the rest:

```text
toft: how pipeline.run ended (success) is written now: a catalog was not free then
```

A session that dies in the middle of it, or is stopped with Ctrl-C, loses nothing: its own next
call, or the next session, goes on from there. What was written is not written again, a file
that was moved just before the session died counts as written, and the rest follows. Once a
session began to finish a job, `toft runs cancel` no longer stops it
(`NOT_A_RUNNING_JOB`). When 5 sessions in a row end on the same write, the run ends `partial`
with `EFFECTS_GIVEN_UP`, which names the files that were not written.

To write what a `partial` run left out, run the call again:

- a call with `if_exists="overwrite"`: as it was. With `skip`, a file the first run did not get
  to would keep its old content;
- a call with `fail` (the default) or `skip`: with `if_exists="skip"`, which keeps what the first
  run wrote. It keeps a file someone else made too: the report's `files` shows it as `skipped`.

While something of toft's own is in the way (a session's lock file that is a folder, or is
read-only), the job waits and nothing of it is lost: `toft sessions doctor` lists it
(`JOB_NOT_FINISHED`), and `toft storage doctor` names the file to remove.

In an archived tenant every job that has ended waits too: nothing there changes, so no session
that opened since finishes one, and nothing takes its temp scope. The session says so once, on
stderr:

```text
toft: 1 job has ended and waits to be collected: acme is archived, so what it made stays where it is. Bring acme back, and the next session puts it in place: toft tenant unarchive acme
```

```sh
toft sessions list            # each session's running jobs
toft runs log RUN_ID          # what a job printed, redacted
toft runs cancel RUN_ID       # stop a running job, from any session or a terminal
```

`toft runs cancel RUN_ID` tells the job's worker to stop (the call is interrupted, as Ctrl-C
would), gives it 5 s, then ends it and what it started, and records the run `cancelled`;
toft applies nothing that it made, and what it changed itself, in a database say, stays changed.
A job that had done its work, its rows committed to a lake table say, is not cancelled: it ends as
it would have, and the cancel warns `CANCEL_TOO_LATE`. One that was stopped or ended after it wrote
to a lake table names that table (`COMMITTED_BEFORE_STOP`, `MAY_BE_COMMITTED`).
A run that is not a running job is `NOT_A_RUNNING_JOB`. A change of a runtime (`create`,
`install`, `uninstall`, `reset`) is not cancelled (`NOT_CANCELLABLE`): a runtime that is changed only
in part is broken. It ends by itself.

The trade-off: a crash of main no longer stops its jobs. A job that runs away is stopped
with `toft runs cancel`, not by closing the notebook.

Only a session of the job's own tenant and environment finishes it, so a job started in
`prod` is never collected by a `dev` command, and its writes are recorded as `prod`'s. Its
run keeps where it ran (`runtime`, `installed`, `ticket_id`), as a live job's run does, and
its whole log, redacted before it is cut. A kept result that is no file of its temp scope (a
link out of it, a hard link) fails the run with that error, never `JOB_LOST`, and a grant
record of another schema version applies nothing (`UNSUPPORTED_SCHEMA_VERSION`).

Two kinds of job end with their kernel, as a cursor does:

- **A job whose deferred write holds a secret** (a secret field, or a value the call met as
  one, in the name of a file it writes too), the owner's call: toft keeps no secret for a later session. Its worker is tied to main
  (Windows: a job object only main holds; POSIX: it ends itself once stdin hangs up), its
  grant record keeps none of its deferred writes, and it keeps no result file. If main dies,
  the next session records the run `JOB_ENDED_WITH_MAIN`: look at the run, then call it again.
- **A job whose kernel runs in a Windows job object that lets nothing break away** (some
  launchers and IDEs): the run warns `JOB_ENDS_WITH_MAIN` as it starts. Start Jupyter or
  Python from a terminal for jobs that outlive it. Where Python is a venv's (as `uv` makes it),
  Windows doesn't say that a job object further out lets nothing break away: the job ends with
  that one, and no warning told you.

A worker whose start time can't be read (access denied) is neither running nor gone to toft:
its job is never collected or ended on a guess.

### Choosing a runtime

A call that names no runtime gets the first that fits: one that is `ready`, not past its
expiry, built for main's toft version and holding every feature the call needs. `default`
comes first, then the one with the fewest extra features, then the one used last. A
pipeline's runtime is never chosen for another call.

When none fits, the missing features are installed into `default` (`auto_install`). The first
runtime call makes `default` with toft only, then installs what it needs. When the features
clash with what `default` holds (`ENV_CONFLICT`), the call makes `auto-<8 hex>` instead
(`auto_create`), named after the sorted features, with exactly those features, in one build.
A package the store can't get (`PACKAGES_UNAVAILABLE`) never makes a runtime. With
`auto_install` or `auto_create` off, the call fails with `FEATURE_MISSING`, whose hint is the
command to run yourself:

```sh
toft runtimes install default "db[oracle]"
toft runtimes create auto-1a2b3c4d --features "db[oracle]" --features dataset
```

A runtime the call (or its pipeline) names is used as it is: one that lacks a feature is
`FEATURE_MISSING`, with nothing installed, and one that does not exist is
`RUNTIME_NOT_FOUND`.

Before a runtime is used it is made current: one past its expiry is marked `expired`, and
`default` or a pipeline's runtime is rebuilt (`storage.env_reset`), as is a `broken` one
(then the plan's features are installed again) and one built from another checkout. One
built for another toft version, with a changed plugin `pyproject.toml`, to which the checkout's
`uv.lock` gives other versions now, or with its `.venv` missing is synced (`storage.env_sync`). A
row still `building` whose builder died is marked `broken` (`INTERRUPTED`) and rebuilt.

A change waits until nobody uses the runtime (`RUNTIME_BUSY` after `busy_wait_s`). Other versions
alone are not worth a wait, as the runtime works as it is: while a job, a call or an open cursor uses
it, other calls go on beside that, and the next one that finds it free syncs it. In an archived
tenant such a runtime is used as it is, as nothing there can be changed, and neither `show` nor
`doctor NAME` asks for a rebuild. What the archive refuses
(`TENANT_ARCHIVED`) leaves a runtime as it was.

### A read of personal

`s.personal` in a tenant's session reads personal and never changes it (the sessions README,
"Personal"). An `S0` runtime call through it runs in the tenant's own runtime, chosen and made by
the rules above, whether or not personal has one:

```python
with Session("acme", specs=(*MODULES, toft_echo.MODULE)) as s:
    said = s.personal.echo.say(text="hi")
    print(said["runtime"])  # default: acme's
    print(s.runs.show(run_id=said.result.run_id)["level"])  # personal, in acme's history
```

Nothing of it is in personal: the runtime, its locks, the temp scope, the job's record and the run
are the tenant's. In an archived tenant it runs in a runtime that is ready, and one that would have
to be made or changed first is `TENANT_ARCHIVED`, as for the tenant's own calls.
`s.personal.runtimes.explain(...)` names the tenant's runtime too; the other operations of
`s.personal.runtimes` (`list`, `show`) show personal's own.

Its ticket carries nothing of personal's: a plan that asks main for something there (a path, a
profile and its secret) is `PERSONAL_NOT_COPIED`, and one that would write there is
`PERSONAL_READ_ONLY`, both before a runtime is made.

### A pipeline's own runtime

A pipeline that runs as a job has a runtime of its own, `pipeline-NAME`, with what its steps need
and nothing else. Its run makes it, or `toft pipeline prepare NAME` does ahead of that. No other
call ever runs in it, and an `auto-*` runtime is never made for a pipeline.

- **Whose it is.** Its pipeline's id says it, not its name, so a renamed pipeline keeps its
  runtime under the name that has. `list` and `show` give the name the pipeline has now
  (`made_for`: `pipeline:NAME`, with `(archived)` behind it for one that is, and `draft:NAME` for
  one that was dry run and never saved, whose runtime it keeps once it is saved). When another
  runtime has the name already, a pipeline's is `pipeline-NAME-2`.
- **What changes it.** Its pipeline alone: a revision that needs more features installs them
  before it runs. `install` and `uninstall` refuse it (`RUNTIME_OF_PIPELINE`); `install NAME
  --expires-after DAYS` still sets when it expires, and `reset` rebuilds it.
- **What it no longer needs** goes when its latest revision runs and nobody else uses the runtime.
  Otherwise the run goes at once and leaves it there, for the next one. A removal that fails is the
  run's warning `FEATURES_NOT_REMOVED`, never its end. `toft pipeline prepare` waits for the runs
  there instead, and is `RUNTIME_BUSY` after `busy_wait_s`.
- **What stops a rebuild, a sync or an install** and is not needed by the run (a feature whose plugin
  is gone, one that can't stand beside the run's own) goes first, and then it is done.
- **Expired or broken,** it is rebuilt before the next run.
- **Gone.** `remove` takes it, and the next run makes another. `gc` takes it once its pipeline is
  gone.
- **A runtime you made** serves a pipeline whose document names it (`runtime`): it must hold every
  feature the run needs, else the run is `FEATURE_MISSING` with the `toft runtimes install`
  command. A run never installs into it.

Three hidden operations serve the pipeline plugin (`prepare.py`): `runtimes.ensure` makes the
runtime of a call ready without running the call, `runtimes.conflicts` refuses a job whose features
the checkout's `pyproject.toml` says can't be installed together (`[tool.uv] conflicts`), and
`runtimes.refusals` tells what would refuse a call if it were made now, for `pipeline.doctor`.

### Progress lines

Each step that changes a runtime says so on stderr (in a notebook, in the cell's output):

```text
runtime default: creating it with toft only (first runtime call)
runtime default: installing db[oracle] (first use)
runtime auto-1a2b3c4d: creating it for db[oracle], dataset, which runtime default can't take (ENV_CONFLICT)
runtime default: rebuilding it, as it expired on 2026-12-01
runtime default: syncing it, as it was built for toft 0.1.0 (main: 0.2.0)
runtime pipeline-daily: creating it for its pipeline alone
runtime pipeline-daily: removing db[oracle], which its pipeline no longer needs
runtime default: waiting for 1 call or open cursor using it to end (up to 60 s)
```

### Locks

A runtime never changes while a call or an open cursor uses it. Each runtime has a lock
folder in the tenant's temp folder, `temp/runtimes/NAME/`: a change holds its gate
(`change.lock`), and each call or open cursor holds a use lock (`use-<id>.lock`) of its own.
Calls share a runtime; a change (`install`, `uninstall`, `reset`, or a call that installs or
rebuilds) takes the gate, waits for the uses to end and says so on stderr, and after
`busy_wait_s` fails with `RUNTIME_BUSY`, naming what holds it. It waits for a job whose notebook is
gone as well, by its run (`toft runs cancel` stops one), until its worker is gone. After the computer
went off, another program may have the worker's process number, and the system may not say which one
runs: the hint says so, and `toft runs cancel` frees the runtime. Two first calls at once build
`default` once: the second waits, then finds it ready. A lock folder that can't be written is
`RUNTIME_LOCK_FAILED`.

### Cursors

A `fetch_many` call opens a cursor in its worker, which keeps the worker, the runtime's use
lock and the call's temp scope until the cursor closes. A cursor is not a job: it has no
grant record, it can't be cancelled, and it closes with its kernel (its worker exits when its
stdin ends; on Windows its job object ends it with main). Each next batch is one request on the
worker's channel; the batch the source runs out in closes the cursor, and every close (yours,
the last batch, the session ending) applies the cursor's final result, its effects included,
in main. A worker that dies closes the cursor `FAILED`, with nothing applied.

A cursor with no request for `cursor_idle_s` seconds is closed by its idle watch: the worker
is stopped and the runtime freed at once, and the effects are applied at the session's next
call, with a `CURSOR_IDLE_CLOSED` warning in its run. A later step on it is
`CURSOR_NOT_FOUND`, saying it idled; see what it fetched with `toft runs show RUN_ID`. A worker
that does not answer the idle close in time is killed (`CURSOR_NOT_CLOSED`).

## Maintenance

A runtime holds nothing worth keeping, so the fix for most problems is to rebuild it
(`reset`) or to remove it. `doctor NAME` and `test NAME PLUGIN` look inside one: each holds a
use lock, as a call does, so no change runs meanwhile. One that does not pass is `PARTIAL`
with storage's warnings (`doctor NAME` adds `RUNTIME_DOCTOR_FAILED` when storage gave none,
whose hint is the reset and the test to run).

`toft runtimes doctor` with no name looks at the catalog, the store and the files of each ready
runtime. It starts none, so it is quick, and says so (`RUNTIMES_NOT_STARTED`, a note): whether the
packages load is what `doctor NAME` tries. It lists each runtime's first problem, one finding each:

| Code | Problem | Fix |
|---|---|---|
| `RUNTIME_HALF_REMOVED` | A remove stopped part-way (the row says `REMOVING`). | `toft runtimes remove NAME` |
| `RUNTIME_EXPIRED` | Past its expiry, so no call picks it (`default`, pipelines' own and one a pipeline names are rebuilt at their next use instead). | `toft runtimes gc`, or keep it: `toft runtimes reset NAME` |
| `RUNTIME_UNUSED` | An `auto-*` runtime unused for `keep_unused_days`. | `toft runtimes gc` |
| `RUNTIME_BROKEN` | Its last change failed, or was stopped or killed part-way. | `toft runtimes reset NAME` |
| `RUNTIME_STALE` | It no longer matches the checkout, or `uv.lock` gives it other versions now (its next use rebuilds or syncs it anyway). | `toft runtimes reset NAME` |
| `RUNTIME_DAMAGED` | A package that it installed is gone from its venv, or a file of it is gone or cut short (a virus scanner, a clean-up of the disk). | `toft runtimes reset NAME` |
| `RUNTIME_UNPINNED` | Packages the workspace lock does not pin. | `toft runtimes install NAME --package "NAME==VERSION"` |
| `STORE_LARGE` | The package store is over 2 GiB. | `toft runtimes gc` |

**What you delete by hand comes back.** A runtime whose folder is gone is one that is not built yet, and
a store whose folder is gone is an empty one: the next call, `install` or `reset` builds and fetches
again. What a call needs comes by itself; the plain packages that you had added are named in a warning
(`PACKAGES_GONE`), with the command that adds them. `install` of what the runtime has already says
"nothing to add", unless a file of it is gone: then it puts that package back, and says so.

A ready runtime's own warnings from storage (`storage.env_status`) are findings too, with
storage's fix, and so is a runtime it could not look at. Each fix line is quoted to
paste into bash, cmd.exe and PowerShell alike. `toft doctor` runs
`runtimes doctor` with the other doctors and exits 5 when any of them finds something.

`remove NAME` waits for the calls using the runtime, marks its row `REMOVING`, moves its
scope to the tenant's trash (`storage.trash`, which also drops the runtime from the store's
users and deletes its test logs), removes its artifact (`artifacts.remove`), then deletes the
row, and its lock folder once the lock is released (one another process holds stays, and
the `note` says why; the next `gc` deletes it). Its `note` says how to free the disk now
(`toft storage gc --older-than 0s`, which empties the tenant's whole trash; a plain `toft
storage gc` empties only what went there 7 days ago or more) and how to make the runtime
again. A remove stopped part-way leaves the row `REMOVING`: calls, changes and
`create` of that name refuse with `RUNTIME_BEING_REMOVED` until `remove` or `gc` finishes it.

`gc` removes, as `remove` does:

- expired runtimes, except `default`, pipelines' own and one you made that a pipeline's document
  names (`runtime`): those are rebuilt instead;
- `auto-*` runtimes unused for `keep_unused_days` (30);
- the runtimes of pipelines that are gone (an archived pipeline keeps its runtime);
- the runtime a dry run made for a pipeline that was never saved, unused as long as an `auto-*`;
- runtimes a remove left half done;

and deletes the store's wheels no runtime uses, once their last download is
`keep_unused_days` old (`storage.env_gc_store`); the younger ones are listed under `kept`. A
runtime in use is skipped with a warning, and the result is `PARTIAL`. `--dry-run` takes no
lock and lists the runtimes and wheels in one table (`items`: kind, name, reason, bytes).
The lock folders of runtimes that are gone go too; one another process holds stays, listed
under `lock_folders_kept` with why, and the next `gc` tries again.

The sizes `list`, `remove` and `gc` show may overstate what `toft storage gc` frees: uv
installs files as hard links to its cache where it can, and the size counts a linked file
once for each runtime that links it.

## Explain

`toft runtimes explain OPERATION` shows what a call would need and be allowed, by name,
without running it. It takes the operation's own flags after its name, or its params with
`--params KEY=VALUE` (repeat the flag) or as one JSON object (`--params '{"name": "x"}'`),
and asks for a missing required one in a terminal. What the operation's own command refuses
is refused with the same message and hint:

```sh
toft runtimes explain storage.trash work/2026-q3 --dry-run
toft runtimes explain storage.trash --params scope=work/2026-q3 --params dry_run=true
toft runtimes explain storage.trash --params '{"scope": "work/2026-q3"}' --json
```

`storage.trash` runs in main, so its explain says only that. No first-party plugin has a
runtime operation yet; with the test plugin `echo` registered (see "How a call runs"), the
CLI's `toft runtimes explain echo.register --name x` is, in Python:

```python
plan = s.runtimes.explain(operation="echo.register", params={"name": "x"})
print(plan["runtime"], plan["would"], plan["writes"])
# default create runtime default with toft only (first runtime call); then install echo into it ['artifacts.register']
```

The report says where the call runs (`runs_in`), the features it needs, the runtime it would
use and what would happen to it (`would`: create, install, sync or rebuild it first, or use
it; `stop: CODE: message` when the call would be refused, with that refusal as a warning),
what it would install (`install`), and the profiles, scopes and operations it would be
allowed (`profiles`, `scopes`, and the operation names under `reads`, `children` and
`writes`). When `default` could not take the features, `on_conflict` says what the call
would make instead.
Explaining fetches no secret, grants no write and never shows a value; run history keeps
its `params` redacted. A main-side operation is said to run in main, with nothing to plan,
unless its work is one call that runs in a runtime, as a saved query's fetch is db's: then
`calls` names that call, and the rest is what it needs (`toft runtimes explain query.fetch_all
orders shop --binds region=EU`).
Tab completes operation names after `explain`, then that operation's own flags.

## Config

`RuntimesConfig` holds what every module's config holds, and:

| Field | Default | What it is |
|---|---|---|
| `default` | `"default"` | The runtime a call uses when none of its own fits. |
| `auto_install` | `True` | A call may install the features it needs into `default`. |
| `auto_create` | `True` | A call may make `default` or an `auto-*` runtime. |
| `busy_wait_s` | 60 | How long a change waits for the calls and cursors using a runtime, or for another change. |
| `cursor_idle_s` | 600 | How long an open cursor may go without a request before its worker is stopped. |
| `keep_unused_days` | 30 | `gc` removes an `auto-*` runtime unused this long, and the store's wheels no runtime uses once their last download is this old. |
| `expire_after_days` | `None` | A new runtime's expiry in days, when `create` gives none (`None` or `0`: never). |

`busy_wait_s` and `cursor_idle_s` must be above 0 and at most `threading.TIMEOUT_MAX`; the
days must be 0 or more; `default` must be a runtime name. Anything else is `INVALID_CONFIG`,
with the range in the hint.

## Errors

| Code | When |
|---|---|
| `INVALID_NAME` | A runtime's name breaks storage's segment rule (up to 100 of `a-z 0-9 _ . -`, starting with a letter or digit, not ending in a dot, no Windows reserved name), or is `store`. The hint offers a free name to try. |
| `RUNTIME_EXISTS` | `create` of a name in use. |
| `RUNTIME_NOT_FOUND` | No runtime has the name; the hint has the closest one. |
| `FEATURE_UNKNOWN` | No plugin or kit in the checkout gives the feature. |
| `ENV_CONFLICT` | What a call needs can't be installed in one runtime. For a pipeline it is known before anything runs, as it is saved: make two pipelines of it. |
| `RUNTIME_OF_PIPELINE` | `install` or `uninstall` of features, kits or packages in a pipeline's own runtime, or a pipeline whose document names another's: save the pipeline with the steps it needs, or name a runtime you made. |
| `KIT_NOT_READY` | A kit, while the checkout has no toolkit plugin. |
| `BAD_PROCESSOR` | A plugin's or kit's `pyproject.toml` is missing, can't be read, or lacks `[project]` or its `[tool.toft]` / `[tool.kit]` table. A warning in `plugins`; an error when you install it, and for every change while uv can't read a plugin's (see "Features, kits and packages"). |
| `NOT_A_CHECKOUT` | main does not run from a source checkout, which runtimes install from. |
| `FEATURE_GONE` | (warning) The runtime held a plugin or kit that the checkout has no more, and was built without it. |
| `PACKAGES_GONE` | (warning) The runtime was built without a package that it had: its folder, with its `runtime.toml`, was deleted by hand. |
| `PACKAGE_DAMAGED`, `NOT_INSTALLED` | A call met a package that does not load, or is not there, though its runtime had it: `toft runtimes reset NAME` makes it again. |
| `NOT_IN_RUNTIME` | `uninstall` (or its dry run) of something the runtime does not hold. |
| `INVALID_PARAMS` | Nothing to uninstall, a package spec that is no plain requirement, a negative expiry. |
| `FEATURES_NOT_REMOVED` | (warning) A pipeline's own runtime still holds features its pipeline no longer needs, as taking them away failed. The run goes on, and the next one tries again. |
| `RUNTIME_UNREAD` | (warning) The change worked, but reading the runtime back failed: its build time and expiry are not up to date. |
| `RUNTIME_STALE` | (warning, `show`) The runtime no longer matches the checkout. |
| `FEATURE_MISSING` | A call needs a feature that no runtime it may use holds: `auto_install` or `auto_create` is off (the hint names it, and the command to run), or the runtime the call names lacks it. |
| `PERSONAL_NOT_COPIED` | A call through `s.personal` would take a path or a profile of personal's into the tenant's job: copy it into the tenant first, or call it in a personal session. |
| `RUNTIME_BUSY` | A change waited `busy_wait_s` for the calls and cursors using the runtime, or for another change. |
| `RUNTIME_LOCK_FAILED` | The runtime's lock folder (`temp/runtimes/NAME`) can't be written. |
| `RUNTIME_CRASHED` | The worker exited before its result, with its exit code. What it printed is on stderr; then fix the runtime: `toft runtimes doctor NAME`, then `toft runtimes reset NAME`. |
| `WORKER_NOT_EXITED` | (warning) The worker did not exit within 30 s of its result: it was killed, and its result still counts. |
| `JOB_CANCELLED` | The job was cancelled (`toft runs cancel`) while the call waited for it: nothing it would have written was applied. A lake table it had written to is named in a warning. What it printed: `toft runs log RUN_ID`. |
| `EFFECTS_GIVEN_UP` | A job left by a gone kernel: 5 sessions in a row ended on its next write, so it and those after it were given up. The message names their files; run the call again for them (see "Jobs outlive their kernel"). |
| `JOB_LOST` | A job whose session was gone ended without keeping a result (its worker crashed or was ended): nothing was applied. One whose worker never had the call is `interrupted` instead. |
| `JOB_NOT_BEGUN` | The worker could not delete `unsent` in the call's temp scope, which says that nothing ran yet, so it did not run the call. Another program holds the file (a virus scanner, a backup): run the call again. |
| `JOB_ENDED_WITH_MAIN` | A job that ends with its kernel (a deferred write holds a secret, or nothing could break away) lost its main before its result was applied, so main wrote nothing for it. A lake table that the job had written itself keeps those rows: look at `toft runs show RUN_ID` (what it was given is there too), then run the call again. |
| `JOB_END_UNTOLD` | (warning) A session could not write all of how a job ended, as another program held a catalog. The next call or session tries again, 5 times; then the job is let be, with what was written. |
| `JOB_ENDS_WITH_MAIN` (warning) | The kernel runs in a Windows job object that lets nothing break away, so this job ends if the kernel does. Keep it running until the call ends, or start Jupyter or Python from a terminal. |
| `CURSOR_NOT_FOUND` | A step on a cursor that is closed; one its idle watch closed says so. |
| `CURSOR_IDLE_CLOSED` | (warning) The cursor's idle watch closed it; what it fetched until then is complete. |
| `CURSOR_NOT_CLOSED` | The worker did not answer the idle close in time and was stopped: its effects were not applied. |
| `TICKET_MISMATCH`, `CHANNEL_CORRUPT` | The worker sent something main does not accept; it was stopped. |
| `DEFAULT_RESET_ONLY` | `remove` of the default runtime: reset it or uninstall from it instead. |
| `RUNTIME_BEING_REMOVED` | A call, change or `create` of a runtime whose remove is running or stopped part-way: wait, or finish it with `toft runtimes remove NAME` (or `gc`). |
| `RUNTIME_DOCTOR_FAILED` | (`doctor NAME`, with `PARTIAL`) The worker's doctor did not pass in the runtime, and storage's warnings did not say why. |
| `SIZE_UNKNOWN` | (warning, `list`) A runtime's folder was not measured: a remove of it stopped part-way, its folder is gone, or storage could not measure it. |
| `STORE_LARGE`, `RUNTIME_*` findings | (`doctor`) See "Maintenance". |

Storage's own codes (`ENV_CONFLICT`, `PACKAGES_UNAVAILABLE`, `UV_TOO_OLD`, ...) pass through
with storage's hint; see the storage README.

## Where things are

| File | What it does |
|---|---|
| `handlers.py` | The operations above, and `RuntimeChanges`: the one place a runtime is made and changed, under its change lock. |
| `executor.py` | The runtime executor: runs a call or a cursor in a runtime's worker, and the idle watch. |
| `process.py` | One worker process seen from main: its channel, its stderr copied to main's, and `stop`. |
| `select.py`, `ensure.py` | Choosing a runtime for a call, and making it ready (install, create, rebuild, sync); `foresee` says what that would do, changing nothing. |
| `maintenance.py` | `doctor NAME`, `test`, `remove` and `gc`, and which runtimes gc removes (`GcRules`). |
| `doctor.py` | `runtimes doctor`: the findings, or one runtime's own doctor. |
| `explain.py` | `runtimes explain`, on the dispatcher's explain mode (`toft.dispatch.explain`). |
| `prepare.py` | The hidden `runtimes.ensure`, `runtimes.conflicts` and `runtimes.refusals` (`toft.dispatch.ahead`): what is done for a pipeline ahead of its run. |
| `whereabouts.py` | The hidden `runtimes.whereabouts`. |
| `locks.py` | A runtime's change gate and use locks (the files live in `toft.core.locks`). |
| `processors.py` | The processor catalog: the plugins and kits a runtime can install, and checking the features a person names. |
| `catalog.py` | `catalogs/runtimes.sqlite`: one row per runtime. |
| `names.py` | A runtime's name rule and its scope. |
| `configs.py`, `common.py` | The module's config and what its operations share. |
