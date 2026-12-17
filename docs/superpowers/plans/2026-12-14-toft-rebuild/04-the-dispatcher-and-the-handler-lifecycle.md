# 04: The Dispatcher and the handler lifecycle

**What to build:** The one gate every action passes through. A module declares its handlers
in a `ModuleSpec`; the Dispatcher registers it, builds each request's typed params, runs the
handler's lifecycle (`on_init`, `on_handle`, `on_shutdown`) and returns a result, whoever the
caller is. A handler reaches another module only by dispatching a child operation through its
context, which runs on the same Dispatcher and tenant and records who called it. The module
lists (`MANAGING`, `MODULES`, `FIRST_PARTY`) and the internal `echo` test plugin give later
tickets something real to register.

**Blocked by:** 02 Errors, params and configs, 03 Contracts and catalogs

**Status:** done

**Design:** "Handlers", "Modules: `ModuleSpec`", "The Dispatcher", "What runs where", "The
repository", "Rules every plugin follows"

**Port from:** debox plan Task 1 (`runs_in`, the echo plugin) and debox foundation plan Task 6
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/dispatch/` (`handler`, `dispatcher`, `module`), `src/debox/modules.py` and
`plugins/echo/` at 1291f13.

## Acceptance criteria

- [x] A handler declares a stable `<module>.<operation>` name, `params_cls`, `safety_tier`
      (`S0`, `S1` or `S2`), `module` and `runs_in` (default `"main"`). `Dispatcher.register`
      refuses, each with a hint: another `runs_in` (`INVALID_RUNS_IN`), an unknown tier
      (`INVALID_SAFETY_TIER`), a handler whose `module` is not its spec's
      (`HANDLER_MODULE_MISMATCH`), a second module or operation of one name (`MODULE_EXISTS`,
      `OPERATION_EXISTS`), a module named `session` (`MODULE_NAME_RESERVED`) and a param named
      like a global CLI flag (`PARAM_NAME_RESERVED`).
- [x] The Dispatcher builds `params_cls` before `on_handle`, so a bad request fails with
      `INVALID_PARAMS` and the handler never runs. It calls `on_init` once before the first
      `on_handle` and `on_shutdown` when it closes, also after an `on_init` that failed part
      way (`HANDLER_INIT_FAILED`); nothing else calls the hooks.
- [x] An unknown operation fails with `UNKNOWN_OPERATION` and a "Did you mean" hint. An
      unexpected exception in a handler becomes `UNEXPECTED_ERROR` naming the exception's type
      only: a test puts a marker secret in the exception's message and finds it nowhere in the
      result.
- [x] `context.dispatch(op, value=None, **params)` runs a child on the same Dispatcher and
      tenant, sets `request.caller` to the calling handler's module and the child's
      `parent_run_id`, and raises in the parent when the child fails unless `check=False`. A
      top-level call has `caller=None`.
- [x] A hidden, child-only operation dispatched at the top level fails with `CHILD_ONLY`.
- [x] In an archived tenant the Dispatcher refuses an S1 or S2 operation with
      `TENANT_ARCHIVED` (the hint says how to unarchive) and still runs an S0 one.
- [x] A `runtime` operation has its params built and its run recorded like any call, then goes
      to the injected executor; with none it fails with `NO_EXECUTOR`, and a second spec that
      sets `executor` is refused with `EXECUTOR_EXISTS`. Runs go to an injected `RunStore`; a
      null store serves until ticket 09.
- [x] `dispatcher.modules()` returns the registered specs with `owns_scope`, `scope` (the
      module's name unless set), `artifact_types`, `connector_configs`, `run_store` and
      `executor`.
- [x] `toft.modules.MANAGING` lists the managing modules; `MODULES` adds the `MODULE` of each
      plugin `FIRST_PARTY` names, imported on its first read and not when `toft.modules` is
      imported (a test shows the import does not happen early).
- [x] The `echo` plugin is the package `toft-echo`, with an empty `run` extra and
      `[tool.toft] internal = true`. `MODULES` leaves it out; a test registers it and finds
      `echo.say(text)` with `runs_in` `runtime`.
- [x] The plugin authoring guide (`plugins/README.md`) covers layout, the light part, features,
      `runs_in` and tests; the dispatch README explains handlers, `ModuleSpec` and child
      dispatch; ticket 04 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, when it was built: `MANAGING` and `FIRST_PARTY` are empty until the managing
  modules and the first-party plugins land; each of their tickets adds itself. The Dispatcher
  reads its tenant through the `toft.dispatch.Tenant` protocol (name, environment, archived),
  which ticket 06's `TenantContext` satisfies, and `tenant_archived` lives in
  `toft.dispatch`. `context.dispatch` returns the child's `ExecutionResult` (the design's
  "-> Outcome" was debox's result too). Left for their tickets: `needs_tenant` and
  `TENANT_REQUIRED` (06), `operations()` for the CLI (08), `history_keys` and `recorded`
  (09), `session_call` and `session_id` (11), `plan()` and `dispatch_for` (17), cursors (20)
  and `TOFT_DEBUG` traces (22).
- 2026-12-17, after two reviews, fixed on this branch:
  - `dispatch` never raises: a bug in a params class while the params are built, and an
    `Outcome` that cannot become a result (an unknown status, a report that is no mapping),
    are `UNEXPECTED_ERROR` naming the type only; the second is recorded as failed, not
    cancelled.
  - `register` refuses a param named `value`, `check` or `from_cli` (`PARAM_NAME_RESERVED`),
    and a missing name or one that is not `<module>.<operation>` (`HANDLER_NAME_INVALID`).
  - A failed child's note stays one short note, `(child run X; failed N levels down, in run
    Y)`, instead of growing a run id per level.
  - A failed shutdown before an init retry is a `SHUTDOWN_FAILED` warning on that call.
  - Child calls go through `Dispatcher.dispatch_child(context, ...)`, which takes only a
    context it gave out (`NOT_A_HANDLER_CONTEXT`), so a caller still cannot be forged.
  - `FAILED_WITHOUT_ERROR` is built once (`toft.contracts.result.failed_without_error`);
    `SAFETY_TIERS` and `RUNS_IN` come from the Literals; `_record` takes the store call;
    `_dispatch` takes its flags by keyword; `_unexpected` is private and takes
    `(run_id, operation, exc)` like `_failed`; the failed-init map is `_failed_inits`.
  - Hints and docs no longer say "check" for what is not a data check.
  - The dispatch tests share `tenant`, `store` and `marker` through
    `tests/unit/dispatch/conftest.py`; the echo plugin's tests keep their own tenant.
  - `plugins/README.md` says toft itself is the exception to "lower bound and a cap".
  - Kept from debox ahead of ticket 09's real store: a run store that fails never fails the
    call; the result gets a `RUN_NOT_RECORDED` warning instead. `finished` is tried once
    more first, so a short lock does not leave a run `running`.
  - Tickets 06 (`needs_tenant`) and 08 (`operations()`) have a Comments note each, and the
    design's child-dispatch line says `-> ExecutionResult`.
