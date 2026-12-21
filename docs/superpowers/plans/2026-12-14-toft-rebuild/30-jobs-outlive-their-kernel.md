# 30: Jobs outlive their kernel

**What to build:** A job started from a notebook keeps running when the notebook's kernel
restarts, or when main dies. Its worker runs apart from the kernel's process group, writes its
output to the job's run log, and puts its result in the job's temp scope as well as on its
channel. The session that finishes the old one reads that result once, holds it against the
job's stored grant record, and applies its effects through the normal gates.
`toft runs cancel RUN_ID` stops a running job from any session.

**Blocked by:** 27 Selection, auto install, expiry, locks and the runtime executor, 29 Session
resume and expiry

**Status:** claimed

**Design:** "Sessions" (Jobs outlive the kernel that started them), "Runs (module `runs`)",
"Temp scopes", "Single use, spelled out", "Settled when it was built (Task 15b)"

**Port from:** Nothing: new in toft. It changes what ticket 27 ports from debox
`src/debox/storage/procs.py` and `src/debox/runtimes/executor.py` at 1291f13: the job object no
longer ends the job when main goes, and the worker's stderr goes to the run log instead of a
pipe.

## Acceptance criteria

- [x] When a job starts, main writes its grant record to the `sessions` catalog: the ticket id,
  the effects it may have, its deferred writes and allocated ids, and the worker's identity (pid
  and start time, and on Windows its job object's name). The record holds no secret, and no file
  ever holds the ticket.
- [x] Restarting the kernel, or killing main mid-job, leaves the job running to its end; a test
  kills main mid-job on Linux and on Windows.
- [x] A job's stdout and stderr go to its run log (`toft runs log RUN_ID`), redacted and capped
  like any run log, and a live call shows them by following the log.
- [x] The worker writes its result into the job's temp scope as well as to its channel. The
  session that finishes the old one reads it once by ticket id and holds it against the grant
  record (`TICKET_MISMATCH` for another ticket; an effect without a free grant is never
  applied), then applies its effects through the normal gates. Two sessions finishing the same
  one apply the effects once.
- [x] A finishing session hands its running jobs to the session that resumes it, and its temp
  scopes stay until those jobs end; every sweep skips the temp scope of a job the `sessions`
  catalog lists as running.
- [x] A running job keeps its session from expiring, and `toft sessions list` shows each
  session's running jobs.
- [x] `toft runs cancel RUN_ID`, from any session or the CLI, tells the job's worker to stop,
  then ends it and what it started, and records the run `cancelled`; a run that is not a running
  job is refused with a hint.
- [x] A cursor is not a job: it closes with its kernel, and its worker exits when its stdin
  ends.
- [x] A job a deferred write of which holds a secret closes with its kernel, as a cursor does
  (the owner's call, 2026-12-21): its grant record keeps no deferred write, its worker keeps no
  result file, and once main is gone its run is recorded `JOB_ENDED_WITH_MAIN`, with a hint to
  run it again. A test kills main mid-job; another shows a job without one still outlives
  main.
- [x] No secret appears in the grant record, the run log, the result file or run history.
- [x] The README and help text describe jobs that outlive their kernel, cancelling them, and
  the trade-off (a crash of main no longer stops its jobs), and the plan's ticket status is
  updated.

## Comments
- 2026-12-21, from ticket 27's review: ticket 27 kept the worker's job object with
  KILL_ON_JOB_CLOSE (`src/toft/storage/procs.py`) and the POSIX parent watch
  (`python -m toft.worker --parent-pid`), so today a worker never outlives main. When this
  ticket removes kill-on-close and lets jobs outlive their kernel, also rewrite every "a worker
  never outlives main" it leaves behind: the docstrings of `storage/procs.py`,
  `runtimes/executor.py` and `worker/__main__.py`, and the runtimes, storage and worker
  READMEs ("How a call runs", `env_spawn`, "Its life is main's: `--parent-pid`").
