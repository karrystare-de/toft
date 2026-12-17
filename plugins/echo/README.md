# Echo

Test fixture that proves runtime routing.

## What it is

Plugin `toft-echo` (import `toft_echo`), module `echo`.

**Tags:** test.

**Internal:** a fixture for tests. Main does not depend on it and `toft.modules` does not list
it; tests register it.

## Operations

| Operation | Runs in | Tier | Help |
|---|---|---|---|
| `echo.say` | runtime | S0 | Say the text back (a fixture for runtime routing). |

## Tests

`uv run pytest plugins/echo` (set up the workspace first with
`uv sync --all-packages --all-extras`).

## Notes

<!-- notes: begin (hand-written; kept when the README is regenerated) -->
- `echo.say` runs in a runtime, so a Dispatcher needs an executor to run it. Until the
  runtimes module provides one, `tests/test_echo.py` registers a small in-process stand-in.
<!-- notes: end -->
