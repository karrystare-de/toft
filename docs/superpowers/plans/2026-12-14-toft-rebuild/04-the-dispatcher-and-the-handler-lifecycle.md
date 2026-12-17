# 04: The Dispatcher and the handler lifecycle

**What to build:** The one gate every action passes through. A module declares its handlers
in a `ModuleSpec`; the Dispatcher registers it, builds each request's typed params, runs the
handler's lifecycle (`on_init`, `on_handle`, `on_shutdown`) and returns a result, whoever the
caller is. A handler reaches another module only by dispatching a child operation through its
context, which runs on the same Dispatcher and tenant and records who called it. The module
lists (`MANAGING`, `MODULES`, `FIRST_PARTY`) and the internal `echo` test plugin give later
tickets something real to register.

**Blocked by:** 02 Errors, params and configs, 03 Contracts and catalogs

**Status:** ready-for-agent

**Design:** "Handlers", "Modules: `ModuleSpec`", "The Dispatcher", "What runs where", "The
repository", "Rules every plugin follows"

**Port from:** debox plan Task 1 (`runs_in`, the echo plugin) and debox foundation plan Task 6
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/dispatch/` (`handler`, `dispatcher`, `module`), `src/debox/modules.py` and
`plugins/echo/` at 1291f13.

## Acceptance criteria

- [ ] A handler declares a stable `<module>.<operation>` name, `params_cls`, `safety_tier`
      (`S0`, `S1` or `S2`), `module` and `runs_in` (default `"main"`). `Dispatcher.register`
      refuses, each with a hint: another `runs_in` (`INVALID_RUNS_IN`), an unknown tier
      (`INVALID_SAFETY_TIER`), a handler whose `module` is not its spec's
      (`HANDLER_MODULE_MISMATCH`), a second module or operation of one name (`MODULE_EXISTS`,
      `OPERATION_EXISTS`), a module named `session` (`MODULE_NAME_RESERVED`) and a param named
      like a global CLI flag (`PARAM_NAME_RESERVED`).
- [ ] The Dispatcher builds `params_cls` before `on_handle`, so a bad request fails with
      `INVALID_PARAMS` and the handler never runs. It calls `on_init` once before the first
      `on_handle` and `on_shutdown` when it closes, also after an `on_init` that failed part
      way (`HANDLER_INIT_FAILED`); nothing else calls the hooks.
- [ ] An unknown operation fails with `UNKNOWN_OPERATION` and a "Did you mean" hint. An
      unexpected exception in a handler becomes `UNEXPECTED_ERROR` naming the exception's type
      only: a test puts a marker secret in the exception's message and finds it nowhere in the
      result.
- [ ] `context.dispatch(op, value=None, **params)` runs a child on the same Dispatcher and
      tenant, sets `request.caller` to the calling handler's module and the child's
      `parent_run_id`, and raises in the parent when the child fails unless `check=False`. A
      top-level call has `caller=None`.
- [ ] A hidden, child-only operation dispatched at the top level fails with `CHILD_ONLY`.
- [ ] In an archived tenant the Dispatcher refuses an S1 or S2 operation with
      `TENANT_ARCHIVED` (the hint says how to unarchive) and still runs an S0 one.
- [ ] A `runtime` operation has its params built and its run recorded like any call, then goes
      to the injected executor; with none it fails with `NO_EXECUTOR`, and a second spec that
      sets `executor` is refused with `EXECUTOR_EXISTS`. Runs go to an injected `RunStore`; a
      null store serves until ticket 09.
- [ ] `dispatcher.modules()` returns the registered specs with `owns_scope`, `scope` (the
      module's name unless set), `artifact_types`, `connector_configs`, `run_store` and
      `executor`.
- [ ] `toft.modules.MANAGING` lists the managing modules; `MODULES` adds the `MODULE` of each
      plugin `FIRST_PARTY` names, imported on its first read and not when `toft.modules` is
      imported (a test shows the import does not happen early).
- [ ] The `echo` plugin is the package `toft-echo`, with an empty `run` extra and
      `[tool.toft] internal = true`. `MODULES` leaves it out; a test registers it and finds
      `echo.say(text)` with `runs_in` `runtime`.
- [ ] The plugin authoring guide (`plugins/README.md`) covers layout, the light part, features,
      `runs_in` and tests; the dispatch README explains handlers, `ModuleSpec` and child
      dispatch; ticket 04 is `Status: done`, criteria ticked.
