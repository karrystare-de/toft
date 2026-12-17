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
  (`PLAN_WRITE_IN_DRY_RUN`). `Planner.for_explain` plans the same way and never calls
  `vault.secret`, yet still resolves the profile.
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
  Dispatcher now keeps one context per module (`_context`, `UNKNOWN_MODULE` for one it does
  not know), so planning many calls keeps no more of them. `dispatch_for` is
  `Dispatcher.dispatch_for(context, module, ...)` behind `HandlerContext.dispatch_for`; it
  returns a failed result like `dispatch_child`. `Dispatcher.handler_for(operation)` gives a
  handler class or `UNKNOWN_OPERATION`.
- Calls made while building it:
  - `to_json` refuses a float that is not finite and a mapping key that is not text
    (`NOT_JSON`), as the contracts' bytes do, where debox let both through.
  - `profile` keeps the resolved profile, so a profile planned twice runs `vault.resolve`
    once too, not only `vault.secret`.
  - `ask`, `child` and `defer` take the operation positional-only, so a param may be named
    `operation`.
  - Ported from debox though no criterion names it: the planner refuses an S1+ child or
    deferred write in an archived tenant (`TENANT_ARCHIVED`), as the design's Dispatcher
    section says.
- Left to their tickets: `stage`, `fetch_targets`, `download_targets` and the `path_under`
  folder check (`INVALID_PARAMS`, `INVALID_NAME`) go with `files.py` (21); explain's
  `would_ask`, `would_defer`, `profiles` and `for_explain(dry_run=)` (28); `explain_plan`
  and `plan_call` (18, 28); a marker that lets `child` take dataset's main-side lake reads
  and writes (31, ADR 0004); `needs_tenant` in the archived check (06).
