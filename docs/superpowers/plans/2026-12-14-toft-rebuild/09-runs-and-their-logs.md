# 09: Runs and their logs

**What to build:** Every dispatch, top-level or child, becomes a recorded run in the tenant's
run history, carrying the session it ran in, its sanitized params, its result and the artifacts
it touched. What a call writes to stderr is kept as the run's log, redacted, capped and pruned
after a month. The owner looks back with `toft runs list`, `show` and `log`, and names the
latest run as `@last-run`.

**Blocked by:** 08 The CLI and the Python facade

**Status:** done

**Design:** "Runs (module `runs`)", "The Dispatcher"

**Port from:** debox foundation plan Task 12
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox `src/debox/runs/`
at 1291f13. Run logs and the session token on each run are new in toft.

## Acceptance criteria

- [x] `runs` provides the `RunStore` the session injects. Every dispatch writes a run with id,
      operation, module, tenant, environment, parent_run_id, caller, session token, status,
      started_at, finished_at, sanitized params, the result contract and the ids of the
      artifacts it touched; a child run carries its parent's id.
- [x] Params are sanitized before they are stored, and a run keeps the report keys its handler
      names in `history_keys`. A test passes a marker secret as a secret field and as a bind
      value, and finds it nowhere in the runs catalog file, including when the call fails.
- [x] A run's status is `running`, `success`, `partial`, `failed` or `cancelled`; a call stopped
      with Ctrl-C is `cancelled`, and a run whose process ended while it ran shows as
      `interrupted`.
- [x] What a call writes to stderr is kept as its run's log, redacted the way errors are (the
      marker secret never appears), and capped at `RunsConfig.max_log_bytes` (default 1 MiB),
      keeping the end and saying how much was cut. A log older than `RunsConfig.keep_log_days`
      (default 30) is pruned while its run stays.
- [x] `toft runs list` shows runs newest first with status and duration, filtered by operation
      prefix, `--status`, `--failed`, `--since` (an age like `2d` or an ISO time), `--all`
      (child runs too) and `--limit`. `--where KEY=VALUE` matches a key run history keeps,
      compared as text, with `true` or `false` in any case matching a yes/no value. A bad
      `--where`, `--since` or `--limit` is `INVALID_PARAMS` with an example.
- [x] `toft runs show ID` takes a full id, a unique first part of one, or `@last-run`, and shows
      the params, the result, the artifacts and the child runs as a tree. An ambiguous prefix
      is `RUN_ID_AMBIGUOUS` listing the matches; an unknown id is `RUN_NOT_FOUND` with the hint
      `toft runs list`.
- [x] `toft runs log ID` prints the run's log, and says so when the log was pruned or the run
      wrote none.
- [x] `runs.recent` returns the latest runs with the artifacts they touched, and `@last-run`
      resolves to this tenant's latest top-level run in the CLI and the facade.
- [x] Every runs command takes `--json`, and run ids complete in the shell.
- [x] The runs README explains history, logs, filters and `@last-run`; `RunsConfig` fields have
      help; ticket 09 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 17 (the planner): `planner.profile` child-dispatches
  `vault.secret`, so its result, the secret in its report, reaches `RunStore.finished` like
  any run's. `history_keys` must drop it: `vault.secret` keeps no report key.
- 2026-12-17, from ticket 08: `@last-run` is filled through `ModuleSpec.shortcuts`, not in
  `toft.session`. The runs module declares
  `ModuleSpec(..., shortcuts={"@last-run": Shortcut({"run"}, find)})` (`Shortcut` and
  `SHORTCUT_WORDS` are in `toft.dispatch`); `find(dispatch, complete)` returns the name the
  word stands for, dispatching at the level of the call it serves. Registering refuses a word
  toft lacks (`SHORTCUT_UNKNOWN`) and a second module filling one word (`SHORTCUT_EXISTS`).
  Until it is filled the word is `NOT_AVAILABLE`, and Tab offers it only once it is.
- 2026-12-17, when it was built (with the fixes from its two reviews, standards and spec):
  - **Redaction is one text scrubber in core**, `toft.core.redact`, used for logs, error
    messages and the text in stored params. It replaces each of the call's secret values
    (as typed, `%`-encoded, `+`-encoded and decoded), the value after a secret's name in any
    case or prefix (`PGPASSWORD=`, `DB_PASSWORD:`, `"client_secret": "..."`, `?sig=`,
    `apikey`, `Authorization: Bearer`/`Basic`), and a connection string whole by
    `<connection string>`: a URL with user info, to the last `@` before the host (so a
    password holding `@`, `/` or `:` goes, and a token-only user), Oracle `user/pw@host`,
    and `key=value` pairs naming two or more connection keys. `SECRET_KEY` is
    `redact.SECRET_NAME`, matched whole. Error messages stay, redacted (the call: keep them,
    they say what failed).
  - **Bound values** are redacted whatever their length: from `REDACT_MIN` (4) characters
    anywhere, shorter ones as whole tokens. The cost (a bound `2026` hides the year in
    dates) is in the runs README. Timing, one `Scrubber` over a 1 MiB log: 10,000 values and
    1,000 short ids, one in every line, 0.41-0.44 s; 50 of them present, 0.24-0.26 s; build
    0.03 s.
  - **A log is redacted before it is cut.** Memory holds the raw end; where it dropped the
    front, `Scrubber.reach` more characters go, so no piece of a secret is kept at a cut.
  - **What resolves a secret marks it**: `HandlerContext.mark_secret(value)` adds it to the
    call's redaction set (ticket 19's vault must call it; its ticket has the note).
  - **The tee** is on from the session's open to its close, found by identity (never twice,
    never doubling a line under a library's wrapper), with an RLock. A logging handler made
    before the session opened, writing to stderr, is pointed at a tee while it is on.
  - **A child dispatched from a handler's own thread** hangs under its module's latest call
    in progress, and what the thread writes meanwhile goes to the call's log.
  - **Metrics** that are no finite number fail the call with `INVALID_RESULT`.
  - **Level** (the call, answering ticket 07's note): runs through `s.personal` stay in the
    tenant's history with `level` `personal`; `runs list` and `show` show it,
    `runs.list --level` filters on it, and `s.personal.runs.*` finding nothing is `NO_RUNS`
    (or `RUN_NOT_FOUND`) naming `s.runs.list(level="personal")`.
  - **Pruned logs** are overwritten (`Catalog.SECURE_DELETE`, a WAL checkpoint after a prune).
  - `--since ""` is `INVALID_PARAMS`; a mistyped int in the CLI gets its default as the
    example (`--limit 50`). `RunStore.started` takes one `RunStart`; rows are dataclasses;
    statuses are spelled once. The session and CLI tests keep fake run stores (runs left out
    of their `MODULES`), so a runs change never changes them.
  - The review's probes are tests now (`test_no_secret_any_other_way_reaches_...`,
    `test_runlog.py`). A plain, non-secret param stays in history as given, by design.
