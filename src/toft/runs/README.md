# runs: run history and each call's log

Every call is a **run**. This module, `runs`, keeps the tenant's run history in its `runs`
catalog (`TOFT_HOME/tenants/<tenant>/catalogs/runs.sqlite`): what ran, when, for whom, how
it ended and what it wrote to stderr. The session writes it; `toft runs` reads it.

```sh
toft --tenant acme runs list                  # the latest calls, newest first
toft --tenant acme runs list --failed --since 2d
toft --tenant acme runs show @last-run        # the last call: params, result, child runs
toft --tenant acme runs log @last-run         # what it wrote to stderr
toft --tenant acme runs counts --since 7d     # how many runs each filter would leave
toft --tenant acme runs cancel RUN_ID         # stop a running job
toft --tenant acme runs rerun @last-run       # make that call again
toft --tenant acme runs preset_save daily-raw storage.list --kind folder
toft --tenant acme runs preset_run daily-raw  # that call, whenever you want it
toft --tenant acme runs gc --dry-run          # which old runs could go, and why others stay
```

```python
import toft

s = toft.init(tenant="acme")
s.sessions.list()
print(s.runs.list(limit=5))  # a table in a notebook; .to_arrow() too
last = s.runs.show(run_id="@last-run")
print(last.result.report["operation"], last.result.report["status"])
s.close()
```

## What a run keeps

A session records each call it makes, and each child call an operation makes, as it starts
and as it ends. A CLI command records its call the same way. A tenant command that names a tenant
stands in that tenant's history (see the tenants README); shell completion records nothing.

The start is written by itself, before the operation does anything. So other processes see that
the call runs (`runs list`, and a restore, which refuses while one does), and a process that is
killed leaves it behind. The call's thread then keeps the catalog open until the call ends, for the
calls it makes too, with nothing locked in between: any other process reads and writes the history
meanwhile. A job's run goes on after its call, and keeps nothing open.

| Field | What it is |
|---|---|
| `run_id` | The run's id: time-ordered, so the newest sorts last. |
| `operation`, `module`, `safety_tier` | What ran. |
| `tenant`, `environment` | Where it ran. `tenant` is `personal` for a read of personal from a tenant session; such a run is kept in the tenant's history, never personal's. |
| `level` | `personal` for a run at personal (through `s.personal`, or in a personal session), else `tenant`. `runs list` shows it and filters on it. |
| `parent_run_id`, `caller` | The run that started it, and the module that called it. Empty for a call you made. |
| `handed_by`, `handed_to` | A saved query's `fetch_many` is two runs, neither the other's child: `query.fetch_many`, which finds the SQL, and the `db.fetch_many` it opens, whose id is the cursor. Each names the other here, and the second is `about` what the first was asked for. |
| `rerun_of` | The run whose call this one made again (`runs rerun`); empty for any other. |
| `preset` | The id of the preset whose call it is (`runs preset_run`): `runs presets` says from it when each last ran. Empty for any other run, and for one older than this was kept. |
| `session_id` | The session's token (a notebook's or a script's), or the CLI command's own id. |
| `opened_by`, `notebook` | What opened that session: `notebook`, `script`, `cli` or `console`; and a notebook's file name, never its folder. Empty for a run older than this was kept. |
| `typed` | Whether a person asked for it and could read its answer at once: 1 for a page's call, and for a command whose errors go to a terminal that somebody sees; 0 for a script's, a notebook's, and a command that Task Scheduler or a program runs, also in a window that Task Scheduler shows on the desktop (what you type in a shell that it opened is 0 too). It says how the command was started, nothing of who did. Empty for a run older than this was kept. Only `runs.failures` reads it. |
| `runtime` | The runtime it ran in; empty for a run in main. `runs show` and `runs list --wide` give it as `runs_in`, with `main` for main. |
| `status` | `running`, `success`, `partial`, `failed` or `cancelled` (Ctrl-C or SIGTERM stopped it, or `toft runs cancel`). A run still `running` whose process has ended, or whose session was finished (see the sessions README), shows as `interrupted`; a job's run is its worker's, and runs while the worker does, its kernel gone or not. A command (`toft ...`) that is killed has no session to end its run later: the run shows as `interrupted` from then on, with no end, duration or result, unless its job had started, which the next session finishes, or until `toft runs doctor --repair` gives it an end and a result. A run that a backup caught running is ended as `interrupted` when that backup is restored: how it ended is in the level as it was before (`toft backup list`). |
| `started_at`, `finished_at` | When it started and ended, in UTC. A run inside a runtime keeps the runtime's times, held within its parent run's. |
| `params` | Its params, sanitized: secret fields and bind values are `<redacted>`, and so is a secret quoted in any other text. |
| `result` | The result contract as history keeps it: of the report, only the keys the operation names in `history_keys` (short values only), and every warning and error, redacted. |
| `artifacts` | The ids of the artifacts it touched. |

Beside the runs, the table `touched` has the runs of each artifact, by when they count: at their
end, and while they run at their start. `runs.touching` reads it, for what moved last. The catalog
keeps it itself (two triggers), of every run that may change something.

