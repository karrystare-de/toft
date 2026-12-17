# 17: The planner

**What to build:** Before a runtime operation runs, main plans it: the features it needs, the
main-side reads it may use (answered now), the runtime children it may run and the main-side
writes it may ask for. A runtime handler says this in an optional `plan(params, planner)` hook,
and planning goes through the normal gates as the plugin's own module. A dry run plans no write,
and explain plans without fetching a secret, so neither can change anything.

**Blocked by:** 04 The Dispatcher and the handler lifecycle, 16 Ticket and result contracts

**Status:** done

**Design:** "Planning a call: features and the ticket", "Handlers", "Rules every plugin
follows" (Features), "Calls between processors"

**Port from:** debox plan Task 4; debox `src/debox/dispatch/planner.py` and
`src/debox/dispatch/handler.py` (`plan`, `dispatch_for`), with
`tests/unit/dispatch/test_planner.py` (fake `vault` and `storage` modules), at 1291f13.

## Acceptance criteria

- [x] Planning any runtime operation adds the plugin's base feature, and plans every param
  marked `complete="profile"` with `planner.profile`, with or without a `plan()` hook.
- [x] `planner.profile(name)` on a profile whose platform a registered plugin's
  `connector_configs` holds (a fake `oracle`) adds `<plugin>[oracle]` and keeps two answers
  (`vault.resolve`, `vault.secret`). A platform no plugin owns is `PROFILE_PLATFORM_UNOWNED`,
  raised before any secret is fetched; a profile planned twice is fetched once.
- [x] `planner.ask(operation, **params)` runs a main-side S0 read now as the plugin's module (a
  fake storage operation sees `caller` set to the plugin) and keeps its report as an answer. A
  read that is not S0 is `ASK_NOT_READ_ONLY` (hint: plan it with `defer`), a runtime operation
  `NOT_A_MAIN_OPERATION`, and an answer JSON can't carry `NOT_JSON`, naming the value's type,
  never the value.
- [x] `planner.child(operation, **params)` plans the child as well and merges its features and
  answers. A main operation is `NOT_A_RUNTIME_OPERATION`, a child that loops back to an
  operation being planned is `PLAN_CYCLE`, and the same child planned by two siblings is fine.
- [x] `planner.defer(operation, allocate=(), path_under=None, **params)` grants one main-side
  write per call and returns a new id for each `allocate` param, in a dry run too. An
  `allocate` param the operation lacks, or one the call also gives, is `INVALID_ALLOCATE` with a
  close name; `path_under` for any operation but `storage.write_file` is
  `PATH_UNDER_NOT_SUPPORTED`.
