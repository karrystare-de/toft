# contracts: the shapes toft writes down and reads back

For whoever builds toft or a plugin of it; to use toft you need none of this.

`toft.contracts` is one of the three core packages (with `toft.core` and `toft.dispatch`):
the only toft code a module or plugin may import. It holds the versioned shapes toft writes down
and reads back: the result each call returns, kept in run history and read by the CLI and the
console, and the runtime contracts, the messages main and a runtime exchange for one job.

| File | What it gives |
|---|---|
| `result.py` | `ExecutionResult`, `Status` and `RESULT_SCHEMA_VERSION`. |
| `issue.py` | `Issue`: one warning or error in a result. |
| `ticket.py` | `Ticket` and `TICKET_SCHEMA_VERSION`, with the calls in it: `Call`, `Answer` (and the `AnsweredPath` it may carry) and `DeferredGrant`. |
| `envelope.py` | `RuntimeResult` and `RUNTIME_RESULT_SCHEMA_VERSION`, with the `Effect`s in it. |
| `cursor.py` | A cursor's messages: `BatchRequest` and `BatchMessage`. |
| `schema.py` | How every contract is read and kept: `field_of`, `enum_of`, `located_items`, `refuse_other_version`, `invalid_contract`, `not_json`, `frozen` and `never_stored`. |
| `_wire.py` | `WireContract`, the base of every runtime contract, and how one turns into bytes and back (private). Exported here, with `not_json(where, found)`: the one `NOT_JSON` refusal, `refuse_not_json(value, where)`; `json_value(value)`, every mapping a dict and every tuple a list; and `canonical(value)`, its JSON with sorted keys and no spaces, the same text for the same data (a pipeline document's sha256 is of it). |

`ErrorCategory` (from `toft.core.errors`) is exported here too, so a reader of results needs
only `toft.contracts`.

## Results

Every call returns an `ExecutionResult`:

| Field | What it holds |
|---|---|
| `schema_version` | The result's schema version, `1`. |
| `run_id` | The run's id, a 26-character ULID. |
| `operation` | `<module>.<operation>`, such as `storage.write_files`. |
| `status` | `Status.SUCCESS`, `PARTIAL` or `FAILED` (`"success"`, `"partial"`, `"failed"`). |
| `report` | What the call did, as JSON values. Read-only. |
| `warnings`, `errors` | `Issue`s: `code`, `message`, `hint` and `category`. One about a text that the call was given (its SQL) also has `at`: the `line`, the `column` and the `length` of the words that it is about, in letters. A line and a column count from 1. One about a param of the call may have its name as `param`. |
| `metrics` | Numbers about the run, such as `{"rows": 3}`. Read-only. |
| `classification` | How sensitive the data the call gave is, or None when it gave none. |
| `artifacts` | The ids of the artifacts the call touched. |

```python
from toft.contracts import ErrorCategory, ExecutionResult, Issue, Status
from toft.core.errors import HandlerError

result = ExecutionResult(
    run_id="01JFZ8Q4V6W7X8Y9Z0ABCDEFGH",
    operation="echo.say",
    status=Status.PARTIAL,
    report={"said": "hello"},
    warnings=(Issue("SLOW", "it took 3 s"),),
    metrics={"seconds": 3.0},
)
data = result.to_dict()
print(data["schema_version"], data["status"])  # 1 partial
print(ExecutionResult.from_dict(data) == result)  # True

error = HandlerError(ErrorCategory.NOT_FOUND, "NOT_FOUND", "no such note", hint="Run: notes list")
print(Issue.from_error(error).to_dict())
```

```text
1 partial
True
{'code': 'NOT_FOUND', 'message': 'no such note', 'hint': 'Run: notes list', 'category': 'NOT_FOUND'}
```

`to_dict()` gives plain JSON values; `from_dict(data)` reads them back. A result never changes
after it is made: its `report` and `metrics` are read-only copies.

A result also has, in the process only:

- `value`: the data a call gave back, such as an Arrow table. It is never written down,
  compared or shown, so `to_dict()` leaves it out and `from_dict` gives None.
- `ok`: whether the call did not fail (a `PARTIAL` result is ok).

`ExecutionResult.failed(run_id, operation, issue)` builds a result failed with that one issue
and nothing else: a call refused before it ran, or a runtime's result that can't be sent.
- `raise_for_error()`: the result itself, or, when it failed, its first error raised as a
  `HandlerError` with the error's category, code, message, hint and place. A failed result with no
  error raises `FAILED_WITHOUT_ERROR`, the error `failed_without_error(operation, run_id)`
  in `toft.contracts.result` builds; the Dispatcher gives such a result the same error.

```python
failed = ExecutionResult(
    run_id="01JFZ8Q4V6W7X8Y9Z0ABCDEFGH",
    operation="notes.show",
    status=Status.FAILED,
    errors=(Issue.from_error(error),),
)
print(result.ok, failed.ok)  # True False
try:
    failed.raise_for_error()
except HandlerError as e:
    print(e)  # NOT_FOUND: no such note
```

## Versioning

A reader ignores a field it does not know, so a result written by a newer toft that only
added fields still reads. It refuses any other schema version with
`UNSUPPORTED_SCHEMA_VERSION`, whose hint names the version this toft reads:

```python
print(ExecutionResult.from_dict({**data, "added_later": "ignored"}) == result)  # True

try:
    ExecutionResult.from_dict({**data, "schema_version": 2})
except HandlerError as e:
    print(e.code)  # UNSUPPORTED_SCHEMA_VERSION
    print(e.hint)
```

```text
True
UNSUPPORTED_SCHEMA_VERSION
This toft reads result schema version 1. A newer toft wrote this result: upgrade toft to read it.
```

A result from an older schema version gets "An older toft wrote this result: read it with
that toft." instead.

- **Adding** a field with a default keeps the schema version: older readers ignore it, and
  newer readers give the default to documents without it.
- **Removing** a field, or changing its type or what it means, needs a new schema version:
  bump the contract's constant (`RESULT_SCHEMA_VERSION`).
- A result that is not what it says (a missing field, a wrong type) is `INVALID_CONTRACT`.
  The message names the field and where it is, such as ``result.warnings[0]: missing
  `message` ``, never the value read: a result can hold anything, a secret too. The hint
  says to run the call again, or to restore the level from a backup.
- A status or category this toft does not know is `INVALID_CONTRACT` too, with the hint to
  upgrade toft: a newer toft may know more values.
- A new contract reads its fields with the helpers in `schema.py` (`field_of` takes a type or
  an annotation such as `dict[str, int | float]`; `enum_of` reads a `StrEnum`;
  `located_items` gives a list's items with where each is; `refuse_other_version` checks the
  schema version, and a runtime contract passes its own `code`), so every contract follows
  one rule.

## Runtime contracts

Main runs a runtime operation in a runtime, one job at a time. It hands the job a `Ticket`
and gets one `RuntimeResult` back. Each runtime contract turns into bytes (`to_bytes()`,
compact JSON in ASCII) and back (`from_bytes()`), so main and a runtime can send it over a pipe,
and a test can check it with no process.

```python
from datetime import datetime

from toft.contracts import (
    Answer,
    BatchRequest,
    Call,
    DeferredGrant,
    Effect,
    ExecutionResult,
    RuntimeResult,
    Status,
    Ticket,
)
from toft.core.errors import HandlerError

ticket = Ticket(
    ticket_id="01JFZ8Q4V6W7X8Y9Z0TICKET00",
    toft_version="0.1.0",
    plugin_versions={"toft-db": "0.1.0"},
    tenant="acme",
    environment="prod",
    runtime="default",
    run_id="01JFZ8Q4V6W7X8Y9Z0ABCDEFGH",
    operation="db.fetch_all",
    params={"profile": "warehouse", "sql": "select 1"},
    features=("db[oracle]",),
    answers=(Answer(Call("db", "vault.secret", {"name": "warehouse"}), {"password": "<pw>"}),),
    deferred=(DeferredGrant(Call("db", "storage.write_file", {}), path_under="files/out"),),
    temp="tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000",
    planned_at=datetime.now().astimezone(),
)
print(ticket)
print(Ticket.from_bytes(ticket.to_bytes()) == ticket)

result = RuntimeResult(
    ticket_id=ticket.ticket_id,
    outcome=ExecutionResult(
        run_id=ticket.run_id, operation=ticket.operation, status=Status.SUCCESS
    ),
    value_file="tenants/acme/temp/01JFZ8Q4V6W7X8Y9Z0TEMP0000/value.arrow",
    effects=(Effect(Call("db", "storage.write_file", {"to_name": "rows.csv"})),),
)
print(RuntimeResult.from_bytes(result.to_bytes()) == result)
print(BatchRequest.from_bytes(b'{"size": 500, "children": ["anything"]}'))
```

```text
Ticket(ticket_id='01JFZ8Q4V6W7X8Y9Z0TICKET00', operation='db.fetch_all')
True
True
BatchRequest(size=500, close=False)
```

**The ticket** (`Ticket`, schema version 1) holds everything the job needs, given at the
start:

| Field | What it holds |
|---|---|
| `ticket_id` | The ticket's id, a ULID. |
| `toft_version`, `plugin_versions` | The toft version main runs, and each `toft-<name>` plugin the ticket's calls name, with its version. |
| `tenant`, `environment` | The tenant's name and the session's environment (None when it has none). Never a path to the tenant's catalogs. |
| `runtime` | The runtime the job runs in, so the worker's hints can name it. |
| `run_id`, `operation`, `params` | The call: its run, `<module>.<operation>` and its full params. |
| `caller` | The module that called the operation in main, or None for a top-level call. |
| `features` | The features the call needs, such as `db[oracle]`. |
| `configs` | The session's configs of the plugin modules its operations use, by module. |
| `answers` | `Answer`s: what main already got for a read while planning (a `Call` and its report, secrets included), and whether the report is a secret (`secret`: a profile's, which the runtime redacts from every result it sends back; read as false when missing). `path`: for a read whose value is a `ScopedPath` (`storage.path`), that path as data, an `AnsweredPath` (`scope`, `folder`, `root`: the folder's real path when storage placed it, `relative`, `writable`, `read_only`); the runtime makes the same path from it, never from the report. Read as null when missing. |
| `children` | `Call`s: the runtime operations the job may run inside the runtime. |
| `deferred` | `DeferredGrant`s: the main-side writes the job may ask for, each a `Call`, a `path_under` folder for a `storage.write_file`, the `ids` main allocated for it, and `files`: the paths in the scope of the files under that folder which main named while planning (none when missing). |
| `outside` | `PlannedOutside`s: each outside path main bound and checked for the call and its planned children (`given`, as the call gave it; `folder`, made absolute; `root`, its real path; `device` and `inode`, what it named, null when nothing was there; `home_device`, TOFT_HOME's volume). The runtime binds the path from it, and refuses another file than main checked. Read as none when missing. |
| `refused` | `RefusedCall`s: the `children` whose own plan was refused, for a call that was planned all the same (a pipeline's dry run, which tells of every step), each a `Call` and its `error` (an issue). The job that makes the call is answered with that error. Read as none when missing. |
| `temp` | The path of the job's temp scope. |
| `value_in` | The path of the input value's Arrow file in `temp`, or None. |
| `planned_at` | When main planned the call: a `datetime` with main's own UTC offset, never converted to UTC. |

- A ticket holds secrets, so it never prints them: `repr()` and `str()` show only its
  `ticket_id` and operation, and a `Call`'s, an `Answer`'s or an `Effect`'s repr leaves out
  its params and report.
- `planned_at` keeps main's UTC offset through its bytes, so the runtime fills `{date}` and
  `{time}` with main's local time, even after midnight in UTC. A time without an offset is
  refused: `ValueError` when a ticket is made, `INVALID_CONTRACT` when one is read.
- `Call.key()` is the same text for the same module, operation and params in any order. A
  call holds a mapping, so it is not hashable: look calls up by their key.

**The envelope** (`RuntimeResult`, schema version 1) is the one result the runtime sends
back: the `ticket_id`, the `outcome` (an `ExecutionResult` for the ticket's run), the
`value_file` that holds the output value (an Arrow file in the temp scope, or None), the
`child_runs` it ran (records the runtime already sanitized), and its `effects`, in order.
An `Effect` is a main-side write the job asks main to apply: its `call` (`module`,
`operation`, `params`), the `value_file` that holds the write's value, if any, and `grant`, the
place of the ticket's `deferred` grant it is under; its bytes hold the five side by side. What
stands in its params is scrubbed, their names are not: main takes one it planned from that grant,
and applies only the effects the ticket granted. Of a file's `path` and `staged` the words main
wrote itself stay: the whole path of a file in the grant's `files`, else its folder; and the
call's temp folder.

**A cursor's messages** carry no schema version: they pass only between main and the worker
that already read the ticket, so both run the same toft. `BatchRequest` asks for the next
batch (`size`, None for the cursor's own) or to `close`, never both, and nothing else. A request read
from bytes drops any other field, so it can never grant anything: children, answers and
deferred writes are only ever the ticket's. `BatchMessage` answers each request with the
batch's `rows`, the Arrow `value_file` that holds them, and `done` when the source ran out. The first
one has the `report` too, as far as the call can give it by then.

Every runtime contract is frozen all the way down: what it is given is copied when it is
made, every mapping read-only and every list a tuple. So nothing the caller still holds can
change it, and one made with tuples equals the one read back from its bytes.

### Their bytes

The bytes are ASCII JSON, so any text crosses, a lone surrogate too (a Linux file name whose
bytes are not UTF-8). Writing anything JSON cannot carry is `NOT_JSON`, naming its type and
never its value: a NaN or infinity, a type such as a datetime, a key that is not text, or
nesting too deep. Reading `NaN` or `Infinity`, bytes that are not UTF-8 JSON or not a JSON
object, or nesting too deep, is `INVALID_CONTRACT`. No refusal quotes the bytes.

A contract made with a value nested too deeply to keep is refused the same way when it is
made (`call: nested too deeply`); reading such bytes is still `INVALID_CONTRACT`.

`refuse_not_json(value, where)` is that writing refusal on its own, for what will cross
later: the planner refuses an answer with it (`the report of storage.raw: holds a bytes,
which JSON cannot carry`), so a plan and the ticket it builds refuse alike.

```python
try:
    Call("db", "db.fetch_all", {"since": datetime.now()}).to_bytes()
except HandlerError as e:
    print(e.code, e.message)
```

```text
NOT_JSON call: holds a datetime, which JSON cannot carry
```

### Their versions

A runtime contract is read like a result: unknown fields are ignored, and a malformed one is
`INVALID_CONTRACT`, naming where (``ticket.answers[0].call: missing `params` ``) and never a
value. Another schema version is refused through the same rule, `refuse_other_version`, with
the contract's own code: `TICKET_VERSION` for a ticket, `RESULT_VERSION` for an envelope or
its outcome. Main and the runtime must run the same toft, so the hint says how to make them:

```python
try:
    Ticket.from_bytes(ticket.to_bytes().replace(b'"schema_version":1', b'"schema_version":2'))
except HandlerError as e:
    print(e.code)  # TICKET_VERSION
    print(e.hint)
```

```text
TICKET_VERSION
This toft reads ticket schema version 1. Main and the runtime run different tofts: rebuild the runtime with `toft runtimes reset`, naming the runtime the call ran in (toft runtimes list), then run the call again.
```

A malformed runtime contract gets the same advice, since none is ever stored: no backup holds
a good copy. Every runtime contract subclasses `WireContract`, which marks its name never
stored (`never_stored`) when the class is defined, so a new one gets this advice too. The
advice follows the outermost contract: an `ExecutionResult` inside an envelope gets it, one
in run history does not.

## Tests

```sh
uv run pytest tests/unit/contracts
```

A change here is a core change, so it runs every unit test and every plugin's tests (see
`AGENTS.md`, "Tests").
