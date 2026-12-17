# contracts: the shapes toft writes down and reads back

`toft.contracts` is one of the three core packages (with `toft.core` and `toft.dispatch`):
the only toft code a module or plugin may import. It holds the versioned shapes that outlive
the call that made them: the result each call returns, kept in run history and read by the
CLI and the console.

| File | What it gives |
|---|---|
| `result.py` | `ExecutionResult`, `Status` and `RESULT_SCHEMA_VERSION`. |
| `issue.py` | `Issue`: one warning or error in a result. |
| `schema.py` | How every contract is read: `field_of`, `enum_of`, `refuse_other_version` and `invalid_contract`. |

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
| `warnings`, `errors` | `Issue`s: `code`, `message`, `hint` and `category`. |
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
- `raise_for_error()`: the result itself, or, when it failed, its first error raised as a
  `HandlerError` with the error's category, code, message and hint. A failed result with no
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
  says to run the call again, or to restore the catalog it came from.
- A status or category this toft does not know is `INVALID_CONTRACT` too, with the hint to
  upgrade toft: a newer toft may know more values.
- A new contract reads its fields with the helpers in `schema.py` (`field_of` takes a type or
  an annotation such as `dict[str, int | float]`; `enum_of` reads a `StrEnum`;
  `refuse_other_version` checks the schema version), so every contract follows one rule.

## Tests

```sh
uv run pytest tests/unit/contracts
```

A change here is a core change, so it runs every unit test and every plugin's tests (see
`AGENTS.md`, "Tests").
