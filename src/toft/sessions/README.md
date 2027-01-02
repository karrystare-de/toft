# sessions: `toft.init()` and the record of each session

A **session** is one notebook's or script's time with toft: one tenant for its whole life, an
environment, and a token. Every call from a notebook or a script runs in one. `toft.init()`
opens it; this module, `sessions`, records it in the tenant's `sessions` catalog. The session
itself lives in `toft.session` (`src/toft/session.py`).

## In a notebook

Open a session once, at the top. After that, calls need no object and no `with` block:
`toft.<group>` reaches the current session's operations.

```python
import toft

toft.init()  # the only employer tenant (here acme); or toft.init(tenant="acme")
toft.use(environment="dev")
now = toft.current()
print(now.tenant, now.environment, len(now.token), now.jobs)
for row in toft.sessions.list():
    print(row["tenant"], row["environment"], row["notebook"], row["current"])
```

```text
acme dev 26 ()
acme dev None True
```

In JupyterLab or VS Code the `notebook` column names the notebook (above, a script ran it, so
it is `None`). `toft.init()` returns the session too: `s = toft.init()`, then `s.sessions`
is the same as `toft.sessions`. Calling `toft.<group>` before `toft.init()` fails with
`NO_SESSION` and the hint `toft.init()`. There is no `toft.session()`: `toft.init()` is the
one way in.

`toft.current()` gives the session's tenant, environment, token, when it expires and the
runs of its running jobs. In a notebook it shows as a small table.

