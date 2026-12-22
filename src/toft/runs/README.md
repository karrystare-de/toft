# runs: run history and each call's log

Every call is a **run**. This module, `runs`, keeps the tenant's run history in its `runs`
catalog (`TOFT_HOME/tenants/<tenant>/catalogs/runs.sqlite`): what ran, when, for whom, how
it ended and what it wrote to stderr. The session writes it; `toft runs` reads it.

```sh
uv run toft --tenant acme runs list                  # the latest calls, newest first
uv run toft --tenant acme runs list --failed --since 2d
uv run toft --tenant acme runs show @last-run        # the last call: params, result, child runs
uv run toft --tenant acme runs log @last-run         # what it wrote to stderr
uv run toft --tenant acme runs counts --since 7d     # how many runs each filter would leave
uv run toft --tenant acme runs cancel RUN_ID         # stop a running job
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
and as it ends. A CLI command records its call the same way; the tenant commands and shell
completion record nothing.

| Field | What it is |
|---|---|
| `run_id` | The run's id: time-ordered, so the newest sorts last. |
| `operation`, `module`, `safety_tier` | What ran. |
| `tenant`, `environment` | Where it ran. `tenant` is `personal` for a read of personal from a tenant session; such a run is kept in the tenant's history, never personal's. |
| `level` | `personal` for a run at personal (through `s.personal`, or in a personal session), else `tenant`. `runs list` shows it and filters on it. |
| `parent_run_id`, `caller` | The run that started it, and the module that called it. Empty for a call you made. |
| `handed_by`, `handed_to` | A saved query's `fetch_many` is two runs, neither the other's child: `query.fetch_many`, which finds the SQL, and the `db.fetch_many` it opens, whose id is the cursor. Each names the other here, and the second is `about` what the first was asked for. |
| `session_id` | The session's token (a notebook's or a script's), or the CLI command's own id. |
| `opened_by`, `notebook` | What opened that session: `notebook`, `script`, `cli` or `console`; and a notebook's file name, never its folder. Empty for a run older than this was kept. |
| `runtime` | The runtime it ran in; empty for a run in main. `runs show` and `runs list --wide` give it as `runs_in`, with `main` for main. |
| `status` | `running`, `success`, `partial`, `failed` or `cancelled` (Ctrl-C or SIGTERM stopped it, or `toft runs cancel`). A run still `running` whose process has ended, or whose session was finished (see the sessions README), shows as `interrupted`; a job's run is its worker's, and runs while the worker does, its kernel gone or not. |
| `started_at`, `finished_at` | When it started and ended, in UTC. A run inside a runtime keeps the runtime's times, held within its parent run's. |
| `params` | Its params, sanitized: secret fields and bind values are `<redacted>`, and so is a secret quoted in any other text. |
| `result` | The result contract as history keeps it: of the report, only the keys the operation names in `history_keys` (short values only), and every warning and error, redacted. |
| `artifacts` | The ids of the artifacts it touched. |

The caller always gets the whole result; only history keeps less. An operation that returns
a secret (`vault.secret`) names no history key, so its secret is never stored.

Reading run history is not itself a run: `runs.list`, `counts`, `show`, `recent` and `log` are not
recorded, and neither is the session's bookkeeping. So `@last-run` names your own last call.

## Logs

What a call writes to stderr still reaches the terminal (or the notebook's cell), and a copy
is kept as its run's **log**. A call's child runs write into the same log, in order, so it
reads as the call happened; `toft runs log CHILD` names the run that holds it. A job's log
(a runtime call's) is what its worker wrote, on stdout and stderr, scrubbed by the worker
before it reached the disk; a session that finishes the job after its kernel is gone reads
the whole file and keeps it the same way: redacted first, then cut, and `cut` says how much.
While the job runs, `toft runs log` reads that file as it is, from any session or a terminal,
redacted again by names and shapes (the values a call marked secret are known to its worker
only, which has scrubbed them).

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
again. A secret longer than 8 KB that begins before a part is not seen from inside it (its
worker scrubbed it whole).

- **Redacted, then capped.** Before anything is cut, a log has each secret of the call
  replaced (`toft.core.redact`): the values of its secret fields and bind values, and of
  what an operation marked secret (`vault.secret` marks what it resolves), as typed,
  `%`-encoded, `+`-encoded or decoded; the value after a secret's name (`PGPASSWORD=...`,
  `"client_secret": "..."`, `?sig=...`, `Authorization: Bearer ...`); a token known by its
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
| `runs.list` | S0 | Top-level runs, newest first, with status, start, duration, how many child runs and the parent. Filters below. |
| `runs.counts` | S0 | How many runs each filter would leave: `total`, and for `status`, `module`, `in_environment`, `runtime` and `opened_by` each value with its runs. Takes the filters below but `--before`, `--wide` and `--limit`; a filter's own counts leave that filter out. |
| `runs.show RUN_ID` | S0 | One run: what it was about, its params, result, artifacts and child runs as a tree (each level indented, with what it was about and where it ran); `job` says it is a running job, which `runs cancel` stops. |
| `runs.log RUN_ID` | S0 | The run's log, live for a running job, with how many bytes it wrote and how many were cut, or a note saying why there is none. `--after`, `--before` and `--limit` read a part. |
| `runs.recent` | S0 | The latest runs, child runs too, with the artifacts they touched (`--top-level` leaves child runs out). What `@last-run` and completion read. |
| `runs.cancel RUN_ID` | S1 | Cancels a running job, from any session or a terminal: its worker is told to stop (the call is interrupted), ended with what it started after 5 s, and the run is recorded `cancelled`, keeping where it ran (`runtime`, `installed`, `ticket_id` under `result.report`, as `--where` reads them) and what its worker wrote, though its kernel is gone; nothing it would have written is applied. |
| `runs.job_running` | S0, hidden | Makes a job's run its worker's (its pid), so it shows `running` while the worker runs, though the kernel that started it is gone. Child-only, run by the runtimes module as a job starts (`NOT_FOR_CALLER` for any other); not a run itself. |
| `runs.session_finished` | S0, hidden | Ends each run a finished session left running, but its running jobs' (`keep`), so it shows as `interrupted`; its result is a failed result contract like any run's, whose error is `INTERRUPTED` (run it again). Child-only, run by the sessions module as it finishes a session (`SESSIONS_MODULE_ONLY` for any other); not a run itself. |

### Filters of `runs list`

| Flag | Keeps |
|---|---|
| `OPERATION` | Runs of this operation, or of every operation it starts: `storage` or `storage.read`. |
| `--level LEVEL` | Runs at this level: `personal` (made through `s.personal`) or `tenant`. |
| `--status STATUS` | Runs with this status: `running`, `interrupted`, `success`, `partial`, `failed`, `cancelled`. |
| `--failed` | `--status failed`. |
| `--since AGE` | Runs started within an age (`90s`, `30m`, `1h`, `2d`) or after a time (`2026-12-01`, `2026-12-01T09:30`, local time unless it names a zone). |
| `--all` | Child runs too. |
| `--where KEY=VALUE` | Runs whose history kept VALUE under KEY. Compared as text (`--where rows=3`); `true` and `false`, in any case, match a yes/no value (`--where dry_run=true`). `toft runs show ID` lists a run's keys under `result.report`. |
| `--artifact ID` | Runs that touched this artifact: its whole id, or `@last`. |
| `--find TEXT` | Runs with TEXT in the operation or in a param's value (any case, no wildcards), or whose id, or an artifact's they touched, starts with it. |
| `--module MODULE` | Runs of this module's operations. |
| `--in-environment NAME` | Runs made in this environment, or `-` for those in none. (`--environment` before `runs` picks the session's own.) |
| `--runtime NAME` | Runs that ran in this runtime, or `main`. |
| `--session TOKEN` | Runs of that session (`toft sessions list` has its token). |
| `--opened-by KIND` | Runs whose session was opened by a `notebook`, a `script`, the `cli` or the `console`. |
| `--before RUN_ID` | Runs older than this one: the last id of a page gives the next page. |
| `--wide` | More columns: what it was about (its first text param), module, where it ran, environment, what opened its session, the UTC start, the parent's operation. |
| `--limit N` | At most N runs (default 50). |

A bad `--since` (an empty one too), `--where`, `--before` or `--limit` is `INVALID_PARAMS`, with
an example in the hint. Over 100,000 runs a page takes under 0.1 s and the counts about as long;
`--find` with text that no run has reads them all, in about half a second.

## Runs at personal

A tenant session reads personal through `s.personal`, and the runs it makes there are kept in
the session's tenant's history, at the level `personal`: list them with
`s.runs.list(level="personal")` (`toft runs list --level personal`). `s.personal.runs.list()`
reads personal's own history, the runs of personal sessions; when it finds nothing there, it
is `NO_RUNS` (`RUN_NOT_FOUND` for an id), and the hint names where the session's are.

## Naming a run

`RUN_ID` takes the full id, its first characters when only one run starts with them
(`toft runs show 01JF3`; any case), or `@last-run`: this tenant's latest top-level run (at
the level of the call: from `s.personal`, personal's own). In a terminal, Tab completes the
latest run ids and `@last-run`.

## Errors

| Code | When | Hint |
|---|---|---|
| `RUN_NOT_FOUND` | No run has that id, or starts with it. | `toft runs list`, or `@last-run`; from `s.personal`, `s.runs.list(level="personal")`. |
| `RUN_ID_AMBIGUOUS` | Several runs start with it; the message lists them. | Type more of the id. |
| `NO_RUNS` | `@last-run` before any run is recorded; from `s.personal`, any read that finds none. | Run an operation first, or pass an id; from `s.personal`, `s.runs.list(level="personal")`. |
| `INVALID_PARAMS` | A bad filter: `--since`, `--where`, `--before`, `--limit`, or `--failed` with another `--status`; or both `--after` and `--before` for a log. | An example of each. |
| `INVALID_CONFIG` | `RunsConfig` out of range (`max_log_bytes` below 0, `keep_log_days` below 1). | The range, with an example. |
| `NOT_A_RUNNING_JOB` | `runs cancel` of a run that is no running job: it ended, or it is a cursor (which closes with its session). A conflict: the run is there, in another state. | `toft runs show RUN_ID`; the running jobs: `toft sessions list`. |

## For module authors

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
