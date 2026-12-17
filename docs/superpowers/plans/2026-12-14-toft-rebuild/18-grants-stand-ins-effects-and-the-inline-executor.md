# 18: Grants, stand-ins, effects and the inline executor

**What to build:** A runtime operation runs on a ticket: inside it, a granted runtime child
runs, a planned read gets its stored answer, a planned write is recorded as an effect, and
anything else is refused with `NOT_GRANTED`. Afterwards main applies the effects in order
through the normal gates and records the child runs under the parent. This ticket builds all of
that with an inline executor that runs the ticket in the same process, so every plugin's tests
take the real ticket path with no process and no uv, through `toft.testing.inline_session()`.

**Blocked by:** 09 Runs and their logs, 11 Temp scopes, the sweep and Doctor, 17 The planner

**Status:** ready-for-agent

**Design:** "Child calls inside a runtime", "Results, effects and run history", "Single use,
spelled out", "Modules: `ModuleSpec`", "The Dispatcher", "Tests"

**Port from:** debox plan Task 5; debox `src/debox/dispatch/{executor,grants,ticketrun,apply,inline,calls}.py`,
`src/debox/testing.py` and the echo plugin's `ask_path`, `register`, `sneak`, `nested` and
`secret` operations, at 1291f13.

## Acceptance criteria

- [ ] A runtime operation dispatched with no executor fails with `NO_EXECUTOR`; a second module
  that provides an executor is refused with `EXECUTOR_EXISTS`.
- [ ] `toft.testing.inline_session()` makes a tenant in the test's `TOFT_HOME` and registers
  the managing modules, the given plugins and a stand-in `runtimes` module whose executor runs
  tickets in-process; an echo call through it returns its report and records one run carrying
  the session.
- [ ] Inside a ticket, an operation it did not plan (`echo.sneak`) is `NOT_GRANTED`, and the
  hint names the operation and the plugin whose `plan()` must declare it. A planned read with
  other params, or an operation with no handler there, is `NOT_GRANTED` too, never
  `UNKNOWN_OPERATION`.
- [ ] A granted child runs in the same ticket (`echo.nested` runs `echo.say`), and a planned
  read returns its stored report exactly (`echo.ask_path`).
- [ ] A deferred write (`echo.register` deferring `artifacts.register`) returns
  `{"deferred": true}` with main's allocated ids at once, and main applies it after the call
  with those ids. A second write that matches only a used grant is `NOT_GRANTED`, with the hint
  that the grant was used; a write carrying an in-process value is `VALUE_NOT_DEFERRABLE`.
- [ ] A folder grant matches only `storage.write_file` of a file inside the folder (`out/a.csv`
  yes; `out/../x`, `other/a.csv` and a path with a backslash no), once per file name, names that
  differ only in case counted once on Windows and macOS.
- [ ] Main applies effects in order, each only if the ticket granted it. A failed effect makes
  the call PARTIAL with that effect's error and an `EFFECTS_SKIPPED` warning counting the rest;
  a failed call still gets the effects it asked for before it failed. The applied effects'
  reports are in the call's report as `effects`, in order.
- [ ] A result for another ticket is `TICKET_MISMATCH`. A report holding a value JSON can't
  carry fails the call with `NOT_JSON` naming "the report of <operation>" and the value's type,
  and its effects and child runs are still applied.
- [ ] Child runs come back sanitized and are recorded under the parent run with `caller` and
  `parent_run_id`; answered reads and deferred writes are not recorded as runs inside the
  ticket.
- [ ] Inside a ticket, the tenant context cannot open a catalog or the tenant's `files/`
  (`NOT_GRANTED`).
- [ ] Each inline call gets its own temp scope from storage and discards it afterwards, and the
  inline executor names no runtime in a report. No fake vault secret (read by `echo.secret`)
  appears in the result, the errors, run history or any file under `TOFT_HOME`.
- [ ] The dispatch README, the echo plugin's generated README and a testing note on
  `inline_session` are updated, and the plan's ticket status is updated.

## Comments

- 2026-12-17, from ticket 10's review: a ticket carries an `OutsidePath` param as it was given
  (`OutsidePath.given`, text) and the runtime side binds it again before the handler runs, as
  the Dispatcher does (`toft.core.params.bind_outside_paths`): against the same tenant, with
  the field's `Outside` declaration, so the checks (`OTHER_TENANT_PATH`, `INSIDE_TOFT_HOME`,
  `PATH_OUTSIDE_GIVEN`) run where the file is used. The inline executor builds that path here;
  the worker (ticket 22) reads the same ticket. Test it with an outside path in another
  tenant's folder: refused on the runtime side, nothing run.