Running `toft.init()` again closes the current session and opens a new one, in the same
tenant once a call was made (see [The tenant](#the-tenant)). After a kernel restart,
`toft.init()` carries on from the notebook's session instead (see
[Resume and expiry](#resume-and-expiry)).

## In a script

Use the same call as a context manager. The session closes at the end of the block, also when
the block raises: its handlers shut down and its record says `closed`.

```python
import toft

with toft.init(tenant="acme") as s:
    print(s.current().tenant, s.sessions.list()[0]["current"])
```

```text
acme True
```

A facade method (`s.sessions.list()`) has a real keyword-only signature and returns `Rows`
(a list of records) or an `Item` (one), which show as tables in a notebook and turn into
Arrow; a failure raises `OperationError` with its code, message and hint (see
[the api README](../api/README.md)). `s.run("sessions.list")` does the same by name, and
`s.dispatch("sessions.list")` returns the call's `ExecutionResult` without raising, and
`s.read("sessions.list")` does it with recording off, for a read that is no work of yours (the
console's page loads and polls: only an operation that says it changes nothing, else `NOT_A_READ`). Of
the tenant commands `s.tenant` has `promote` alone: the others run without a tenant, from a terminal
(`toft tenant list`) or the console. A session reaches its own tenant's settings by name:
`s.run("tenant.settings", name="acme")`.

From a terminal, `toft sessions list` shows the open sessions. A CLI command runs in a
session of its own that records nothing of itself (no token, never resumed:
`Session(record=False)`), so it is not in that list.

## The tenant

- **Which one.** The tenant you name, then `TOFT_TENANT`, then the only employer tenant that
  is not archived (personal is not counted); otherwise `TENANT_REQUIRED`, whose hint lists
  the tenants. An unknown one is `TENANT_NOT_FOUND`; a name that breaks the rule
  (`^[a-z0-9][a-z0-9_-]{0,99}$`) is `INVALID_NAME`.
- **A session never changes tenant.** `toft.use(tenant="beta")` works only before the
  session's first call. It closes the session in the old tenant and opens one, with a new
  token, in the new one. After the first call it is `TENANT_LOCKED`, with the hint to restart
  the kernel: data already read sits in the kernel's memory and must not reach another tenant.
- **Nor does the kernel.** For the same reason, once a session `toft.init()` opened has made a
  call in acme, the process stays in acme: `toft.init(tenant="beta")` is `TENANT_LOCKED`,
  also after that session closed. Restart the kernel (or start a new script) to work in beta.
  A session opened as `toft.session.Session(...)` (the console's) is never current, so its
  calls do not fix the process's tenant; it still opens only in that tenant once it is fixed.
- **`TOFT_TENANT`.** When it is set (by `notebook.start` for JupyterLab's kernels, say), any
  other tenant is `TENANT_LOCKED`, even before the first call.
- **A notebook kept in a tenant's notebooks folder belongs to that tenant.** In a notebook
  under `tenants/beta/files/notebooks/` (the notebook module's scope, where `toft notebook
  start` and `toft notebook open --vscode` keep them), `toft.init()` opens beta with no
  argument, and naming another tenant, or a `TOFT_TENANT` that names one, is
  `TENANT_MISMATCH`: work for acme goes in acme's folder. The kernel tells toft where its
  notebook is (JupyterLab's `JPY_SESSION_NAME`, VS Code's `__vsc_ipynb_file__`). A notebook
  kept anywhere else, and a script, choose as above.

```python
from toft.core.errors import HandlerError

s = toft.init(tenant="acme")
s.sessions.list()  # the first call: acme is fixed from here
try:
    toft.use(tenant="personal")
except HandlerError as e:
    print(e.code)
```

```text
TENANT_LOCKED
```

## Resume and expiry

A kernel that restarts (or dies) leaves its session open: its record, its temp scopes, the
runs it had going. The next `toft.init()` in that notebook **resumes** it: it finishes the
old session and opens a new one, with a new token, in the old one's tenant and environment.

```python
# the kernel restarted; the old session ran in acme with the environment dev
s = toft.init()
print(s.context.name, s.context.environment, s.resumed)  # the token it carries on from
print(toft.current().token, toft.current().expires_at)  # the new token and its expiry
```

```text
acme dev 01JF3ZK8Q2N4V6W8Y0A2C4E6G8
01JF41B7M0P2R4T6V8X0Z2B4D6 2026-12-17T21:10:00+00:00
```

- **Finishing** a session takes its lock and holds it to the end (`storage.temp_finish`,
  then `storage.temp_release`), discards its temp scopes, ends the runs it left running,
  which show as `interrupted` (`runs.session_finished`), and marks it `finished` in the
  `sessions` catalog. Its jobs still running are not ended, and their temp scopes and runs
  stay (`jobs_taken` in its report). A session that is recorded (a notebook's, a script's)
  takes them over, so it lists them (`toft.current().jobs`) and does not expire while they
  run: an open one as it finishes theirs, one that resumes as it records itself. A CLI
  command's is not recorded, so they stay with the finished session, which `sessions list`
  still shows with them and `sessions doctor` notes (`JOB_UNHELD`). Any session finishes
  each once it ends (see [Jobs](#jobs)). The new session works at once. Two that finish the same session at
  once: the second is `SESSION_LIVE` while the first holds the lock, and `SESSION_NOT_OPEN`
  after (the notebook's own and `@last` then open a fresh session instead).
- **Which session.** With no token, the notebook's own most recent open session whose kernel
  is gone; with nothing to resume (a new notebook, a script), `toft.init()` opens a fresh
  session. `toft.init(token)` carries on from any open session, one opened in another
  notebook, say (`toft sessions list` shows the tokens); `toft.init("@last")` from the
  tenant's most recent one (its last call, else its opening). An environment you name wins:
  `toft.init(token, environment="prod")`; `TOFT_ENVIRONMENT` does not (it is the environment
  of a session that carries nothing on).
- **Only a gone session.** A session whose process still holds it (another notebook that is
  running) is never finished: `toft.init(token)` is `SESSION_LIVE`, and `@last` and the
  notebook's own pass it over. Its lock (`temp/sessions/<token>.lock`) is what tells: a
  session takes it as it starts, before it is recorded (`storage.temp_hold`), keeps it
  through every environment switch, and the OS lets it go when the process dies.
- **The first argument is a token.** `toft.init("acme")`, a tenant where the token goes, is
  `NOT_A_TOKEN` with the hint `toft.init(tenant="acme")`; so is anything else that is no
  token, which the refusal never repeats.
- **Never another tenant.** The tenant comes from the token: toft reads each tenant's open
  sessions to find it, and names a tenant whose sessions it could not read
  (`SESSIONS_UNREADABLE`) rather than say the session is not there. A tenant you name that is
  another is `TENANT_MISMATCH`; one other than a set `TOFT_TENANT`, or than the tenant this
  kernel already works in, is `TENANT_LOCKED`. In a notebook kept in a tenant's notebooks
  folder, a token of another tenant is `TENANT_MISMATCH` (with or without a tenant named),
  whose hint is to open a fresh session there or carry it on from that tenant's folder.
  After the new session's first call, a switch stays `TENANT_LOCKED` as for any session.
- **Expiry.** A session with no call for 12 hours has expired (`expires_at`). So has one
  whose expiry can't be trusted: unreadable, or further ahead than a call could set it (a
  clock that was ahead, a record changed by hand); its refusal says so. Resuming it, by token
  or by `@last`, is `SESSION_EXPIRED`, whose hint is to open a fresh session with `toft.init()`.
  That next `toft.init()` (any of the tenant's) finishes every expired session whose process
  is gone. A session that is still running is renewed by its next call. A session that
  holds a job whose worker still runs never expires.
- **The console's sessions** are never a notebook's: `@last` passes them over, so it carries on
  from your work, not from a console that was closed by its window. Their token still works.
- **A CLI command's session** has no token: it is never listed, resumed or finished.

From a terminal:

```sh
toft sessions list                     # the open sessions, with their tokens and expiry
toft sessions finish TOKEN --json      # finish one whose process is gone, now
toft doctor                            # finishes every expired one, and lists each
toft sessions doctor --dry-run         # only lists the expired ones
```

`toft sessions finish` refuses an unknown or already finished token (`SESSION_NOT_FOUND`,
`SESSION_NOT_OPEN`) with a hint naming `toft sessions list`, and its Tab completes the open
sessions' tokens. `@last` there is `NOT_AVAILABLE`: it is the artifacts module's word for
artifacts, scopes and projects, and the tenant's most recent session is `toft.init("@last")`'s
own. `toft doctor` lists each session it finished as a note (`SESSION_FINISHED`), not a
finding; one it could not finish is a finding (`SESSION_NOT_FINISHED`) with the fix
`toft sessions finish TOKEN`.

## The environment

The environment is the one you name, else `TOFT_ENVIRONMENT` (which `notebook.start` sets for
its kernels to the environment it ran in), else none. Unlike `TOFT_TENANT` it holds nothing:
`toft.use(environment="prod")` changes the environment at any time; the name follows the
tenant name rule (`INVALID_NAME` otherwise). The session's handlers start again for it, so
nothing opened for the old environment is used for the new one. A session with no
environment resolves only profiles that have none.

## Personal

**Personal** is your own level, above every tenant (see the tenants README). From a tenant
session you read it through `s.personal` or `toft.personal`, never change it:

```python
toft.personal.sessions.list()  # reads personal's sessions catalog
```

- Its `S0` operations run against personal's catalogs and files. Every path of personal
  read from a tenant session is read-only, so a catalog opened at one is read-only, however
  a handler opens it: SQLite refuses every write (`CATALOG_READ_ONLY`), a catalog personal
  does not have yet is `CATALOG_MISSING`, and one an older toft wrote is `CATALOG_OUTDATED`
  until a personal session opens it. Only `-wal` and `-shm` files may appear beside it.
  Storage refuses writes into personal's files.
- Its `S1` and `S2` operations are refused with `PERSONAL_READ_ONLY`, a child call's too. The
  hint: change it in a personal session, `toft.init(tenant="personal")` in a new kernel, or
  promote what you wrote (code, a query, a document) from the tenant.
- A read of personal is a call of the tenant session: it fixes the tenant, moves the
  session's expiry and goes into the tenant's run history, never personal's.
- An `S0` operation that runs in a runtime runs in one of the tenant's own (see the runtimes
  README, "A read of personal"). It is a job of the tenant's like any other: if its kernel is
  killed, the tenant's next session finishes it. It takes nothing of personal's with it: one that
  needs a file, a lake table or a profile there is `PERSONAL_NOT_COPIED`, as a tenant's jobs use
  only the tenant's own things. Read it into main and keep a copy here, or make the call in a
  personal session:

  ```python
  rows = toft.personal.dataset.fetch_all(table="shared.countries")  # main reads it: fine
  toft.dataset.write("work.countries", value=rows)
  toft.dataset.stats(table="work.countries")  # a job, on the tenant's own copy
  ```
- A personal session, `toft.init(tenant="personal")`, reaches no tenant: every call runs in
  personal, its `s.personal` is the session itself, and the tenant commands are refused, but for
  personal's own settings.

## Calls that are running

A call keeps the handlers it started with. When the session changes environment or closes
while a call runs (from another thread), the old handlers shut down once that call ends; those
of the tenant too when the call reads personal, as it runs in the tenant's runtime. A
call after `close()` is `SESSION_CLOSED`.

An open cursor (`s.<module>.fetch_many(...)`, see `src/toft/api/README.md`) steps through
its session: `s.next_batch(id)`, `s.close_cursor(id)`, and `s.release_cursor(id)` for one
its owner dropped, which closes at the session's next call. `close()` closes every cursor
still open, its effects applied and its run finished, before the session's record closes;
so does changing the environment, for the cursors its old handlers held. A session whose
process dies with a cursor open leaves its run `running`; finishing that session ends it
`interrupted`.

A restore (`toft backup restore`) leaves `temp/` alone, so the restored level keeps today's
sessions and jobs, whose locks and temp scopes are there. A job that ran when the backup was
made runs no more, and is not brought back.

## Jobs

A one-shot runtime call is a job, and outlives the kernel that started it: restart the
kernel, or kill main mid-call, and the job runs on to its end (the runtimes README, "Jobs
outlive their kernel"). As a job starts, main writes its grant record to the `sessions`
catalog's `jobs` table: its ticket id, the deferred writes it may ask for, what the operation it
ends with is told (`Handler.ends_with`: a pipeline's id and revision), the call's tenant
and environment, where it ran (runtime, what was installed), the worker's identity (pid and
start time, on Windows its job object's name) and main's. No secret, and never the ticket: a
job one of whose deferred writes holds a secret keeps none of them, and ends with its kernel
(`ends_with_main`; the runtimes README says how).

```sh
toft sessions list             # each session and its jobs; `worker`: running, gone or unknown
toft runs log RUN_ID           # what a job printed, redacted; a live call shows it as it comes
toft runs cancel RUN_ID        # stop a running job, from any session or a terminal
```

A job whose main is gone is finished by the next session of its own tenant and environment
that opens or makes a call (`runtimes.collect`), so its writes are recorded as its own: it
takes over the job's temp scope with the files staged there, reads the result the worker kept
in it, by ticket id, holds it against the grant record and applies its effects through the
normal gates; two sessions finishing the same job apply them once. Until its end is taken the
job's temp scope stays (every sweep skips it), and its session does not expire. The end comes
last, so a session that dies on the way leaves the job to the next one, and what each effect
gave is kept in the `job_effects` table until then: none is applied twice. `tries` counts the
sessions that began since one last got further (the runtimes README says what 5 of them do).
A job whose kernel died before its worker had the ticket never began: its run ends
`interrupted`, and nothing of it has to be applied.

In an archived tenant a job that has ended waits: no session that opened since the archive
finishes it, and the first one after the tenant is brought back does.

The trade-off: a crash of main no longer stops its jobs. Stop one with `toft runs cancel`.
A cursor is not a job: it closes with its kernel.

The jobs table is written only through hidden, child-only steps of other modules' work
(`NOT_FOR_CALLER` for any other caller):

| Operation | For | What it does |
|---|---|---|
| `sessions.job_started` | runtimes | Writes a job's grant record as it starts. |
| `sessions.job_ended` | runtimes | Takes a running job's end, once: `done`, `cancelled` or `lost`. Its end is still to be told then. |
| `sessions.job_told` | runtimes, runs | All that keeps how a run ended has the job's end: nothing is left to do for it. With `whole=False` a part is left, and main lets go of the job, so its next call finishes it. |
| `sessions.jobs_to_collect` | runtimes, storage | The jobs whose worker and main are both gone and whose end is still to be told: the ones a session finishes, and whose temp scopes it may take over. |
| `sessions.job_finishing` | runtimes | A session begins to finish a job: how it ended, if that was taken; one more try; and what was applied of it. From here the job can't be cancelled. |
| `sessions.job_effects_applied` | runtimes | Keeps what effects of the job gave: one, or a part of its files. |
| `sessions.job_temps` | storage | The temp scopes of the jobs that run or whose end is still to be told, which every sweep keeps. |
| `sessions.jobs_left` | runtimes | The runs of the jobs that go on in a runtime though their session is gone: a change of the runtime waits for them. A cancelled one counts until its worker is gone. `unsure`: those whose worker this process can't tell of. |
| `sessions.running_job` | runs | The running job of a run, or none: where `runs log` reads what it writes. |
| `sessions.cancel_job` | runs | Writes the job's `stop` file and waits 5 s for its answer. A job that had done its work stays as it ended (`outcome`, `main_lives`), and one that stopped its main tells of. Else it takes the job's end (`cancelled`), ends its worker and what it started, and waits until that is gone. `writes`: the lake tables the job said it wrote to. `NOT_A_RUNNING_JOB` for a run that is none. |

Each refuses another caller before it reads anything. The session reads its own running jobs
for `toft.current()` with `sessions.held_jobs` (its own hidden step, `SESSION_ONLY` for a
module), which records no run, so `@last-run` stays on the call you made.

## Importing toft's own modules

While a session is open, `toft.sessions` is the sessions facade, not the package. Import
toft's modules with `from` (`from toft.sessions.catalog import SessionsCatalog`), or
`import toft.sessions.catalog as catalog`, which both give the module. Not with
`import toft.sessions as x`: that gives the facade while a session is open and the package
otherwise. Give pytest's `monkeypatch.setattr` the module object, not a dotted string
through `toft.sessions`.

## Module configs

`toft.init(**module_configs)` takes one typed config per module, by its name:
`toft.init(sessions=ModuleConfig())`. A config of the wrong class, or for a module that is not
registered, is `INVALID_CONFIG`; the hint names the right class, or the closest module name.
(The tenant module's config can't be passed this way: `tenant=` names the tenant.)

## The record and its token

Every notebook and script session gets a token, its id: a ULID such as
`01JF3ZK8Q2N4V6W8Y0A2C4E6G8`. The token is not a password; it may be shown. This module
records the session in `tenants/<tenant>/catalogs/sessions.sqlite`:

| Column | What it holds |
|---|---|
| `token` | The session's id. |
| `tenant`, `environment` | Where it runs; the environment as it is now. |
| `notebook` | The notebook that opened it, when the kernel can tell: VS Code's `__vsc_ipynb_file__`, else JupyterLab's `JPY_SESSION_NAME`. Empty for a script. |
| `opened_by` | What opened it: `notebook`, `script` or `console` (a console opens one per level it is used at). Empty for one older than this was kept. |
| `pid` | The process it runs in. |
| `opened_at`, `last_call_at` | When it opened, and its last call (empty until the first). |
| `expires_at` | 12 hours after its last call (or its opening); see [Resume and expiry](#resume-and-expiry). |
| `status`, `closed_at` | `open`; `closed` (it closed itself); or `finished` (another session finished it, as its process was gone). And when it ended. |

The session records itself through hidden, child-only operations that only the session runs
(`Dispatcher.session_call`, caller `session`); from anywhere else they are `CHILD_ONLY` or
`SESSION_ONLY`. They are `S0`, as they change only the record of the session (and of the gone ones it
finishes), so a session in an archived tenant records itself too; they never write personal from a tenant session.
They are not runs (`recorded = False`): run history shows the calls, not their bookkeeping.

| Operation | Tier | What it does |
|---|---|---|
| `sessions.list` | S0 | Each open session: token, notebook, tenant, environment, when it opened, its last call, expiry, `expired`, `current` and `jobs` (each running job's run, operation and whether its worker runs: `running`, `gone` or `unknown`), the newest first; then each finished session that still holds a running job. |
| `sessions.finish` | S0 | Finishes an open session whose process is gone (`toft sessions finish TOKEN`): its record, temp scopes and runs. |
| `sessions.jobs` | S0, hidden | The runs of the jobs a session holds, and of those that ended, the newest first; one it took over with the session it resumed is among them. What the console's Notebooks screen lists beside a notebook. |
| `sessions.notebooks` | S0, hidden | Which notebook each session ran in, of the file names it is given: `place`, where that one is in the tenant's notebooks folder (`q3/orders.ipynb`), is null of one that is anywhere else, whose folders it never tells. Run history keeps no more than a notebook's file name, and asks this to tell two of one name apart. |
| `sessions.waiting_jobs` | S0, hidden | The jobs that have ended with their session gone and that no session has collected yet, in every environment: each one's run, operation and environment. What archiving a tenant counts. `untold` has the runs of every job that nobody was told the end of, also of those that go on: `runs.doctor` leaves them alone. |
| `sessions.doctor` | S0 | Finishes every expired session whose process is gone and lists each (`--dry-run` only lists), and notes each running job no open session holds (`JOB_UNHELD`) and each that ended and no session has finished (`JOB_NOT_FINISHED`). `toft doctor` runs it. |
| `sessions.open` | S0, hidden | Records the session, or brings its environment up to date. |
| `sessions.touch` | S0, hidden | Records a call: the last call and the new expiry. |
| `sessions.close` | S0, hidden | Marks the session closed. |
| `sessions.resume` | S0, hidden | As the session opens: finishes the session it carries on from, and every expired gone one. |

A call whose record fails (the catalog is locked, the session was closed elsewhere) still runs;
its result carries a `SESSION_NOT_RECORDED` warning. Reading makes no catalog: listing a
tenant with no sessions yet leaves its `catalogs/` folder as it was.

## Errors

| Code | When | Hint |
|---|---|---|
| `NO_SESSION` | `toft.<group>`, `toft.use()` or `toft.current()` with no session open. | `toft.init()` |
| `TENANT_LOCKED` | Another tenant after the session's, or the process's, first call; or other than a set `TOFT_TENANT` (a resumed token's tenant too). | Restart the kernel, or leave the tenant out. |
| `TENANT_MISMATCH` | A notebook kept in one tenant's notebooks folder asked for another, by name or through `TOFT_TENANT`; or `toft.init(token, tenant=...)` names another tenant than the token's; or the token is of another tenant than the notebook's folder. | Leave the tenant out, or keep the notebook in the other tenant's folder; for another folder's token, open a fresh session (`toft.init()`) or carry it on from its own tenant's folder. |
| `TENANT_REQUIRED`, `TENANT_NOT_FOUND`, `INVALID_NAME` | As in the tenants README. | The tenants, the close name, the rule. |
| `INVALID_CONFIG` | A config of the wrong class, or for a module that is not registered. | The right class, or the close module name. |
| `PERSONAL_READ_ONLY` | An S1 or S2 operation on personal from a tenant session. | A personal session, or promote. |
| `PERSONAL_NOT_COPIED` | A job of a tenant's would take something of personal's: a path, a profile. | A copy in the tenant, or a personal session. |
| `CATALOG_READ_ONLY`, `CATALOG_MISSING`, `CATALOG_OUTDATED` | A read of personal tried to write, found no catalog, or found an older one. | A personal session. |
| `SESSION_CLOSED` | A call or `use()` on a closed session. | `toft.init()` |
| `SESSION_NOT_OPEN` | The session's record was closed or is gone; or the token named was closed or finished. | `toft.init()`; `toft sessions list` |
| `SESSION_NOT_FOUND` | No open session of this tenant has that token, or `@last` found none whose process is gone. | `toft sessions list`, or `toft.init()` |
| `NOT_A_TOKEN` | `toft.init("acme")`: a tenant, or anything else that is no token, where the token goes. | `toft.init(tenant="acme")`; a token from `toft sessions list`, or `"@last"`. |
| `SESSIONS_UNREADABLE` | `toft.init(token)`: no tenant that could be read holds it, and some tenant's sessions could not be read (it is named). | That catalog's own fix, or name the tenant: `toft.init(token, tenant=...)`. |
| `SESSION_EXPIRED` | Resuming a session with no call for 12 hours, or whose expiry can't be trusted. | Open a fresh session: `toft.init()`, which finishes it. |
| `SESSION_LIVE` | Finishing or resuming a session whose lock is held: its process still runs, or another session is finishing it. | Close it where it runs, or restart that kernel. |
| `SESSION_CURRENT` | A session tried to finish itself. | `s.close()` |
| `SESSION_ONLY` | A module ran the session's bookkeeping. | Nothing: the session records itself. |
| `NOT_FOR_CALLER` | A module other than the one it serves ran a jobs step. | Nothing: toft writes the jobs table itself. The running jobs: `toft sessions list`; stop one: `toft runs cancel RUN_ID`. |
| `NOT_A_RUNNING_JOB` | `toft runs cancel` of a run that is no running job (it ended, or is a cursor). A conflict: the run is there, in another state. | `toft runs show RUN_ID`; the running jobs: `toft sessions list`. |
| `JOB_NOT_FOUND` | A job's end was taken for a ticket no grant record names (its catalog was lost). A toft bug. | Report it; the jobs recorded now: `toft sessions list`. |
| `JOB_UNHELD` (doctor's note) | A running job whose session a CLI command finished: no open session holds it. | Nothing: the next session finishes it once it ends. Stop it: `toft runs cancel RUN_ID`. |
| `JOB_NOT_FINISHED` (doctor's note) | A job that ended after its kernel was gone, and that no session has finished: what it made is not in place yet. | Nothing: the next session of its environment finishes it, or an open one is doing so. If it stays, `toft storage doctor` names the lock file in the way. In an archived tenant it waits until you bring the tenant back: `toft tenant unarchive NAME`. |
| `FACADE_NAME_CLASH` | A module's command group is named like toft's own (`current`, `personal`, ...; `use` is `MODULE_NAME_RESERVED`, as `toft use` is a command too). | Rename the operations. |

## Tests

```sh
uv run pytest tests/unit/session tests/unit/sessions tests/unit/dispatch/test_session_calls.py \
  tests/unit/cli/test_sessions_finish.py tests/unit/storage/test_temp_finish.py \
  tests/unit/runs/test_session_finished.py
```