It came with version 8 of the catalog. The first time a toft that knows it opens a history to
write, it is made from the runs that are there: 2 s for 400,000 runs, while the others that open it
wait. `typed` came with version 9, which takes no time. **There is no way back** from either: an older
toft refuses the history from then on
(`CATALOG_TOO_NEW`). What it is asked it still does, but the run is not recorded
(`RUN_NOT_RECORDED`).

The caller always gets the whole result; only history keeps less. An operation that returns
a secret (`vault.secret`) names no history key, so its secret is never stored.

Reading run history is not itself a run: `runs.list`, `counts`, `show`, `recent`, `log`,
`latest`, `ran`, `presets` and `preset_show` are not recorded, and neither is the session's bookkeeping. Nor are
`rerun` and `preset_run`: the call each makes is the run. So `@last-run` names your own last call.

## Run it again

`toft runs rerun RUN_ID` makes a run's call again: the same operation with the params history
kept, as a new run of that operation. What its caller saw of a thing (a pipeline's `seen` revision) is left out: the
latest one runs, unless `rev` asked for another. Its `id` is kept: when another pipeline has the name by now, the call
is refused (`PIPELINE_RENAMED`; `QUERY_REPLACED` for a query) and nothing runs. Its report is the call's own, with `rerun_of`, `ran` and
`new_run` beside it.

```sh
toft --tenant acme runs rerun @last-run
toft --tenant acme runs rerun 01JF3 --kind lake    # change a param: the operation's own flags
```

```python
s.runs.rerun("@last-run")
s.runs.rerun("01JF3", binds={"region": "EU"}, max_rows=100)  # give or change params by name
```

It is your own call, as if you had typed it: what it changes can be undone, and it may do what
your own calls may. A module that asks for a re-run gets a call of that module's.

**What history did not keep, you give again.** A terminal asks for each such param, a secret
typed hidden, and each setting of a profile (`vault add`) by itself, as when it was added; the
console has a form for them; anywhere else the call is `MISSING_PARAMS`, which names each one and says
why. Nothing is guessed, and nothing runs without it:

| Asked for | Why |
|---|---|
| a secret field, bind values | Run history never keeps them, but for the date words in a pipeline's `vars` and a query's `binds`: those are given back. |
| an `unrecorded` field, a field of which history keeps the names | Only its size, or its names, are kept. |
| a text with `<redacted>` or `<connection string>` in it (a SQL text with a token, say) | It was changed as it was kept: run as it stands, it would be another statement. |
| a relative path (`--outside data.csv`) | The folder it was taken from is not kept. |
| a param the operation needs now and did not then | It has no value for it. |
| a text that reads just like a mark (`<0 not recorded>`) | Nobody can tell it from one. |
| `today`, of a run with a date word and no day | Today's would be another day than the run had: give the one it was made on. |

**It is the call it was, or it is refused.** A param given as `@last` means what it meant then. A date
word (`@yesterday`, in a pipeline's document or its `vars`) is the day it was then: history keeps the day
of the run in its `today`, also of a run that failed or was refused. `--today 2026-12-26` gives it another. A
param the operation gained since has its default, and a warning says so (`PARAMS_ADDED`).
These are refused, each with what to do instead: a run that is still running
(`RUN_STILL_RUNNING`), a child run, one made at personal or in another environment than this
session's, a cursor, an operation that takes rows, one that only toft calls (`RERUN_REFUSED`,
`VALUE_REQUIRED`), a param the operation lost (`PARAMS_CHANGED`), params too long for history to
keep (`PARAMS_NOT_KEPT`), and an operation that is gone. A value that JSON has no type for, a date
in a field that takes any value, is kept and given again as its text, and a warning says so
(`PARAM_AS_TEXT`). A dry run made again is a dry run: the report says so (`dry_run`), and
`--no-dry-run` makes it a real one.

**The operation's own rules hold.** The call has its operation's tier, so an S1 one in an archived
tenant is `TENANT_ARCHIVED`. What it deletes, stops or replaces is said first: a terminal asks, and
anywhere else it is `CONFIRM_REQUIRED` until `--confirm` (`confirm=True`). A yes the first call had
was for that call only. After `--`, `--confirm` is a word for the operation's tool, and no yes.

## Presets

A **preset** is a call kept under a name: an operation and its params.

```sh
toft --tenant acme runs preset_save eu-orders db.fetch_all acme-dwh \
    "select * from orders where region = :region" --binds region=EU --max-rows 500
toft --tenant acme runs presets                             # the tenant's, then personal's
toft --tenant acme runs preset_show eu-orders               # the call, and what it asks for
toft --tenant acme runs preset_run eu-orders --binds region=EU
```

```python
s.runs.preset_save("raw-folders", "storage.list", kind="folder", description="Where files land.")
s.runs.preset_run("raw-folders", status="open")  # another value for this run
```

`preset_save`'s own flags (`--description`, `--if-exists`) go before NAME, as after OPERATION come the
operation's. In Python, a param of the call with the name of one of these goes in `params={...}`.

- **It keeps what run history keeps**, so it holds no secret and no bound value: `preset_save` says
  which params it did not save (`PRESET_ASKS`), and they are asked for each time it runs, as for a
  re-run. A date word in a pipeline's `vars` or a query's `binds` is no such value: it is kept as the word, and worked out
  anew by each run. The day of one run is not (`PRESET_DAY` says so when you gave a `today`). Its name and
  description are shown to whoever lists it: one that holds a value of the call
  that history leaves out is refused (`SECRET_IN_TEXT`).
- **It keeps no environment and no level**: it runs in those of the session that runs it. So a run of
  another one is not saved here from its page (`RERUN_REFUSED`, with where to save it).
- **A dry run saved is a dry run each time**: `preset_show` and each run's report say so (`dry_run`), and
  `--no-dry-run` makes a real one.
- **The params are read when it is saved**, as the operation reads them: a wrong one is
  `INVALID_PARAMS`, an operation there is not gets the closest name. `@last` is saved as the name
  it stands for then. A preset of `runs.rerun` or `runs.preset_run` is refused: save the call
  itself.
- **A saved value may stop being one the operation takes**: another toft has other choices. Then
  `presets` has it under `wrong`, `preset_show` says what is taken now (`PRESET_VALUE_REFUSED`), and
  the console shows it on its field. Another value for one run is enough; so is saving it again.
- **It is an artifact** of the type `preset`: `artifacts find --type preset` and Ctrl+K have it, tags
  and links work on it, Tab completes its name, and `@last` is the last one. To take one away, archive
  it: `toft artifacts set_status ID archived` (`preset_show` gives the id); its name is free then.
  A document shows one as a card with `![[preset:NAME]]`, from which its form opens (the docs README).
- **A name is used once** in a level. `--if-exists overwrite` replaces the call, and toft keeps no copy
  of the old one. A terminal and Python do it without asking, as the flag says it already; the
  console asks first. A save that is refused replaces nothing.
- **A preset may be saved again after you looked at it.** `runs.preset_run` with `saved_at` (what
  `preset_show` said; `--saved-at` before NAME) refuses such a one: `PRESET_CHANGED`. The console's
  form gives it always, so a run, and a yes to what it replaces, is for the params on the page. A
  terminal does it by itself: a secret typed for one call is not given to another.
- **Personal's presets** are listed in every tenant as `personal:NAME`, to read. A tenant's runs use
  only its own, so running one is `PERSONAL_NOT_COPIED`: take a copy first, `toft use personal:NAME`
  (**Use here** in the console; see [tenants](../tenants/README.md#use-here-take-a-copy-of-what-personal-has)).
- **A run of a preset is a run of its operation.** Its report names the preset (`preset`), and
  `presets` says when each last ran at this level and how it went. A run made before toft kept that,
  or by a re-run, is not counted.

What this does not stop: a value that only *looks* harmless. A param that holds a secret and is not
marked as one by its operation, nor known by its shape, is kept in run history and in a preset alike.

## Logs

What a call writes to stderr still reaches the terminal (or the notebook's cell), and a copy
is kept as its run's **log**. A call's child runs write into the same log, in order, so it
reads as the call happened; `toft runs log CHILD` names the run that holds it. A job's log
(a runtime call's) is what its worker wrote, on stdout and stderr, scrubbed by the worker
before it reached the disk; a session that finishes the job after its kernel is gone reads
the whole file and keeps it the same way: redacted first, then cut, and `cut` says how much.
While the job runs, `toft runs log` reads that file as it is, from any session or a terminal,
redacted again by names and shapes (the values a call marked secret are known to its worker
only, which has scrubbed them). A call that runs in main shows its log while it runs to the
sessions of its own process only: that is how a page of the console follows a project's tests.
It gives whole lines, scrubbed of what the call marked secret so far too, and `first` says where
what is still held of a long one begins.

**A part at a time.** `runs.log` with `after`, `before` or `limit` reads one part, live or kept,
and says where it starts and ends in bytes, how long the log is now (`size`) and whether the job
still runs (`live`):

```python
part = s.runs.log(run_id=job, limit=65536)  # its end
older = s.runs.log(run_id=job, before=part["start"], limit=65536)
newer = s.runs.log(run_id=job, after=part["end"], limit=65536)  # what was written since
```

A part holds whole lines, unless one line is longer than `limit`, and reads no more of the file
than it shows, however long the log: this is how the console follows a job. When `live` turns
false the kept log takes the file's place, and its positions are its own: read it from its end
again. A part is scrubbed with 8 KB before and after it, so it shows no half of a secret that its
worker missed. A secret longer than that is not seen from inside it (its worker scrubbed it
whole), and what is not written yet nobody can tell: a part that ends in a line still being
written shows it as it is, and the next one leaves out the rest of a secret begun there.

**Finding in it.** `runs.log_find`, for modules and the console, gives the next line that has each
word of `text`, in any order, any case and with or without accents: `at` and `end` in bytes, its
number (`line`) and how many `lines` there are. `after=` a hit's `end` goes on from it, `before=`
its `at` goes back. It finds what a reader is shown, so nothing that was redacted, nor a secret
that the first scrub missed: that takes the answer some milliseconds longer, and nothing else
tells of it. One answer looks through 8 MB at most: with `found` null and `done` false, ask again
from `reached`. In a terminal, `toft runs log RUN_ID` can be searched as any text can.

- **Redacted, then capped.** Before anything is cut, a log has each secret of the call
  replaced (`toft.core.redact`): the values of its secret fields and bind values, and of
  what an operation marked secret (`vault.secret` marks what it resolves), as typed,
  `%`-encoded, `+`-encoded or decoded; the value after a secret's name (`PGPASSWORD=...`,
  `"client_secret": "..."`, `?sig=...`, `Authorization: Bearer ...`); the password that SQL
  sets (`ALTER USER a IDENTIFIED BY ...`, `ALTER ROLE a PASSWORD '...'`); a token known by its
  shape (`ghp_...`, `xoxb-...`, `AKIA...`, a JWT, `sk-...`); and a connection
  string, whole, by `<connection string>` (a URL with a user, Oracle's `user/pw@host`,
  `host=... user=...`). Then the log keeps the end of what was written, at most
  `max_log_bytes` (1 MiB), cut at a line start, so no piece of a secret is left at the cut.
  `toft runs log` says how much was cut.
- **Bound values, whole.** A bind value is never kept, whatever its length: one of 4
  characters or more is redacted wherever it is, a shorter one where it stands alone. That
  has a cost: a call that binds `2026` has the year redacted from the dates in its log
  (`<redacted>-12-17`), and one that binds `7` the 7 in `row 7`, never the 7 in `row 17`.
- **Pruned.** A log older than `keep_log_days` (30 days) is deleted the next time a log is
  kept; its run stays in the history. The catalog overwrites what it deletes
  (`secure_delete`), so a pruned log can't be read back from the file. `toft runs log` says
  when a log was pruned, and when a call wrote nothing.

What is written to `sys.stderr` while the call runs is caught, from the session's start: a
logging handler writing to stderr (`logging.basicConfig()`) writes to the log too, made
before the session opened or after.
A child call made from a thread an operation starts belongs to that operation's run, and
what the thread writes while the child runs is caught; anything else such a thread writes,
and a child process writing to the file descriptor itself, reaches the terminal only.

## Cleaning up

History keeps every run until you say otherwise. `toft runs gc` deletes old ones for good:

```sh
toft --tenant acme runs gc --dry-run          # what would go, and what stays and why
toft --tenant acme runs gc                    # what ended more than 90 days ago
toft --tenant acme runs gc --older-than 30d   # at least 1h: an undo uses the last hour
```

It shows what would go and asks before it deletes, at a terminal and in the console. A script is not
asked, and `--confirm` says yes beforehand. When only old logs would go, nobody is asked: they go by
themselves too.

A run goes with its child runs and their logs, or not at all. However old they are, these stay:

- a run that has no end: it still runs, or it was cut short;
- the last run of each operation, and the last that went well; the last run of each preset and
  pipeline, and the last five of each saved query; the last test of each profile; how the last write and
  check of each table went;
- the last run of each operation that changed an artifact, so an initiative still knows what moved it;
- the runs with the last six texts that Scratch shows, on a profile and over the lakes;
- a run that you linked to something, one that a project's page shows as its last result, and a
  failure on Today that you have not seen.

A pipeline links each table it writes to its run. Such a link of toft's own goes with the run; one that
you make holds the run.

Afterwards, a list of runs that ends in the time that was cleaned says so (`deleted`), and so do the
weekly review and Global: nobody knows any more what failed then.

A module that can't say which runs it needs ends it before anything is deleted. So does the catalog
of a plugin that is not installed (`RUNS_NEEDED_UNKNOWN`). It deletes a part at a time, so other calls
go on meanwhile, and one that is killed half way leaves no half run: start it again. Then the file is
made smaller, when that is worth it.

The toolkit's zips whose seven days are over go with it (`zips` says how many), as they also do by
themselves. They have an age of their own: `--older-than` is the runs'.

## The doctor

`toft runs doctor` looks at the history of its level and changes nothing; `--repair` mends what it can.
`toft doctor` and the console's Doctor page run it with the others.

| Finding | What it is | What `--repair` does |
|---|---|---|
| `RUNS_INTERRUPTED` | Runs that never got an end, as their process was killed, and no session is left to give them one: a command's, above all. | Ends them as interrupted, at the last time they were seen. |
| `RUNS_LOG_ORPHANED` | Logs whose run is gone. | Deletes them. |
| `RUNS_INDEX_STALE` | The index of which run changed what lacks some, or has too many. `runs gc` deletes nothing until it is mended, as the index says which runs are the last ones. | Makes it anew from the runs. |
| `RUNS_HISTORY_LARGE` | The history takes more than 256 MB. | Nothing: `toft runs gc` deletes old runs, and only you can say so. |

`RUN_GOES_ON` is a note, not a finding: a run that goes on for more than a day may have to.

## Config

`RunsConfig` sets how logs are kept; pass it to the session:
`toft.init(tenant="acme", runs=RunsConfig(max_log_bytes=4_000_000))`.

| Field | Default | What it is |
|---|---|---|
| `max_log_bytes` | `1048576` (1 MiB) | The most of a call's log that is kept, its end. `0` keeps no log. |
| `keep_log_days` | `30` | Days a log is kept; an older one is pruned, and its run stays. |

## Operations

| Operation | Tier | What it does |
|---|---|---|
| `runs.list` | S0 | Top-level runs, and a job that goes on though the call which started it is over (a saved query's load, once its kernel was restarted), the last to come in first, with status, start, duration, how many child runs and the parent. Filters below. `deleted`: where the list ends, older runs were deleted (`runs gc`), and when. |
| `runs.counts` | S0 | How many runs each filter would leave: `total`, and for `status`, `module`, `in_environment`, `runtime` and `opened_by` each value with its runs. Takes the filters below but `--before`, `--wide` and `--limit`; a filter's own counts leave that filter out. |
| `runs.show RUN_ID` | S0 | One run: what it was about, its params, result, artifacts and child runs as a tree (each level indented, with what it was about and where it ran); `job` says it is a running job, `can_cancel` that `runs cancel` stops it (a running job, or a call of this process that waits for a program), and `progress`, there only when such a job says it, what it has done so far (a pipeline's steps). `usually_takes` is there for a run that goes on: the middle of the last ten runs of its operation about the same thing (dry runs by themselves), from the third on, and not when more than a third of them took under half or over twice as long. |
| `runs.log RUN_ID` | S0 | The run's log, live for a running job and for a call this process runs, with how many bytes it wrote and how many were cut, or a note saying why there is none. `--after`, `--before` and `--limit` read a part. |
| `runs.recent` | S0 | The latest runs, child runs too, with the artifacts they touched (`--top-level` leaves child runs out). What `@last-run` and completion read. |
| `runs.cancellable` | S0 | What runs, that `runs.cancel` can stop, the newest first: what a question for its run offers. Hidden. |
| `runs.cancel RUN_ID` | S1 | Cancels a running job, from any session or a terminal: its worker is told to stop (the call is interrupted, and again once it went on for 2 s as if nothing had come), ended with what it started after 5 s, and the run is recorded `cancelled`, keeping where it ran (`runtime`, `installed`, `ticket_id` under `result.report`, as `--where` reads them) and what its worker wrote, though its kernel is gone; toft applies nothing that it made, and what it changed itself, in a database say, stays changed. A call that runs in main and waits for a program (a project's tests, a debug run) is cancelled from another session of the same process, as the console's pages have: its program is ended with what it started, on Windows at once. What it wrote stays, but toft puts a project's `pyproject.toml`, `uv.lock` and `.python-version` back. One whose end would leave something half changed is `NOT_CANCELLABLE`. From another process, the refusal says where to stop it: in a terminal, press Ctrl-C where it runs; of a call that started a job, it names the job's run, and once that is cancelled the call's own run is `cancelled` too (or stays `interrupted` when its process was gone by then, a kernel that was restarted say, and is no failure of Today's). `status` in the report is how the run ended: it may have come to its end first. A job whose work was done as it was told to stop, its rows committed say, ends as it would have, and the cancel warns `CANCEL_TOO_LATE`, with the version it made. What a cancelled job left in a lake table is a warning of the cancel, and of the run: `COMMITTED_BEFORE_STOP`, or `MAY_BE_COMMITTED` when it gave no answer. |
| `runs.rerun RUN_ID` | its operation's | Makes a run's call again as a new run (see "Run it again"). `--confirm` says yes to what the call deletes, stops or replaces; the operation's own flags after RUN_ID give or change a param. |
| `runs.preset_save NAME OPERATION` | S1 | Keeps a call under a name; the operation's own flags after OPERATION. `--description`, `--if-exists overwrite`; `--dry-run` only says whether it would be kept, and what it asks. |
| `runs.preset_run NAME` | its operation's | Runs a preset; the operation's own flags after NAME take the place of what it saved. `--saved-at` refuses one that was saved again since. |
| `runs.presets` | S0 | The presets by name: the tenant's, then personal's, each with its operation, what it is about, the params it asks for each time (`asks_for`; none for one that can't run now), each param whose saved value the operation takes no longer (`wrong`) and its last run at this level (`last_run`, `last_run_at`, `last_status`; none for personal's, seen from a tenant). |
| `runs.preset_show NAME` | S0 | One preset: its params, and those it asks for each time, with why. |
| `runs.gc` | S1 | Deletes old runs for good (see "Cleaning up"). `--older-than` (`90d`); `--dry-run` says how many would go (`goes`, by operation), and what stays and why (`stays`); `hint` says when nothing would. The console and a person's terminal ask first. It prunes logs older than `keep_log_days` too. |
| `runs.doctor` | S0 | Lists what is out of step in the history (see "The doctor"); `--repair` mends it. |
| `runs.latest(operations, key, param=None, dry_runs=True, tell=[])` | S0, hidden | For each value that the runs of these operations kept under `key`, the newest of those runs (one that runs now, or the one that ended last; one that was interrupted counts from when it began), the operation it is a child of, the run that handed it its work (`handed_by`), the codes of its errors, and what it kept under the keys `tell` names: when each saved query last ran, or how each table's last write went, in one read. With `param`, also the newest run of each value of that param among those that kept nothing under `key` (cancelled as they began, failed, or made by an older toft), apart in `by_param`. `dry_runs=False` leaves out those called with `dry_run`. Of two runs, the one with the higher `came` came in later: their ids and times are the clock's, which may have been put back. It looks at the newest 3,000 runs of each operation, so it takes under 0.1 s over 200,000; `since` says from when on that was, and is null when it was all of them. |
| `runs.ran(operations, of=None, last=1, days=30, tell=[], notebooks=False)` | S0, hidden | For each thing that these operations ran (a saved query, by its fetches): how often in the last `days`, and its `last` newest runs, each with how it went, its rows, its seconds, the code of its error, who made it and the params that `tell` names. What a run was of is the `id` it kept, else the `name` it was asked for (one that failed kept no id). A run that handed its work on (`handed_by`) is told as that one went, and a cursor's seconds are those its source worked, not how long it stood open. With `of`, only these. With `notebooks=True`, which notebooks ran each and how often, each by its file's name and its `place` in the level's folder (`sessions.notebooks`). It takes the same few questions, however many things there are. An index has what each run was of (ids and names, never a bound value), so 2,000 things over 50,000 runs take 0.1 s. |
| `runs.makers(runs)` | S0, hidden | What made each of these runs (whole ids): the operation of the run it is a part of and what that was about, such as a pipeline's name, or else what opened its session, and the notebook. One read for all: a lake table's versions name a run each. A run that history lost is left out. |
| `runs.touching(artifacts, leave_out={}, tell=[], limit=1)` | S0, hidden | For each group of artifacts (`artifacts`: a key of the caller's, with their ids), the last runs that changed one of them, with which: what moved last in an initiative. Only runs that change things count (no S0), and none that was a dry run or was undone since (a `MODULE.undo` that names it). `leave_out` names the operations that don't count, `*` for any part (`{"*.rename": {}}`), or only those of their runs whose report says all that is named (`{"*": {"changed": 0}}`: nothing changed; a list: one of its values). `asked_for` names those of them that count when they were asked for by themselves, and not when another run made them. A child run tells what it changed, and its parent the rest. From a tenant, `personal:ID` is looked up in personal's history. A level's history that can't be read is left out, and a warning names it and the command that mends it. It takes as long over 400,000 runs as over 10,000: a few hundred artifacts take under 0.05 s. |
| `runs.ended(since, opened_by=None, limit=200)` | S0, hidden | The runs that ended well (`success` or `partial`) since a moment, the last to end first: what `Ctrl+Z` in the console goes back through, and what an undo would go back past. Each with its operation, what it was about, its artifacts, its params and its report as run history keeps them. A part of another run is not told, nor is a dry run. `opened_by`: only of sessions that this opened, such as `console`. |
| `runs.failures(since, until=None, but=[], but_refused=[], refusals=True, ids=None, mended=True, limit=50)` | S0, hidden | The runs that need a look and ended since a moment, the last to end first: those that failed or were interrupted, and those that change things and ended `partial`. A cancelled run is what somebody asked for, so it is none. Each says when it ended and, in `ran_well`, the first later run that made the same call and ended well, by `runs rerun` or by itself. `dry_run` says whether it was a dry run. A good dry run counts for a dry run that failed and for no real one, as it did nothing of it; a good real one counts for both. Two calls are the same when history has the same params for both and keeps no value of them back: with a secret, a bind, a variable that it only counts, or a relative path, they may be two, so only a re-run says it then. What a caller saw of the thing it names is no part of the call (`as_seen`: a pipeline's `seen`), nor is how many rows it gets at a time (`only_how`), so one that was mended and run from its page ran well since. Its `id` says which one was meant, also under a new name: two calls with two ids are two, and where one has none, as in a terminal, the name decides. A call in another environment is another one, and so is another day's when `{date}` names its file: by the day the call has (`today`), or else the one here that it began on. A re-run that makes another day's file did not do it either. A cursor's run is the call of the query that handed it its SQL. A field that was given nothing keeps nothing back. `but` leaves out runs that were seen: `total` is how many there are without them, whatever `limit` tells, and `left_out` how many of them there would be. `but_refused` names operations that tell whoever asks what they refuse: a failed run of one is left out, and an interrupted one is not. `refusals=False` leaves out what a person typed (`typed`) and toft refused at once, before anything ran, and `refused` says how many: by the error's category (INVALID_INPUT, NOT_FOUND, or a code that ends in EXISTS), and never a job, a pipeline, a kit, the call of a preset, a call that took 3 seconds or longer, or one with something to tell in its report. `until`: only those that ended before then; `ids`: only those of these runs. `mended=False` leaves out those after which the same call ended well, and tells them apart: `mended` says how many, `mended_runs` which, as many as `limit`. It looks for a later good run of each that failed, also of those that `limit` cuts, so `total` and `mended` are both right: about 45 ms over 20,000 runs of two months, and about 2 s when 10,000 of them failed in the last days. What Today shows. |
| `runs.named(ids)` | S0, hidden | What each of these runs is (whole ids; from a tenant `personal:ID` too): its operation, what it was about, its status, when, and what opened its session; `missing` for one that history lost, `unread` for one of a history that can't be read (a warning names it). |
| `runs.kept` | S0, hidden | What is kept of a run's or a preset's call, for a terminal or a form that asks for the rest; it holds what `runs show` does. With `operation` and `params`: what would be kept of a call that was not made. |
| `runs.job_running` | S0, hidden | Makes a job's run its worker's (its pid and when it started), so it shows `running` while the worker runs, though the kernel that started it is gone. Child-only, run by the runtimes module as a job starts (`NOT_FOR_CALLER` for any other); not a run itself. |
| `runs.job_unbegun` | S0, hidden | Ends the run of a job that never began, as its kernel was killed before the worker had the call, so it shows as `interrupted`; its result's error is `INTERRUPTED` and says that nothing ran. An operation that keeps how its runs end is told of it, as with `runs.session_finished`. Child-only, run by the runtimes module (`NOT_FOR_CALLER` for any other); not a run itself. |
| `runs.job_cancelled` | S0, hidden | Ends the run of a job that was cancelled when who did was killed before that was written: in run history, and with an operation that keeps how its runs end. Child-only, run by the runtimes module (`NOT_FOR_CALLER` for any other); not a run itself. |
| `runs.session_finished` | S0, hidden | Ends each run a finished session left running, but its running jobs' (`keep`), so it shows as `interrupted`; its result is a failed result contract like any run's, whose error is `INTERRUPTED` (run it again). An operation that keeps how its runs end (`Handler.ends_with`: a pipeline's run) is told of each that was no dry run, and what it warns of is passed on. Child-only, run by the sessions module as it finishes a session (`SESSIONS_MODULE_ONLY` for any other); not a run itself. |

### Filters of `runs list`

| Flag | Keeps |
|---|---|
| `OPERATION` | Runs of this operation, or of every operation it starts: `storage` or `storage.trash`. |
| `--exact` | Runs of OPERATION itself only: `docs.daily --exact` leaves `docs.daily_carry` out. |
| `--level LEVEL` | Runs at this level: `personal` (made through `s.personal`) or `tenant`. |
| `--status STATUS` | Runs with this status: `running`, `interrupted`, `success`, `partial`, `failed`, `cancelled`. |
| `--failed` | `--status failed`. |
| `--since AGE` | Runs started within an age (`90s`, `30m`, `1h`, `2d`) or after a time (`2026-12-01`, `2026-12-01T09:30`, local time unless it names a zone). |
| `--all` | Child runs too. |
| `--where KEY=VALUE` | Runs whose history kept VALUE under KEY. Compared as text (`--where rows=3`); `true` and `false`, in any case, match a yes/no value (`--where dry_run=true`). `toft runs show ID` lists a run's keys under `result.report`. |
| `--artifact ID` | Runs that touched this artifact: its whole id, or `@last`. |
| `--find TEXT` | Runs that have each word of TEXT, in any order and any case, accents or not (no wildcards): in the operation, in a param's value, in the code or the first sentence of its error, or as the start of the run's id or of an artifact's it touched. `--find "ora-01555 orders"` finds the runs over `orders` that ended with that error. |
| `--module MODULE` | Runs of this module's operations. |
| `--in-environment NAME` | Runs made in this environment, or `-` for those in none. (`--environment` before `runs` picks the session's own.) |
| `--runtime NAME` | Runs that ran in this runtime, or `main`. |
| `--session TOKEN` | Runs of that session (`toft sessions list` has its token). |
| `--opened-by KIND` | Runs whose session was opened by a `notebook`, a `script`, the `cli` or the `console`. |
| `--before RUN_ID` | Runs older than this one: the last id of a page gives the next page. |
| `--wide` | More columns: what it was about (its first text param), module, where it ran, environment, what opened its session, the UTC start, the code and the first sentence of its error (at most 200 characters), the parent's operation. |
| `--limit N` | At most N runs (default 50). |

Tab offers the operations there are, and for `--module`, `--in-environment` and `--runtime` what this
tenant's history has, child runs' too: a runtime that was removed is still offered.

A bad `--since` (an empty one too), `--where`, `--before` or `--limit` is `INVALID_PARAMS`, with
an example in the hint. Over 100,000 runs a page takes under 0.1 s and the counts about as long;
`--find` with text that no run has reads them all, in half a second to a second and a half.

What is found and shown of an error is what history kept: redacted as the run ended, so a secret can't
be found by looking for its letters.

## Runs at personal

A tenant session reads personal through `s.personal`, and the runs it makes there are kept in
the session's tenant's history, at the level `personal`: list them with
`s.runs.list(level="personal")` (`toft runs list --level personal`). `s.personal.runs.list()`
reads personal's own history, the runs of personal sessions; when it finds nothing there, it
is `NO_RUNS` (`RUN_NOT_FOUND` for an id), and the hint names where the session's are.

## A run's call as a command

The console's **Copy as command** gives the `toft` command that makes a run's call, for bash and
PowerShell alike. A param that history dropped is a placeholder, `--password <password>`: type it
there. Values that a shell would change (a line end, a quote, `$`, `%`) are written as escapes, after
`toft --escaped` (see `--escaped` in [cli](../cli/README.md)). A call that can't be written so that it
is the same call again is `NO_COMMAND`: run it again instead.

## Naming a run

`RUN_ID` takes the full id, its first characters when only one run starts with them
(`toft runs show 01JF3`; any case), or `@last-run`: this tenant's latest top-level run (at
the level of the call: from `s.personal`, personal's own). In a terminal, Tab completes the
latest run ids and `@last-run`.

The latest run is the one that came in last, and so the list and its pages go: not by the time that a
run says it began, nor by its id, which begins with that time. A computer's clock may be put back, and
the runs from before that would stand on top until their hour had come *(2026-12-30, ticket 99)*. The
times you see are what the clock said. `--since` goes by them. A run that was going on as the clock was
put back ends before it began by them: it has no duration.

## Errors

| Code | When | Hint |
|---|---|---|
| `RUN_NOT_FOUND` | No run has that id, or starts with it. | `toft runs list`, or `@last-run`; from `s.personal`, `s.runs.list(level="personal")`. Of a run that `runs gc` may have deleted, that. |
| `RUNS_NEEDED_UNKNOWN` | `runs gc` in a level that has the catalog of a plugin that is not installed: nobody can say which runs it still needs. | Install the plugin again, or move its catalog away. |
| `RUNS_INDEX_STALE` | `runs gc` while the index of which run changed what is out of step. | `toft runs doctor --repair`, then again. |
| `HISTORY_KEEPS_SIZE` | A warning: `runs gc` deleted the runs, and the file is as large as before, as another program has it or much of it stays. New runs use the room. | Run it again later, or delete more. |
| `FILTER_FINDS_NOTHING` | A warning: `runs list` or `runs counts` found no run, and no run has the name that a filter gives (an operation, a module, an environment, a runtime). | The closest one, and where to see what there is. |
| `RUN_ID_AMBIGUOUS` | Several runs start with it; the message lists them. | Type more of the id. |
| `NO_RUNS` | `@last-run` before any run is recorded; from `s.personal`, any read that finds none. | Run an operation first, or pass an id; from `s.personal`, `s.runs.list(level="personal")`. |
| `INVALID_PARAMS` | A bad filter: `--since`, `--where`, `--before`, `--limit`, or `--failed` with another `--status`; both `--after` and `--before` for a log; or less than an hour for `runs gc`. | An example of each. |
| `RUN_STILL_RUNNING` | `runs rerun` of a run that has not ended. | Wait for it, or `toft runs cancel RUN_ID`. |
| `RERUN_REFUSED` | A run or a preset whose call would not be the same one here: a child run, another level or environment, a cursor, an operation only toft calls. | Where or how to make it. |
| `PARAMS_CHANGED` | The operation no longer takes a param the call had. | See its `--help`, and make the call itself. |
| `PARAMS_NOT_KEPT` | The params were too long to keep. | Make the call itself. |
| `MISSING_PARAMS` | The call has params to give again; it names each and why. | Run it in a terminal, or give each by its flag or by name. |
| `CONFIRM_REQUIRED`, `NOT_CONFIRMED` | The call deletes, stops or replaces something, and nobody said yes. | `--confirm`, or answer `y`. |
| `PRESET_NOT_FOUND` | No preset has that name; the closest one is named. | `toft runs presets`. |
| `PRESET_EXISTS` | The name is taken. | Another name, or `--if-exists overwrite`. |
| `PRESET_CHANGED` | The preset was saved again since the save that the call names (`saved_at`), so it may make another call. | `toft runs preset_show NAME`, then run what it calls now; in the console, reload the page. |
| `PRESET_VALUE_REFUSED` | A warning: a value the preset has is one its operation takes no longer. | What it takes now; give another with the run, or save the preset again. |
| `PERSONAL_NOT_COPIED` | Personal's preset was run in a tenant. | Take a copy, and run that: `toft use personal:NAME`. |
| `SECRET_IN_TEXT` | A preset's name or description holds a secret or a bound value of its call. | Leave it out. |
| `INVALID_CONFIG` | `RunsConfig` out of range (`max_log_bytes` below 0, `keep_log_days` below 1). | The range, with an example. |
| `NOT_A_RUNNING_JOB` | `runs cancel` of a run that is no running job: it ended, it is a cursor (which closes with its session), it runs in main and waits for no program, or another process runs it. A conflict: the run is there, in another state. | What the hint says: where the run can be stopped (the console's page, the other terminal, the notebook), or `toft runs show RUN_ID`. |
| `NOT_CANCELLABLE` | `runs cancel` of a call whose program would leave something half changed: a runtime's reset or install, a build, a format, a git checkout. The message says which. | Wait: it ends by itself. Follow it: `toft runs log RUN_ID`. |

## For module authors

A module that keeps a run's id and follows it later, or shows how the last run of each of its things
went, tells `runs.gc` so: it lists a subclass of `toft.dispatch.needed_runs.NeedsRuns` as
`<module>.needs_runs`. The plugins' README, "Keeping a run's id", has the rest.

An operation that should never be a run sets `recorded = False` (its recorded child runs hang
under the nearest recorded run). One whose report keys are worth filtering on names them in
`history_keys`: `history_keys = ("rows", "dry_run")`. Leave out any key whose value could be
a secret, rows or a file's text. An operation that resolves a secret no param held marks it,
`self.context.mark_secret(value)`, so its callers' logs and errors are redacted of it. See
the dispatch README for the `RunStore` this module provides (`ModuleSpec.run_store`,
`RunHistory.for_session`).

## Tests

```sh
uv run pytest tests/unit/runs tests/unit/dispatch/test_run_history.py
```
