# 09: Runs and their logs

**What to build:** Every dispatch, top-level or child, becomes a recorded run in the tenant's
run history, carrying the session it ran in, its sanitized params, its result and the artifacts
it touched. What a call writes to stderr is kept as the run's log, redacted, capped and pruned
after a month. The owner looks back with `toft runs list`, `show` and `log`, and names the
latest run as `@last-run`.

**Blocked by:** 08 The CLI and the Python facade

**Status:** ready-for-agent

**Design:** "Runs (module `runs`)", "The Dispatcher"

**Port from:** debox foundation plan Task 12
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox `src/debox/runs/`
at 1291f13. Run logs and the session token on each run are new in toft.

## Acceptance criteria

- [ ] `runs` provides the `RunStore` the session injects. Every dispatch writes a run with id,
      operation, module, tenant, environment, parent_run_id, caller, session token, status,
      started_at, finished_at, sanitized params, the result contract and the ids of the
      artifacts it touched; a child run carries its parent's id.
- [ ] Params are sanitized before they are stored, and a run keeps the report keys its handler
      names in `history_keys`. A test passes a marker secret as a secret field and as a bind
      value, and finds it nowhere in the runs catalog file, including when the call fails.
- [ ] A run's status is `running`, `success`, `partial`, `failed` or `cancelled`; a call stopped
      with Ctrl-C is `cancelled`, and a run whose process ended while it ran shows as
      `interrupted`.
- [ ] What a call writes to stderr is kept as its run's log, redacted the way errors are (the
      marker secret never appears), and capped at `RunsConfig.max_log_bytes` (default 1 MiB),
      keeping the end and saying how much was cut. A log older than `RunsConfig.keep_log_days`
      (default 30) is pruned while its run stays.
- [ ] `toft runs list` shows runs newest first with status and duration, filtered by operation
      prefix, `--status`, `--failed`, `--since` (an age like `2d` or an ISO time), `--all`
      (child runs too) and `--limit`. `--where KEY=VALUE` matches a key run history keeps,
      compared as text, with `true` or `false` in any case matching a yes/no value. A bad
      `--where`, `--since` or `--limit` is `INVALID_PARAMS` with an example.
- [ ] `toft runs show ID` takes a full id, a unique first part of one, or `@last-run`, and shows
      the params, the result, the artifacts and the child runs as a tree. An ambiguous prefix
      is `RUN_ID_AMBIGUOUS` listing the matches; an unknown id is `RUN_NOT_FOUND` with the hint
      `toft runs list`.
- [ ] `toft runs log ID` prints the run's log, and says so when the log was pruned or the run
      wrote none.
- [ ] `runs.recent` returns the latest runs with the artifacts they touched, and `@last-run`
      resolves to this tenant's latest top-level run in the CLI and the facade.
- [ ] Every runs command takes `--json`, and run ids complete in the shell.
- [ ] The runs README explains history, logs, filters and `@last-run`; `RunsConfig` fields have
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
