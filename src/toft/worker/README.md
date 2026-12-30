# worker: one ticket in a runtime

For whoever builds toft or a plugin of it; to use toft you need none of this.

`python -m toft.worker` runs one job inside a runtime. Main starts it with the runtime's own
Python, sends it one ticket on its stdin, and reads one result back on its stdout. Then the
worker exits. A `fetch_many` ticket keeps it open as a cursor until main is done with it (see
[Cursors](#cursors)). You never run it by hand, except to doctor a runtime with `--doctor`.

## What it does

1. **It keeps the channel to itself.** It takes its own copies of stdin and stdout, then
   points file descriptor 0 at the null device and file descriptor 1 (and `sys.stdout`) at
   stderr. A plugin, a driver or a process it starts can print, write to descriptor 1 or 2,
   or read stdin: what it prints goes to stderr, which main copies to its own, and what it
   reads is the end of the file at once. Nothing it does can corrupt the channel. stderr is
   UTF-8.
2. **It reads exactly one ticket**, then closes stdin. A ticket whose call opens a cursor
   (`fetch_many`) keeps stdin open: the cursor's requests come there.
3. **It checks the ticket.** A ticket of another schema version is `TICKET_VERSION`. A
   runtime whose toft, or one of whose plugins, is not the version main runs is
   `RUNTIME_STALE`: rebuild it with `toft runtimes reset NAME`.
4. **It loads the modules the ticket names**: its operation, its children, its answers and
   its deferred writes. A managing module comes from `toft.modules.managing`; a plugin is
   imported as `toft_<name>` and gives its `MODULE`. A module that is neither is
   `PLUGIN_NOT_INSTALLED`, whose hint is `toft runtimes install NAME <plugin>`. One that does
   not import, or a plugin whose `MODULE` is not its spec, is `PLUGIN_BROKEN`. No other module
   is imported, and a call into one that the ticket does not name is `NOT_GRANTED`, which
   names the call.
5. **It runs the ticket** with `TicketRun` (`toft.dispatch._ticketrun`), the same code the
   inline executor runs in tests: the call's main-side operations are stand-ins, its secrets
   are scrubbed, and its writes come back as effects.
6. **It writes the output value**, if the call has one, as an Arrow IPC file in the call's
   temp scope (`toft.dispatch.values`, through `ScopedPath`); the result names the file. A
   value that is not Arrow is `VALUE_NOT_ARROW`; a temp scope that is gone, or whose
   drive is full, is `VALUE_NOT_WRITTEN`. Either way the call fails, and its effects still come back, so main
   applies what the call asked for. An input value (`value_in`) is read from the same scope;
   a name that is not a plain file in it is `VALUE_NOT_IN_TEMP`.
7. **It sends one result** and exits 0. A cursor sends its batches first.

A ticket the worker refuses, or one it cannot read, still gets a failed result that says why.
Only a stream that never carries a whole ticket (or a ticket id) gets none: the worker exits 2
and prints the reason on stderr. If it cannot send its result because main is gone, it exits 1,
or 120 when stderr has text it cannot write either (see "Main is gone" under Cursors). The
ticket itself is never written anywhere: it lives in the worker's memory only.

A plugin that calls `sys.exit` or `os._exit` ends the worker without a result. Main then
reports `RUNTIME_CRASHED` with the exit code, and the hint `toft runtimes doctor NAME, then toft runtimes reset NAME`. A `sys.exit` with a message exits 1, and stderr shows its type and
where it happened, never the message. While a plugin is imported, a `sys.exit` or a
`KeyboardInterrupt` is `PLUGIN_BROKEN`.

A `KeyboardInterrupt`, or a plugin's own `BaseException`, raised in the call fails it with
`UNEXPECTED_ERROR`, naming its type only: the effects the call already asked for and its child
runs still go back. Anything else that escapes the worker prints its type and where it
happened, never its message, and exits 1.

## The channel

Main and the worker talk in frames (`toft.dispatch.channel`). Each frame is the magic `TFT`,
one byte for its kind, a 4-byte big-endian length and a contract's JSON:

| Kind | Byte | Who sends it | What it holds |
|---|---|---|---|
| ticket | `T` | main | The `Ticket`: the one job. |
| result | `R` | the worker | The `RuntimeResult`: the call's outcome, the value file, the child runs and the effects. |
| request | `Q` | main | A `BatchRequest`: the next batch's size, or `close`. |
| batch | `B` | the worker | A `BatchMessage`: how many `rows`, the Arrow file that holds them (`value_file`), and whether the source ran out with it (`done`). The first one also has what the call can report by then (`report`). |

A frame holds at most 64 MiB (`MAX_FRAME`). A bigger one is refused when it is written and
when it is read (`FRAME_TOO_LARGE`). A result over the limit goes back failed with
`FRAME_TOO_LARGE` instead, without its report, value and child runs; its effects stay, unless
even they are over the limit, which the error then says. Bytes that are not a frame are
`CHANNEL_CORRUPT`. Main's end is `WorkerChannel`: `send_ticket(ticket)`, then `receive()`,
and for a cursor `request(BatchRequest(...))` before each next `receive()`. Anything the
worker sends after its result is `TICKET_MISMATCH`, and a worker that exits without one is
`RUNTIME_CRASHED`.

## Cursors

A `fetch_many` call keeps its worker open: the worker holds the source, and its place in it,
between batches. The conversation on the channel:

```text
main                              worker
ticket (fetch_many, size 2)  -->
                             <--  batch (rows 2, value-....arrow, done false)
request (size 5)             -->
                             <--  batch (rows 5, value-....arrow, done false)
request (close)              -->
                             <--  result (status, report, metrics rows and batches, effects)
```

- **Batches.** The worker runs the call up to its first batch and sends it. Each batch's rows
  are an Arrow IPC file in the call's temp scope, named in the batch frame, written as an
  output value is. Then it waits for main's next request on the same buffered stream that
  read the ticket, so bytes main sent early are never lost.
- **A request is a size, nothing more.** The worker reads `size` (or `close`) and drops
  anything else a request says. A request cannot name another source, change the call's
  params or widen the ticket: what the source may call (children, answers, deferred writes)
  is still only what the ticket granted. A source that asks, in a later batch, for a call the
  ticket did not grant fails the cursor with `NOT_GRANTED`.
- **The end.** The cursor closes when the source runs out (the batch that says `done`; the
  result follows it unasked), when a `close` request arrives (the result answers it), or when
  stdin ends because main went away. Each time the worker closes the source and sends one
  final result: the call's report, `rows` and `batches` in its metrics, its child runs and
  the effects the source deferred, for main to apply. Then it exits 0.
- **Main is gone.** If main was killed, or closed its ends, nobody reads the result or the
  worker's stderr. The worker still closes the source and shuts the call's handlers down,
  then exits. Main reads the worker's stderr through a pipe, so by then that pipe is broken
  too: whatever the worker or a plugin prints fails with `BrokenPipeError` (a source that
  prints in its cleanup gets a `SOURCE_NOT_CLOSED` warning nobody reads). The exit code is 1
  (the result was not sent), or 120 when text for stderr is still waiting at exit (Python's
  code for output it could not flush). Nobody reads it either.
- **Ctrl+C.** A Ctrl+C in main's terminal reaches main only: `storage.env_spawn` starts the
  worker outside main's console group (a process group of its own on Windows, a session of
  its own elsewhere), so the cursor closes when main sends `close` or closes its ends, never
  half-way through a batch because the terminal's signal reached the worker too.
- **Failures keep the effects.** A source that fails in a batch sends an empty batch that
  says `done` (it still has the columns), then a failed result with the effects deferred
  until then. A `KeyboardInterrupt` or a plugin's own `BaseException` in a batch, in the
  source's cleanup or in a handler's shutdown fails the call with `UNEXPECTED_ERROR`, naming
  its type only, and keeps the effects, `rows` and `batches` too: the cursor closes once
  either way. A `sys.exit` in a batch ends the worker as it does any call
  (`RUNTIME_CRASHED`), after the cursor is closed and its handlers shut down. A batch that
  can't be sent (over the frame limit, or its file not written: `VALUE_NOT_WRITTEN`) and
  bytes that are not a request (`CHANNEL_CORRUPT`, `INVALID_CONTRACT`) close the cursor and
  fail the call, keeping its effects.
- **A cursor that never opened** sends no batch: when the ticket is refused, or the call
  fails before its source opens, the first message is the failed result.
- **A source whose own cleanup fails** adds a `SOURCE_NOT_CLOSED` warning naming the error's
  type only; the rows already sent stand.
- **Secrets.** What the source marks secret, even in its last batch, is scrubbed from the
  whole final result when the cursor closes, child runs recorded before the mark included.
  Batch frames carry no text: only a row count, a file name and `done`.
- `fetch_one` and `fetch_all` open no cursor: the worker closes stdin after the ticket, sends
  the result, and exits.

Main's side (`Dispatcher.next_batch`, `close_cursor`, the idle watch) is the runtime
executor's; see `src/toft/dispatch/README.md`, "Cursors".

## Its variables

A runtime starts the worker with a clean set of variables: no `TOFT_*` one, and its temp
variables (`TEMP`, `TMP`, `TMPDIR`) pointing at the call's temp scope. Inside, every request
carries the run id and the time main planned the call with (`request.planned`), and the top
call's `request.caller` is the ticket's caller.

`TOFT_DEBUG` is not passed on. Main starts the worker with `--debug` when it runs with
`TOFT_DEBUG=1` (`worker_argv`), and the worker then prints where a bug happened on stderr,
its type, file and line, never its message:

```text
toft: RuntimeError in probe.leak_bug (run 01MA3R0WHG1VWY7XZ32RS6RDF0)
  D:\...\src\toft\dispatch\dispatcher.py:639 in _outcome
  D:\...\src\toft\dispatch\dispatcher.py:655 in _run
  D:\...\src\toft\dispatch\handler.py:230 in handle
  D:\...\fixtures\plugins\toft_probe\__init__.py:146 in on_handle
```

## Its life: a job outlives main, a cursor does not

A one-shot call is a job, and its worker outlives main: a kernel restarted, or main killed
mid-call, leaves it running to its end. Main starts it through `storage.procs`:

- Windows: the worker is created in a job object of its own, named `toft-job-<id>`. The
  worker's own process holds a handle to it, so it doesn't end when main does, and any process
  can end the job by its name (`toft runs cancel`) while the worker lives. What the worker
  leaves running ends with it, with or without main: a program that a handler of yours opens
  (an editor, `os.startfile`) closes as the call ends.
- POSIX: the worker leads a session of its own; ending its process group ends what it
  started.

Main killed before the worker has its whole ticket ends the worker too: Windows ends it with
main, or it reads the end of its stdin and exits (`NO_TICKET`, code 2) as soon as its Python
runs. A main that is only slow keeps the pipe open, and the worker waits.

The job's worker reads its ticket, closes its stdin and works in its temp scope. First it
deletes the file `unsent` there, which main made with the job's grant record: while that file
is there, nothing of the job ran, so the session that finds the job ends its run
`interrupted`, not `JOB_LOST` (a file it can't delete is `JOB_NOT_BEGUN`, and the call is not
run). What it
prints, on stderr and stdout, goes to `worker.log` there, scrubbed of the secrets the call
met at the descriptors, across writes, before it reaches the disk: what a driver's C code or
a child process writes there too. It sends its result on its channel and keeps the very same
bytes in `result.json` first, so a session finishes the job if main is gone (one it can't
keep is said, `RESULT_NOT_KEPT`, with the command that shows the run). It watches the scope's `stop` file: once `toft runs cancel` writes it,
the call is interrupted, as Ctrl-C would, and the result still goes back: `JOB_STOPPED`, or the
call's own when it had done its work by then.

A job a deferred write of which holds a secret closes with its kernel, as a cursor does
(`--ends-with-main`, the owner's call): toft keeps no secret for a later session, so it keeps
no `result.json` either, and on POSIX it watches its stdin as a cursor's worker does.

A cursor is not a job: its worker closes with its kernel. On Windows main alone holds its job
object, so main's end ends it and whatever it started. On POSIX a thread watches
its stdin while a cursor is open: once main's end of the pipe closes (main died), the worker
gives the cursor `5` seconds and then ends itself with its process group. One started by
hand, in its starter's group, ends only itself.

## Doctoring a runtime: `--doctor`

`--doctor` imports toft, every installed plugin and the packages they need, and prints their
versions as one JSON object on stdout, even when an import prints, calls `sys.exit` or raises
`KeyboardInterrupt`. It exits 1 when anything fails to import, and `failed` maps each name to
the error's type, never its message: `ImportError`; `ModuleNotFoundError: duckdb`, naming the
module to install; `NO_MODULE_SPEC` for a plugin whose `MODULE` is not a `ModuleSpec`. An
import that calls `os._exit` ends the process before the report is written, so whoever reads
the doctor (`storage.env_doctor`) treats anything but one JSON object as a failed doctor.

```sh
uv run python -m toft.worker --doctor
```

```text
{
  "failed": {},
  "packages": {
    "pyarrow": "26.0.1",
    "toft": "0.1.0",
    "toft-echo": "0.1.0",
    "tzdata": "2026.6"
  },
  "python": "3.12.15",
  "toft": "0.1.0"
}
```

## Tests

```sh
uv run pytest tests/unit/worker tests/unit/dispatch/test_channel.py tests/unit/dispatch/test_values.py
```

The tests start real worker processes, as a runtime does, with test plugins on their
`PYTHONPATH` (`tests/unit/worker/fixtures`): one that gives values, reads a secret, prints
everywhere, exits or serves a cursor (`probe.fetch_many`, over its `Drip` source), one that
fails to import and one whose `MODULE` is wrong. The cursor's tests
(`tests/unit/worker/test_worker_cursor.py`) end a cursor every way it can end, killing main
or the worker included.