- [x] A dry-run plan holds no deferred write and refuses an `ask` with `write=True`
  (`PLAN_WRITE_IN_DRY_RUN`). An explain planner (`planner_for(..., explain=True)`, the
  design's `Planner.for_explain`) plans the same way and never calls `vault.secret`, yet
  still resolves the profile.
- [x] `planner.use_runtime(name, made_for=None)` names the runtime the call must run in.
- [x] A plan builds a `Ticket` with its features, answers, children, deferred grants and
  `planned_at`: main's local time, with its offset, when planning started.
- [x] `context.dispatch_for(module, operation, ...)` is refused with `NOT_EXECUTOR` for any
  module but the one that provides the executor.
- [x] Every planner error has a hint that says how to fix it.
- [x] The dispatch README describes the `plan()` hook and the planner, and the plan's ticket
  status is updated (there is no new help text).

## Comments

- 2026-12-17, when it was built: the planner lives in `toft.dispatch.planner` (`Planner`,
  `Plan`, `call_of`, `ticket_params`), with `platform_owners` in `connectors.py` and
  `to_json` / `fields_to_json` in `wire.py`, as in debox. `Handler.plan` is a classmethod that
  does nothing by default. The planner asks as the planned module's own context; the
  Dispatcher now keeps one context per module (`UNKNOWN_MODULE` for one it does not know),
  so planning many calls keeps no more of them. `dispatch_for` is
  `Dispatcher.dispatch_for(context, module, ...)` behind `HandlerContext.dispatch_for`; it
  returns a failed result like `dispatch_child`. `Dispatcher.handler_for(operation)` gives a
  handler class or `UNKNOWN_OPERATION`.
- Calls made while building it:
  - `to_json` refuses a float that is not finite and a mapping key that is not text
    (`NOT_JSON`), with the contracts' own refusal, where debox let both through.
  - `profile` keeps the resolved profile, so a profile planned twice runs `vault.resolve`
    once too, not only `vault.secret`.
  - `ask`, `child` and `defer` take the operation positional-only, so a param may be named
    `operation`.
  - Ported from debox though no criterion names it: the planner refuses an S1+ child or
    deferred write in an archived tenant (`TENANT_ARCHIVED`), as the design's Dispatcher
    section says.
- Left to their tickets: `stage`, `fetch_targets` and `download_targets` go with `files.py`
  (21); explain's `would_ask`, `would_defer`, `profiles` and `planner_for(explain=True,
  dry_run=)` (28); `explain_plan` and `plan_call` (18, 28); a marker that lets `child` take
  dataset's main-side lake reads and writes (31, ADR 0004).
- 2026-12-17, the fixes after two reviews (standards and spec):
  - `ask` refuses `vault.secret` (`ASK_SECRET`): the design makes it S0, so its tier let a
    plan hook fetch a secret, in explain too. Only `profile` fetches it, never in explain.
    The tests' fake `vault.secret` is S0 as in the design (a profile now plans in an
    archived tenant, as it will with the real vault).
  - A plan hook raising anything but a `HandlerError` is `UNEXPECTED_ERROR` naming the type
    and operation only (`from None`), as the Dispatcher reports a handler's bug.
  - `path_under` is refused at plan time: `INVALID_PARAMS` for `..`, a backslash, a drive,
    a leading `/` or a value that is not text; `INVALID_NAME` for a folder name Windows
    would refuse or change, named by its place, never its text. Windows' name rule is
    `toft.core.names.name_problem` and `WINDOWS_NAME_RULE`, for ticket 21's `safe_name`
    and storage's writes to share.
  - A dry run or explain plans an S1 runtime child, as the design says: a child's planner
    keeps its parent's dry run, so none of the child's writes is granted and a write ask is
    refused. A child that would write anyway is refused by its own plan
    (`DRY_RUN_CHILD_WRITES`, ticket 31). A test shows it.
  - A profile planned by a second module is still fetched once, and answered under each
    module that plans it, as the job's grants are keyed by module.
  - `Plan.tenant` and `Plan.temp` are `None` when there is none; `Plan.ticket` refuses
    them with 06's `TENANT_REQUIRED` and `TEMP_REQUIRED` (INTERNAL: an executor's bug).
  - One `NOT_JSON` refusal: `toft.contracts.refuse_not_json` (and `not_json`), which
    `WireContract.to_bytes` and `to_json` both use; `to_json` only turns sets, paths,
    tuples and configs into JSON first. A report nested too deeply is `NOT_JSON`, not a
    `RecursionError`. `FOLDER_WRITE` lives in `planner.py`.
  - A planner comes only from `Dispatcher.planner_for(context, module, ...)`, which, like
    `dispatch_for`, takes only the executor's module's own context (`NOT_EXECUTOR`,
    `NOT_A_HANDLER_CONTEXT`); nothing outside the Dispatcher calls `_context`.
    `Planner.for_explain` is `planner_for(..., explain=True)`.
  - The tenant rules are one Dispatcher method, `refuse_by_tenant(cls)` (06's
    `needs_tenant` and `TENANT_REQUIRED`, then `TENANT_ARCHIVED`), which the preflight and
    the planner's `child` and `defer` share; the preflight starts with `handler_for`.
  - `_parse` takes a `_Verb` (ask, defer, child) instead of the verb's text as a flag;
    `platform_owners` tests the platform's type once and names a non-text one's type.
  - The tests use conftest's `marker` and share bases (`RuntimeOp`, `Cyc`) instead of
    inheriting from siblings.
  - Ticket 09 has a note: `vault.secret`'s report reaches `RunStore.finished`, so
    `history_keys` must drop it.
  - The planner's context is private (`_context`, `_contexts`): a plan hook has the verbs
    and `planner.module` only, so it cannot dispatch `vault.secret` past `ask`, in explain
    or not. A test walks a hook's planner and a child's for anything that dispatches.
  - `schema.frozen(value, where)` refuses a value nested too deeply to keep with the wire's
    `NOT_JSON` (`call: nested too deeply`) instead of a bare `RecursionError`, so making
    such a `Call` fails as writing it would; reading such bytes stays `INVALID_CONTRACT`.
  - Tickets 06 (tenants) and 05 (the architecture checker) are merged in; the checker
    finds no violation.
