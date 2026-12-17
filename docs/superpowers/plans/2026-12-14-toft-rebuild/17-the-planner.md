# 17: The planner

**What to build:** Before a runtime operation runs, main plans it: the features it needs, the
main-side reads it may use (answered now), the runtime children it may run and the main-side
writes it may ask for. A runtime handler says this in an optional `plan(params, planner)` hook,
and planning goes through the normal gates as the plugin's own module. A dry run plans no write,
and explain plans without fetching a secret, so neither can change anything.

**Blocked by:** 04 The Dispatcher and the handler lifecycle, 16 Ticket and result contracts

**Status:** ready-for-agent

**Design:** "Planning a call: features and the ticket", "Handlers", "Rules every plugin
follows" (Features), "Calls between processors"

**Port from:** debox plan Task 4; debox `src/debox/dispatch/planner.py` and
`src/debox/dispatch/handler.py` (`plan`, `dispatch_for`), with
`tests/unit/dispatch/test_planner.py` (fake `vault` and `storage` modules), at 1291f13.

## Acceptance criteria

- [ ] Planning any runtime operation adds the plugin's base feature, and plans every param
  marked `complete="profile"` with `planner.profile`, with or without a `plan()` hook.
- [ ] `planner.profile(name)` on a profile whose platform a registered plugin's
  `connector_configs` holds (a fake `oracle`) adds `<plugin>[oracle]` and keeps two answers
  (`vault.resolve`, `vault.secret`). A platform no plugin owns is `PROFILE_PLATFORM_UNOWNED`,
  raised before any secret is fetched; a profile planned twice is fetched once.
- [ ] `planner.ask(operation, **params)` runs a main-side S0 read now as the plugin's module (a
  fake storage operation sees `caller` set to the plugin) and keeps its report as an answer. A
  read that is not S0 is `ASK_NOT_READ_ONLY` (hint: plan it with `defer`), a runtime operation
  `NOT_A_MAIN_OPERATION`, and an answer JSON can't carry `NOT_JSON`, naming the value's type,
  never the value.
- [ ] `planner.child(operation, **params)` plans the child as well and merges its features and
  answers. A main operation is `NOT_A_RUNTIME_OPERATION`, a child that loops back to an
  operation being planned is `PLAN_CYCLE`, and the same child planned by two siblings is fine.
- [ ] `planner.defer(operation, allocate=(), path_under=None, **params)` grants one main-side
  write per call and returns a new id for each `allocate` param, in a dry run too. An
  `allocate` param the operation lacks, or one the call also gives, is `INVALID_ALLOCATE` with a
  close name; `path_under` for any operation but `storage.write_file` is
  `PATH_UNDER_NOT_SUPPORTED`.
- [ ] A dry-run plan holds no deferred write and refuses an `ask` with `write=True`
  (`PLAN_WRITE_IN_DRY_RUN`). `Planner.for_explain` plans the same way and never calls
  `vault.secret`, yet still resolves the profile.
- [ ] `planner.use_runtime(name, made_for=None)` names the runtime the call must run in.
- [ ] A plan builds a `Ticket` with its features, answers, children, deferred grants and
  `planned_at`: main's local time, with its offset, when planning started.
- [ ] `context.dispatch_for(module, operation, ...)` is refused with `NOT_EXECUTOR` for any
  module but the one that provides the executor.
- [ ] Every planner error has a hint that says how to fix it.
- [ ] The dispatch README describes the `plan()` hook and the planner, and the plan's ticket
  status is updated (there is no new help text).
