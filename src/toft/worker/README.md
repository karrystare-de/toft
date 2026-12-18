# worker: one ticket in a runtime

`python -m toft.worker` runs one job inside a runtime. Main starts it with the runtime's own
Python, sends it one ticket on its stdin, and reads one result back on its stdout. Then the
worker exits. You never run it by hand, except to doctor a runtime with `--doctor`.

## What it does

1. **It keeps the channel to itself.** It takes its own copies of stdin and stdout, then
   points file descriptor 0 at the null device and file descriptor 1 (and `sys.stdout`) at
   stderr. A plugin, a driver or a process it starts can print, write to descriptor 1 or 2,
   or read stdin: what it prints goes to stderr, which main copies to its own, and what it
   reads is the end of the file at once. Nothing it does can corrupt the channel. stderr is
   UTF-8.
2. **It reads exactly one ticket**, then closes stdin.
3. **It checks the ticket.** A ticket of another schema version is `TICKET_VERSION`. A
   runtime whose toft, or one of whose plugins, is not the version main runs is
   `RUNTIME_STALE`: rebuild it with `toft runtimes reset NAME`.
4. **It loads the modules the ticket names**: its operation, its children, its answers and
   its deferred writes. A managing module comes from `toft.modules.MANAGING`; a plugin is
   imported as `toft_<name>` and gives its `MODULE`. A module that is neither is
   `PLUGIN_NOT_INSTALLED`, whose hint is `toft runtimes install NAME <plugin>`. A plugin that
   does not import, or whose `MODULE` is not its spec, is `PLUGIN_BROKEN`.
5. **It runs the ticket** with `TicketRun` (`toft.dispatch._ticketrun`), the same code the
   inline executor runs in tests: the call's main-side operations are stand-ins, its secrets
   are scrubbed, and its writes come back as effects.
6. **It writes the output value**, if the call has one, as an Arrow IPC file in the call's
   temp scope (`toft.dispatch.values`, through `ScopedPath`); the result names the file. A
   value that is not Arrow is `VALUE_NOT_ARROW`; a temp scope that is gone, or whose
   drive is full, is `VALUE_NOT_WRITTEN`. Either way the call fails, and its effects still come back, so main
   applies what the call asked for. An input value (`value_in`) is read from the same scope;
   a name that is not a plain file in it is `VALUE_NOT_IN_TEMP`.
7. **It sends one result** and exits 0.

A ticket the worker refuses, or one it cannot read, still gets a failed result that says why.
Only a stream that never carries a whole ticket (or a ticket id) gets none: the worker exits 2
and prints the reason on stderr. If it cannot send its result, it exits 1. The ticket itself is
never written anywhere: it lives in the worker's memory only.

A plugin that calls `sys.exit` or `os._exit` ends the worker without a result. Main then
reports `RUNTIME_CRASHED` with the exit code, and the hint `toft runtimes doctor NAME, then
toft runtimes reset NAME`. A `sys.exit` with a message exits 1, and stderr shows its type and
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
| request, batch | `Q`, `B` | | For cursors, which are not built yet. |

A frame holds at most 64 MiB (`MAX_FRAME`). A bigger one is refused when it is written and
when it is read (`FRAME_TOO_LARGE`). A result over the limit goes back failed with
`FRAME_TOO_LARGE` instead, without its report, value and child runs; its effects stay, unless
even they are over the limit, which the error then says. Bytes that are not a frame are
`CHANNEL_CORRUPT`. Main's end is `WorkerChannel`: `send_ticket(ticket)`, then `receive()`.
Anything the worker sends after its result is `TICKET_MISMATCH`, and a worker that exits
without one is `RUNTIME_CRASHED`.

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
everywhere or exits, one that fails to import and one whose `MODULE` is wrong.
