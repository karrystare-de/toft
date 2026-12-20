# 27: Selection, auto install, expiry, locks and the runtime executor

**What to build:** A runtime operation now runs as a real job. The runtimes module's executor
gets a temp scope from storage, plans the call, picks or builds a runtime with every feature it
needs (installing into `default` on first use, making an `auto-*` runtime on a conflict),
starts the worker there through `storage.env_spawn`, sends one ticket, receives one result and
applies its effects. A runtime is locked so it never changes while a call or an open cursor
uses it, a stale or expired one is rebuilt first, and Ctrl-C stops the job cleanly. A
`fetch_many` cursor keeps its worker and runtime until it closes or sits idle too long.

**Blocked by:** 11 Temp scopes, the sweep and Doctor, 22 The worker, 23 Worker cursors, 26 The
runtimes module

**Status:** done

**Design:** "Choosing a runtime", "Expiry", "Settled when it was built (Task 15a)", "Settled
when it was built (Task 15b)", "Settled when it was built (Task 15c)", "Results, effects and
run history", "Cursors (`fetch_many`)"

**Port from:** debox plan Task 15 (built as 15a, 15b and 15c); debox
`src/debox/runtimes/{select,locks,ensure,executor,process}.py`, `src/debox/storage/procs.py`,
`src/debox/dispatch/calls.py` and `src/debox/core/locks.py`, with
`tests/unit/runtimes/test_select.py`, `test_locks.py`, `test_executor.py` and
`test_cursors.py`, at 1291f13.

## Acceptance criteria

- [x] Selection uses a ready, unexpired runtime that matches main's toft version and has every
  feature, preferring `default`, then the fewest extra features, then the most recently used;
  pipeline runtimes are never chosen. Otherwise the missing features are installed into
  `default`, which the first runtime call creates with toft only.
- [x] `ENV_CONFLICT` in `default` makes `auto-<8 hex of the sorted features>` with exactly
  those features, in one build; `PACKAGES_UNAVAILABLE` never makes a runtime.
- [x] With `auto_install` or `auto_create` off, the call fails with `FEATURE_MISSING`, naming the
  flag that stopped it and the exact `toft runtimes install NAME F...` or
  `toft runtimes create NAME --features F ...` command. A runtime the plan names that lacks a
  feature is `FEATURE_MISSING` with nothing installed, and one that does not exist
  `RUNTIME_NOT_FOUND`, leaving no lock folder.
- [x] A runtime past its expiry is marked `expired` and never chosen. `default` and pipeline
  runtimes past theirs, broken ones and ones built from another checkout are rebuilt
  (`env_reset`); ones built for another toft version, with a changed plugin `pyproject.toml` or
  a missing `.venv` are synced (`env_sync`). Each step prints a progress line on stderr, also in
  a notebook (`runtime default: installing db[oracle] (first use)`, `rebuilding it, as ...`).
- [x] Two threads making the first runtime call build `default` once. A row still `building`
  whose builder died is marked broken (`INTERRUPTED`) and rebuilt. A change waits for the calls
  and open cursors using the runtime, saying so on stderr, then fails with `RUNTIME_BUSY` after
  `busy_wait_s`, naming what holds it; a lock folder that can't be written is
  `RUNTIME_LOCK_FAILED`.
- [x] One call runs as: temp scope, plan, runtime made ready, worker started through
  `storage.env_spawn`, one ticket out, one result in, effects applied, value read memory-mapped
  from its file. The report and run history gain `runtime`, `installed` and `ticket_id`, never
  the ticket, and a listing keeps its own shape.
- [x] A worker that dies is `RUNTIME_CRASHED` with its exit code and the hint
  `toft runtimes reset NAME` (see the Comment of 2026-12-21). A worker that does not exit within
  30 s of its result is killed and its result still applied, with `WORKER_NOT_EXITED`; a channel
  failure kills and reaps the worker.
- [x] Ctrl-C during a call kills the worker and what it started (on Windows through its job
  object), records the run `cancelled`, discards the temp scope and frees the runtime.
