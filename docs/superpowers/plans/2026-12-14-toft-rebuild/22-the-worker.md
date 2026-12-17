# 22: The worker

**What to build:** `python -m toft.worker` runs one job: it reads one ticket from its stdin,
builds a Dispatcher with the ticket's modules and stand-ins, runs the call, writes any output
value as an Arrow file in the job's temp scope, and sends one result back on its stdout. Plugin
code that prints or reads stdin can never touch the protocol, and a refused ticket still gets a
result that says why. The worker's `--doctor` flag reports what imports in a runtime, for
Doctor.

**Blocked by:** 18 Grants, stand-ins, effects and the inline executor

**Status:** ready-for-agent

**Design:** "The worker: running one ticket", "Results, effects and run history", "Single use,
spelled out"

**Port from:** debox plan Task 8; debox `src/debox/dispatch/{channel,values}.py`,
`src/debox/worker/` and the echo plugin's `say`, `env` and `stdin` operations, with
`tests/unit/worker/test_worker.py`, at 1291f13.

## Acceptance criteria

- [ ] Spawning `python -m toft.worker` and sending an `echo.say` ticket through `WorkerChannel`
  (`send_ticket`, `receive`) gives one `RuntimeResult` with the echo's report, and the worker
  exits 0.
- [ ] Frames are length-prefixed with a kind (ticket, request, batch, result) and at most
  64 MiB. A larger payload is `FRAME_TOO_LARGE` when written and when read, and bytes that are
  not a frame are `CHANNEL_CORRUPT`. A result over the limit goes back failed with
  `FRAME_TOO_LARGE`, keeping its effects unless even they don't fit (the error then says they
  were dropped).
- [ ] A plugin that prints (`echo.say(shout=True)`) never corrupts the channel, and what it
  prints reaches main's stderr; a plugin that reads stdin (`echo.stdin`) gets end of file.
- [ ] Another schema version is `TICKET_VERSION`, another toft or plugin version
  `RUNTIME_STALE`; a plugin the ticket names that is not installed is `PLUGIN_NOT_INSTALLED`
  (hint `toft runtimes install`), and one that fails to import is `PLUGIN_BROKEN`. Each comes
  back as a failed result for that ticket.
- [ ] An output value is an Arrow IPC file in the ticket's temp scope: anything else is
  `VALUE_NOT_ARROW`, a folder that is gone or full `VALUE_NOT_WRITTEN`, and the effects still
  come back. A `value_in` outside the temp scope is `VALUE_NOT_IN_TEMP`.
- [ ] A worker that exits without a result is `RUNTIME_CRASHED` in main, with the exit code and
  the hint `toft runtimes doctor NAME, then toft runtimes reset NAME`; a stream that never
  carries a whole ticket exits 2 with the reason on stderr; anything sent after the result is
  `TICKET_MISMATCH`.
- [ ] Every request inside the worker carries the plan's run id and time (`request.planned`),
  and the top call's `request.caller` is the ticket's `caller`.
- [ ] `--doctor` prints one JSON object (`toft`, `python`, `packages`, `failed`) on the
  protocol's stdout even when an import prints, and exits 1 when anything fails to import.
- [ ] With `TOFT_DEBUG` set in main the worker gets `--debug`, and names where a bug happened by
  file and line only, never its message.
- [ ] Started with a clean set of variables, `echo.env` reports no `TOFT_*` name; after a run, no
  file under `TOFT_HOME` or the test's temp folder holds the ticket's secret marker.
- [ ] The README describes the worker and its channel, and the plan's ticket status is updated
  (there is no new help text).
