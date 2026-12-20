# 28: Runtime maintenance, explain and Doctor

**What to build:** The owner can look after runtimes: `toft runtimes doctor NAME` tests one in
place, `test` runs a plugin's tests in it, `reset` rebuilds it, `download` fills the store
before going offline, `remove` trashes one and `gc` clears what nobody uses.
`toft runtimes explain OPERATION --flag value` shows what a call would need and be allowed, by
name, without running it. `toft runtimes doctor` (part of `toft doctor`) lists each runtime's
first problem with the command that fixes it, and an end-to-end test builds a real runtime
offline and runs calls through it.

**Blocked by:** 27 Selection, auto install, expiry, locks and the runtime executor

**Status:** ready-for-agent

**Design:** "Operations", "Expiry", "Settled when it was built (Task 16a)", "Settled when it
was built (Task 16b)", "Doctor"

**Port from:** debox plan Task 16 (built as 16a and 16b; its `check` is `doctor NAME`, its
`fetch` is `download`); debox `src/debox/runtimes/{maintenance,explain,doctor,common}.py`,
`src/debox/storage/envgc.py`, `src/debox/dispatch/explain.py`, `tests/unit/runtimes/test_maintenance.py`,
`test_explain.py`, `test_doctor.py` and `tests/e2e/test_runtime_e2e.py` at 1291f13.

## Acceptance criteria

- [ ] `toft runtimes reset NAME [--dry-run]` rebuilds from `runtime.toml` and restarts the
  expiry. `toft runtimes doctor NAME` and `toft runtimes test NAME PLUGIN` hold a use lock, so no
  change runs meanwhile; one that does not pass is PARTIAL with storage's warnings.
- [ ] `toft runtimes download [FEATURES...] [--kit ...] [--package ...]` makes the store if it
  is missing, refuses an unknown feature before fetching (`FEATURE_UNKNOWN`), and records no
  runtime as a user; its report says `gc` deletes those wheels once `keep_unused_days` old.
- [ ] `toft runtimes remove NAME [--dry-run]` refuses `default` (`DEFAULT_RESET_ONLY`) and an
  unknown name (`RUNTIME_NOT_FOUND`, no lock folder left). It waits for users, marks the row
  `REMOVING`, trashes the scope (store users and test logs go with it), removes the active
  artifact, then the row. A remove stopped part-way leaves `REMOVING`, which calls, changes and
  `create` refuse with `RUNTIME_BEING_REMOVED` until a remove or `gc` finishes it. Its `note`
  says `toft storage gc` frees the disk and how to make the runtime again.
- [ ] `toft runtimes gc [--dry-run]` removes expired runtimes (not `default` or pipeline ones),
  `auto-*` runtimes unused for `keep_unused_days`, runtimes of pipelines whose artifact is gone,
  half-removed runtimes, and store wheels no runtime uses once `keep_unused_days` old
  (`storage.env_gc_store`; younger ones under `kept`). A busy runtime is a warning and the result
  PARTIAL; the dry run takes no lock and lists runtimes and wheels in one table with reasons and
  bytes.
- [ ] `toft runtimes list` shows each runtime's size from `storage.show --size` (readable, and
  bytes in `--json`; `SIZE_UNKNOWN` when storage can't measure it), and
  `toft runtimes show NAME` its last 10 runs, from `runs.list --where runtime=NAME`.
- [ ] `toft runtimes explain echo.register --name x` (or `--params JSON`) takes the operation's
  own flags, asks for a missing required one in a terminal, and shows the features, the runtime
  it would use (`would`: create, install, sync or use it, or `stop: CODE: message`) and the
  profile, scope and operation names it would be allowed. It fetches no secret, grants no write,
  never shows a value and keeps `params` redacted in run history; a main-side operation is said
  to run in main.
- [ ] `toft runtimes doctor` lists each runtime's first problem (half-removed, expired, unused,
  broken, stale, unpinned packages) and the store's size (`STORE_LARGE` past 2 GiB), each with a
  fix line quoted to paste into bash, cmd.exe and PowerShell. `toft doctor` runs it and exits 5
  when it finds anything.
- [ ] Runtime names complete in the shell from the `runtime` artifacts (a Tab press never walks
  the runtimes' folders), operation names complete after `explain`, and `@last` finds the last
  runtime.
- [ ] The end-to-end test (marker `e2e`) runs `toft runtimes download echo` as its only network
  step, then, with every proxy pointing at a closed port, runs `echo.register`, `echo.env` and
  `echo.token` through a real runtime, uv and worker: the result, the run history and the
  applied effect are right, `echo.env` sees no `TOFT_*`, and no file under `TOFT_HOME` holds the
  secret marker. CI runs it.
- [ ] The runtimes README and help text describe maintenance, explain and the doctor (sizes may
  overstate what `toft storage gc` frees), and the plan's ticket status is updated.

## Comments

- 2026-12-18, from ticket 25: storage's environment operations do not include
  `storage.env_gc_store`, nor what `storage.trash` of a runtime scope does to the store: drop
  the runtime from `store.toml`'s users (under the store's lock) and delete its
  `temp/envs/test-<runtime>-*.log`. Both are this ticket's. Update `store.toml` through
  `toft.storage.wheels.record_users`, the one place that changes its users, and keep
  `index.html` in step with what it records (`wheels.write_index`): an install reads only the
  wheels that page lists.
- 2026-12-18, from ticket 26's review: `runtimes reset NAME [--dry-run]` and
  `runtimes download [FEATURES...] [--kit ...] [--package ...]` were built in ticket 26, as
  thin calls to `storage.env_reset` and `storage.env_download` (reset restarts the expiry;
  download makes the store if missing, refuses an unknown feature before fetching and records
  no runtime as a user). They are out of this ticket's scope but for what needs this
  ticket's parts: download's report saying `gc` deletes those wheels once `keep_unused_days`
  old, and the use lock of `doctor` and `test`. When `runtimes test` lands, take it out of
  `NOT_YET` in `tests/unit/runtimes/test_hints.py`; that test fails until you do.
- 2026-12-21, from ticket 27's review: until `runtimes doctor` exists, the shared hint builder
  `toft.dispatch.channel.doctor_hint` names only `toft runtimes reset NAME` (RUNTIME_CRASHED,
  WORKER_NOT_EXITED, CURSOR_NOT_CLOSED, TICKET_MISMATCH, CHANNEL_CORRUPT, VALUE_UNREADABLE,
  RUN_RECORD_INVALID). When `toft runtimes doctor NAME` lands, these hints name it first:
  `toft runtimes doctor NAME, then toft runtimes reset NAME`, and the design's
  "Settled when it was built (Task 15b)" hint text goes back to that.
  `tests/unit/runtimes/test_hints.py` evaluates `doctor_hint`, so it checks the new command parses.
