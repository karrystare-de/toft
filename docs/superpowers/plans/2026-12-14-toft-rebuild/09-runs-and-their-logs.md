# 09: Runs and their logs

**What to build:** Every dispatch, top-level or child, becomes a recorded run in the tenant's
run history, carrying the session it ran in, its sanitized params, its result and the artifacts
it touched. What a call writes to stderr is kept as the run's log, redacted, capped and pruned
after a month. The owner looks back with `toft runs list`, `show` and `log`, and names the
latest run as `@last-run`.

**Blocked by:** 08 The CLI and the Python facade

**Status:** in-progress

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
- 2026-12-17, paused mid-review. The owner paused all work; two reviews (standards, spec)
  listed 17 items. Done, with their commits:
  - 1 (a log's cap kept part of a secret): `Capture` holds the raw end, `log()` scrubs, drops
    `Scrubber.reach` characters after a memory trim, then cuts at a line start. b2b16a5.
  - 2 (metrics unchecked): INVALID_RESULT for a key that is no str or a value that is no
    finite int or float. 3213cde.
  - 3 (free-text redaction): one scrubber, `toft.core.redact` (names, URL user info to the
    last `@`, Oracle `user/pw@host`, conninfo with 2+ known keys as `<connection string>`,
    %/+/decoded forms). 96440a2. `HandlerContext.mark_secret`, tested with a fake vault
    child. 3213cde.
  - 4 (bound values): whole tokens under `REDACT_MIN`, anywhere from 4 up; the 2026 cost is
    in the runs README. 96440a2, e1ce0bf. Measured: 10,000 values and 1,000 short ids over a
    1 MiB log scrub in 0.44-0.56 s when every line holds one, 0.25-0.34 s when 50 appear
    (build 0.03 s).
  - 5 (secure delete): `Catalog.SECURE_DELETE`, a WAL checkpoint after a prune. e1ce0bf.
  - 6 (a thread's child had no parent): per-module frames of calls in progress. 3213cde.
  - 7 (level): `RunStart.level`, a `level` column, `runs.list --level`, NO_RUNS/RUN_NOT_FOUND
    from `s.personal` naming `s.runs.list(level="personal")`. The call: runs through
    `s.personal` stay in the tenant's history, at level `personal`. 3213cde, e1ce0bf.
  - 8 (the tee): the session holds it from open to close, found by identity, an RLock.
    b2b16a5. 9 (`--since ""`, `--limit abc`), 11 (`_refuse_below_one`), 14 (row dataclasses,
    statuses once, `RunHistory.for_session`), 15 (`human_size`): e1ce0bf. 10: b2b16a5.
    12: 96440a2. 13: 3213cde. 15 (repeated assertion), 16 (fake stores), 17 (GLOSSARY):
    e96ca3d.

  Left:
  - Ticket 19's note (part of item 3): in 19's `## Comments`, say the vault calls
    `self.context.mark_secret(value)` for each secret it resolves (so callers' logs and errors
    are redacted of it), and that `SECRET_KEY` is now `toft.core.redact.SECRET_NAME`,
    matched whole (`is_secret_name`), for SECRET_IN_SETTINGS.
  - Run the review's probes against the branch (scratchpad `review/`: leak.py, edges.py,
    levels.py, thr.py, progress.py, threads.py; reentrant.py and reentrant2.py already
    finish). Each takes a fresh TOFT_HOME as argv[1].
  - Replace this note with the "when it was built" note (the fixes and calls above), set
    `Status: done`, update PR #18's body, run every check, and merge origin/main if it moved
    (ticket 10 adds a line to MANAGING too).
