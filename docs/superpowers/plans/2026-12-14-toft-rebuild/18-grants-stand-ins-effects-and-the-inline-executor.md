# 18: Grants, stand-ins, effects and the inline executor

**What to build:** A runtime operation runs on a ticket: inside it, a granted runtime child
runs, a planned read gets its stored answer, a planned write is recorded as an effect, and
anything else is refused with `NOT_GRANTED`. Afterwards main applies the effects in order
through the normal gates and records the child runs under the parent. This ticket builds all of
that with an inline executor that runs the ticket in the same process, so every plugin's tests
take the real ticket path with no process and no uv, through `toft.testing.inline_session()`.

**Blocked by:** 09 Runs and their logs, 11 Temp scopes, the sweep and Doctor, 17 The planner

**Status:** done

**Design:** "Child calls inside a runtime", "Results, effects and run history", "Single use,
spelled out", "Modules: `ModuleSpec`", "The Dispatcher", "Tests"

**Port from:** debox plan Task 5; debox `src/debox/dispatch/{executor,grants,ticketrun,apply,inline,calls}.py`,
`src/debox/testing.py` and the echo plugin's `ask_path`, `register`, `sneak`, `nested` and
`secret` operations, at 1291f13.

## Acceptance criteria

- [x] A runtime operation dispatched with no executor fails with `NO_EXECUTOR`; a second module
  that provides an executor is refused with `EXECUTOR_EXISTS`.
- [x] `toft.testing.inline_session()` makes a tenant in the test's `TOFT_HOME` and registers
  the managing modules, the given plugins and a stand-in `runtimes` module whose executor runs
  tickets in-process; an echo call through it returns its report and records one run carrying
  the session.
- [x] Inside a ticket, an operation it did not plan (`echo.sneak`) is `NOT_GRANTED`, and the
  hint names the operation and the plugin whose `plan()` must declare it. A planned read with
  other params, or an operation with no handler there, is `NOT_GRANTED` too, never
  `UNKNOWN_OPERATION`.
- [x] A granted child runs in the same ticket (`echo.nested` runs `echo.say`), and a planned
  read returns its stored report exactly (`echo.ask_path`).
- [x] A deferred write (`echo.register` deferring `artifacts.register`) returns
  `{"deferred": true}` at once, and main applies it after the call. An id the plan allocated
  (`defer(allocate=...)`, a test sink's `sink.label`) comes back in that answer, and main
  applies the write with it whatever the job passed; the id comes back in the call's
  `effects` too. `artifacts.register` allocates none: only storage gives an artifact id
  (ticket 13). A second write that matches only a used grant is `NOT_GRANTED`, with the hint
  that the grant was used; a write carrying an in-process value is `VALUE_NOT_DEFERRABLE`.
- [x] A folder grant matches only `storage.write_file` of a file inside the folder (`out/a.csv`
  yes; `out/../x`, `other/a.csv` and a name storage refuses no; `\` is a separator, as in
  storage), once per file name, names that differ only in case counted once on Windows and
  macOS, and one name spelled two ways in Unicode counted once everywhere.
- [x] Main applies effects in order, each only if the ticket granted it. A failed effect makes
  the call PARTIAL with that effect's error and an `EFFECTS_SKIPPED` warning counting the rest;
  a failed call still gets the effects it asked for before it failed. The applied effects'
  reports are in the call's report as `effects`, in order.
- [x] A result for another ticket is `TICKET_MISMATCH`. A report holding a value JSON can't
  carry fails the call with `NOT_JSON` naming "the report of <operation>" and the value's type,
  and its effects and child runs are still applied.
- [x] Child runs come back sanitized and are recorded under the parent run with `caller` and
  `parent_run_id`; answered reads and deferred writes are not recorded as runs inside the
  ticket.
- [x] Inside a ticket, the tenant context cannot open a catalog or the tenant's `files/`
  (`NOT_GRANTED`).
- [x] Each inline call gets its own temp scope from storage and discards it afterwards, and the
  inline executor names no runtime in a report. No fake vault secret (read by `echo.secret`)
  appears in the result, the errors, run history or any file under `TOFT_HOME`.
- [x] The dispatch README, the echo plugin's generated README and a testing note on
  `inline_session` are updated, and the plan's ticket status is updated.

## Comments

- 2026-12-17, from ticket 10's review: a ticket carries an `OutsidePath` param as it was given
  (`OutsidePath.given`, text) and the runtime side binds it again before the handler runs, as
  the Dispatcher does (`toft.core.params.bind_outside_paths`): against the same tenant, with
  the field's `Outside` declaration, so the checks (`OTHER_TENANT_PATH`, `INSIDE_TOFT_HOME`,
  `PATH_OUTSIDE_GIVEN`) run where the file is used. The inline executor builds that path here;
  the worker (ticket 22) reads the same ticket. Test it with an outside path in another
  tenant's folder: refused on the runtime side, nothing run.
- 2026-12-18, when built: grants live in `toft.dispatch.grants` (`Grants`, and `CallRules`,
  what a Dispatcher asks of the place it runs in: `IN_MAIN` or a ticket's `Grants`), the
  ticket's run in `_ticketrun.py` (`TicketRun`, the stand-ins, `BufferedRunStore`), main's
  side in `apply.py` (`apply_result`) and `Dispatcher.record_imported`, and the inline
  executor in `_inline.py`, used by `toft.testing.inline_session`. `TicketRun` and
  `InlineExecutor` are private: the architecture checker refuses a module or plugin that
  imports them, names them, or imports a private dispatch module.
- Calls made while building it, and after the review:
  - **A partial effect stops the rest**, as a failed one does: later effects may depend on
    it. The call is PARTIAL (FAILED stays FAILED), with every error and warning of the
    effect that stopped it and an `EFFECTS_SKIPPED` warning. An effect's status counts, not
    its error count. The design's "Results, effects and run history" says so.
  - **Child runs keep the runtime's times.** Each record carries `started_at` and
    `finished_at`; main keeps them within the parent run's window and clamps a time outside
    it. Main records child runs before it applies effects. A record main cannot read is a
    `RUN_RECORD_INVALID` warning, not a failure: the effects still apply.
  - **An envelope is applied once** (`RESULT_APPLIED`); an envelope for another call is
    `TICKET_MISMATCH`.
  - **Secrets.** An answer whose report is a secret (`vault.secret`, from a profile) carries
    `secret: true` in the ticket, and the runtime scrubs it from child runs, errors, warnings
    and the outcome before it builds the envelope. Main's scrub on import stays as a
    backstop.
  - **Criterion 5** was amended: the allocated id is proven with `sink.label`, and comes
    back in the call's `effects`; an artifact id stays storage's (ticket 13).
  - **Folder grants** read each name by storage's rule (`core.scoped_paths.relative_parts`,
    `name_problem`): `\` is a separator, and `out/a.csv.`, `out/CON` or a NUL are refused.
    One write per file is keyed as storage keys a name (`core.paths.same_name_key`: NFC, and
    casefolded on Windows and macOS). The grant is tested at the `Grants` level until
    `storage.write_file` lands; ticket 21 tests end to end that main applies only a granted
    write.
  - **The personal level.** An S0 runtime call through `s.personal` runs; its temp scope is
    made in the session's own tenant (`TenantContext.temp_home`), since toft's scratch is no
    write to personal. A write it plans stays `PERSONAL_READ_ONLY`.
- What inline mode can't prove: the job runs in the test's process, so a handler that keeps a
  context in a global or finds main's Dispatcher through `gc` reaches it there. Only a real
  worker (ticket 22) closes that; `toft.testing` and the dispatch README say so.
