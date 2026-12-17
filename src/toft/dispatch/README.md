# dispatch: how every call runs

`toft.dispatch` is one of the three core packages (with `toft.core` and `toft.contracts`):
the only toft code a module or plugin may import. Every module and plugin uses it to define
its operations, and every call goes through it: the CLI, the console, notebooks, scripts and
sessions all reach a handler through the `Dispatcher`. It has no operations of its own.

| File | What it gives |
|---|---|
| `handler.py` | `Handler` and its lifecycle, `Request`, `Outcome`, `HandlerContext` (child dispatch). |
| `module.py` | `ModuleSpec`: what every module and plugin exports as `MODULE`. |
| `dispatcher.py` | The `Dispatcher`, `RunStore` and `NullRunStore`. |
| `executor.py` | The `Executor` interface and `RuntimeCall`, for `runs_in="runtime"` operations. |

`HandlerError` (from `toft.core.errors`) is exported here too.

## Handlers

An operation is a class that subclasses `Handler`. It declares:

| Attribute | What it is |
|---|---|
| `name` | `<module>.<operation>`, stable once it is out: `hello.greet`. |
| `module` | The module it belongs to: the first part of `name`. |
| `params_cls` | Its keyword-only `Params` (see `toft.core.params`). The base `Params` takes none. |
| `safety_tier` | `S0` reads only; `S1` changes something; `S2` changes something for good. |
| `runs_in` | `"main"` (the default) or `"runtime"`, for anything that touches a driver or a remote system. |
| `hidden` | `True`: left out of the CLI, completion and the facades. Default `False`. |
| `child_only` | `True`: only another operation runs it; a top-level call is `CHILD_ONLY`. Default `False`. |
| `needs_tenant` | `False` only for the tenant commands, which run without a tenant (and refuse a tenant's Dispatcher). Default `True`. |

The docstring's first line is its one-line help. `on_handle(request)` does the work and
returns an `Outcome`: a status, a report, warnings, errors, metrics, a value, the data's
classification and the artifacts it touched. An expected failure raises `HandlerError` with
a hint that says how to fix it.

```python
from dataclasses import dataclass, field

from toft.core.config import ModuleConfig
from toft.core.params import Params
from toft.core.tenant import TenantContext, toft_home
from toft.dispatch import Dispatcher, Handler, ModuleSpec, NullRunStore, Outcome, Request


@dataclass(frozen=True, kw_only=True)
class GreetParams(Params):
    name: str = field(metadata={"help": "Who to greet.", "positional": True})


class Greet(Handler):
    """Greet someone."""

    name = "hello.greet"
    module = "hello"
    params_cls = GreetParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        return Outcome(report={"greeting": f"hello, {request.params.name}"})


MODULE = ModuleSpec("hello", ModuleConfig, (Greet,))

acme = TenantContext.at(toft_home(), "acme")  # a session takes it from resolve_tenant
dispatcher = Dispatcher(acme, {}, NullRunStore())
dispatcher.register(MODULE)
result = dispatcher.dispatch("hello.greet", name="ada")
print(result.status, dict(result.report))

refused = dispatcher.dispatch("hello.greet", nmae="ada")
print(refused.errors[0].code, "|", refused.errors[0].hint)
```

```text
success {'greeting': 'hello, ada'}
INVALID_PARAMS | Did you mean `name`? Pass `name` (str). Valid parameters: name.
```

### The lifecycle

A handler holds what it opens (a connection, a file) in three hooks. Only the Dispatcher
calls them; a handler never calls its own.

- `on_init(context)` runs once, on the operation's first call: make sure the config and the
  drivers are usable, open long-lived resources. When it raises anything but a `HandlerError`, the call
  fails with `HANDLER_INIT_FAILED` naming the exception's type, and the next call tries again
  with a new handler, after shutting the failed one down. When that shutdown fails, the
  retrying call's result carries a `SHUTDOWN_FAILED` warning.
- `on_handle(request)` runs for each call, with the params already built.
- `on_shutdown()` runs once, when the Dispatcher closes (`dispatcher.close()`, or the end of
  `with dispatcher:`), newest handler first. It also runs after an `on_init` that failed part
  way, so it must tolerate a partial init.

## Modules: `ModuleSpec`

Every module and plugin exports `MODULE = ModuleSpec(...)`:

| Field | What it is |
|---|---|
| `name`, `config_cls`, `handlers` | The module's name, its `ModuleConfig` class and its handler classes. |
| `owns_scope`, `scope` | Whether it owns a scope, and the scope's top-level name: its own name unless set (`notebooks` for `notebook`). |
| `artifact_types` | The artifact types it registers. |
| `connector_configs` | Platform to `ConnectorConfig` class; the plugin that holds a platform owns its feature. |
| `run_store` | Set by the module that keeps run history (`runs`): its tenant to its `RunStore`. |
| `executor` | Set by the one module that runs runtime operations (`runtimes`): its context to the `Executor`. |

`dispatcher.modules()` gives the registered specs, in the order they were registered. That is
how storage reads `owns_scope` and the vault finds `connector_configs`.

`Dispatcher.register(spec)` refuses a spec that breaks a rule, registers nothing of it, and
says how to fix it:

| Code | When |
|---|---|
| `INVALID_RUNS_IN` | A handler's `runs_in` is not `main` or `runtime`. |
| `INVALID_SAFETY_TIER` | A handler's `safety_tier` is not `S0`, `S1` or `S2`. |
| `HANDLER_MODULE_MISMATCH` | A handler's `module` is not its spec's `name`. |
| `HANDLER_NAME_INVALID` | A handler has no `name`, or it is not `<module>.<operation>` with the operation in lower-case letters, digits and `_`, starting with a letter. |
| `MODULE_EXISTS`, `OPERATION_EXISTS` | A module or an operation of that name is registered already. |
| `MODULE_NAME_RESERVED` | The module is named `session`: that is the caller of what a session runs for itself. |
| `PARAM_NAME_RESERVED` | A param is named `value`, `check` or `from_cli`, which `dispatch` and `context.dispatch` take themselves; or like a global CLI flag (`json`, `tenant`, `environment`, `help`, `version`) without being an option block (a `Config` field). |
| `EXECUTOR_EXISTS` | A second module sets `executor`. |
| `INVALID_CONFIG` | The config given for the module is not its `config_cls`. |

## The Dispatcher

`Dispatcher(tenant, configs, run_store, session_id=None)` runs calls for one tenant: a
`toft.core.tenant.TenantContext`, or anything with its `name`, `environment`, `archived` and
`read_only` (the `Tenant` protocol). It is None only before a tenant is chosen, for the tenant
commands. `session_id` names the session it runs for (a notebook's or a script's token); left
out, the Dispatcher takes an id of its own.
`configs` maps a module's name to its config; a module without one gets its `config_cls()`
defaults. `dispatch(operation, value=None, **params)` runs a call and returns its
`ExecutionResult`. It never raises a `HandlerError`: every failure is in the result.

- **Params first.** It builds `params_cls` from the call before the handler runs, so a bad
  call fails with `INVALID_PARAMS` and the handler never runs.
- **Refused before it runs.** An unknown operation is `UNKNOWN_OPERATION`, with a "Did you
  mean" hint and the module's operations. A `child_only` operation called at the top level is
  `CHILD_ONLY`. Without a tenant, an operation that needs one is `TENANT_REQUIRED`, whose
  hint says how to name one; the Dispatcher does not read the tenant list for it, so a
  damaged list cannot change the refusal. In an archived tenant, an `S1` or
  `S2` operation that needs it is `TENANT_ARCHIVED`, whose hint is `toft tenant unarchive
  NAME`; an `S0` one still runs. Personal read from a tenant session (`read_only`) refuses
  them the same way with `PERSONAL_READ_ONLY`, whose hint says to open a personal session or
  promote. Both refuse a child call too. A refused call is not recorded: nothing ran.
- **Run history.** Every call that runs is recorded through the injected `RunStore`:
  `started` (with the params sanitized: secret fields and bind values redacted), then
  `finished` with the result, or `cancelled` when Ctrl-C stops it. `NullRunStore` records
  nothing; it serves until the runs module keeps run history. A store that fails never fails
  the call: the result gets a `RUN_NOT_RECORDED` warning.
- **Bugs.** An unexpected exception in a handler, or in a params class while the params are
  built, becomes `UNEXPECTED_ERROR`, which names the exception's type only: its message can
  hold a connection string or a bound value. So does an `Outcome` that cannot become a
  result (a status it does not know).
- **Runtime operations.** A `runs_in="runtime"` operation has its params built and its run
  recorded like any call, then goes to the executor instead of to its handler. The one
  module whose spec sets `executor` provides it, built on the first runtime call and closed
  with the Dispatcher. With none, the call is `NO_EXECUTOR`.
- **Session calls.** `session_call(operation, **params)` runs a `child_only` operation for
  the session itself (the `sessions` module's bookkeeping), with the caller `session`.
  Anything else is `NOT_CHILD_ONLY`. A handler reads which session it runs in from
  `self.context.dispatcher.session_id`.
- **Closing.** `close()` closes the executor, then shuts every started handler down, and
  returns what failed (`SHUTDOWN_FAILED`). A closed Dispatcher refuses calls with
  `DISPATCHER_CLOSED`.

## Child dispatch

A handler reaches another module only by dispatching a child operation, never by importing it:
`self.context.dispatch(operation, value=None, **params)`. The child runs on the same
Dispatcher and tenant, as a run of its own whose `parent_run_id` is the calling run. Its
`request.caller` is the calling handler's module; a top-level call has `caller=None`. Only a
child call may set a param marked `internal`.

A failed child raises its error in the parent as a `HandlerError`, whose hint names the
child's run: `(child run 01J...)`. From further down, the note says how many levels down the
call failed and in which run, `(child run 01J...; failed 3 levels down, in run 01K...)`, so it
stays one short note. Pass `check=False` to get the failed result instead. A chain of child
calls deeper than 8 is `DISPATCH_TOO_DEEP`: an operation that calls itself.

`context.dispatch` goes through `dispatcher.dispatch_child(context, operation, value=None,
**params)`, the Dispatcher's entry point for child calls. It takes only a context the
Dispatcher gave a handler or its executor, so no caller can be forged; any other is
`NOT_A_HANDLER_CONTEXT`. Call `context.dispatch`, not `dispatch_child`.

```python
class Welcome(Handler):
    """Welcome someone, through hello.greet."""

    name = "door.welcome"
    module = "door"
    params_cls = GreetParams
    safety_tier = "S0"

    def on_handle(self, request: Request) -> Outcome:
        greeted = self.context.dispatch("hello.greet", name=request.params.name)
        return Outcome(report={"said": greeted.report["greeting"]})


dispatcher = Dispatcher(acme, {}, NullRunStore())
dispatcher.register(MODULE)
dispatcher.register(ModuleSpec("door", ModuleConfig, (Welcome,)))
print(dict(dispatcher.dispatch("door.welcome", name="ada").report))
dispatcher.close()
```

```text
{'said': 'hello, ada'}
```

## Tests

```sh
uv run pytest tests/unit/dispatch
```

A change here is a core change, so it runs every unit test and every plugin's tests (see
`AGENTS.md`, "Tests").