- [x] A cursor keeps its worker, its runtime's use lock and its temp scope until it closes; each
  next batch is one request on its channel, and every close applies the final result in main. A
  worker that dies closes the cursor FAILED with nothing applied.
- [x] A cursor with no request for `cursor_idle_s` is closed by its idle watch: the runtime is
  freed at once, and the effects are applied at the session's next safe point with a
  `CURSOR_IDLE_CLOSED` warning. A later step on that id is `CURSOR_NOT_FOUND` saying it idled
  (hint names `cursor_idle_s` and `toft runs show <id>`); a worker that does not answer the idle
  close in time is killed (`CURSOR_NOT_CLOSED`).
- [x] Tests use a fake worker process over real pipes, plus one real `python -m toft.worker` for
  a call and one for a cursor; no secret marker reaches a report, an error, run history or a
  file.
- [x] The runtimes README describes selection, the progress lines, locks and cursors, and the
  plan's ticket status is updated.

## Comments

- 2026-12-18, from ticket 22: the bounds on a worker are already built and tested in
  `toft.dispatch.channel.WorkerChannel`: after its result a worker has `EXIT_WAIT_S` to end its
  output and exit, or it is killed and the result still counts (`WORKER_NOT_EXITED` in
  `warnings`); `stop()` kills and reaps it; a drain thread (`_Drain`) reads what follows the
  result without holding it; and `close_pipes()` closes main's ends once nothing reads them.
  The executor uses these rather than writing its own.
- 2026-12-18, from ticket 23: a worker serving a cursor outlives main for as long as its
  current batch takes. When main is killed mid-batch, the worker learns it only when that
  batch ends and its next write or read fails; then it closes the source and exits. A source
  that hangs keeps the worker, and the secrets in its memory, alive for good. Tie the
  worker's life to main's when the executor starts it: on Windows, a job object with
  kill-on-close holding the worker; on POSIX, a parent-death signal (Linux
  `PR_SET_PDEATHSIG`) or a process group. Ticket 25 starts the worker outside main's console group, so a
  console Ctrl-C does not reach it; this ticket covers main dying without warning.
- 2026-12-18, from ticket 25: `storage.envs.start` starts the runtime's Python outside main's
  console group: `CREATE_NEW_PROCESS_GROUP` on Windows, `start_new_session=True` on POSIX
  (tested in `tests/unit/storage/test_env_ops.py`). When `procs` replaces `envs.start`, it
  keeps this, so a Ctrl-C in main's terminal reaches main alone and the executor stops the
  worker through its channel.
- 2026-12-18, from ticket 26's review: a create that storage refused (`PACKAGES_UNAVAILABLE`,
  say) leaves `runtimes/NAME` with no `runtime.toml`, and its row `broken`. `env_reset` reads a
  missing `runtime.toml` as an empty definition, so `runtimes reset NAME` (built in ticket 26)
  builds it with toft alone and it is `ready` (tested with real uv in
  `tests/integration/test_runtimes_uv.py`). The automatic rebuild of a broken runtime here
  meets the same scope: rebuilding it empty loses the features its create asked for, so
  install them after the rebuild (the plan's features), as `runtimes install` would. `reset`
  goes through `RuntimeChanges.change`, so the change lock this ticket adds covers it too.
- 2026-12-21, from this ticket's review: no hint may name a command that does not exist yet,
  and `toft runtimes doctor` is ticket 28's. Until it lands, every hint that fixes a runtime
  leads with `toft runtimes reset NAME` (the shared `channel.doctor_hint`: RUNTIME_CRASHED,
  WORKER_NOT_EXITED, CURSOR_NOT_CLOSED, TICKET_MISMATCH, CHANNEL_CORRUPT), so the RUNTIME_CRASHED
  criterion above quotes that hint instead of `toft runtimes doctor NAME, then toft runtimes
  reset NAME`. `tests/unit/runtimes/test_hints.py` now scans `dispatch/channel.py` and the other
  files that build these hints and evaluates the builders, so it catches a command a builder
  writes.
