# 07: Sessions

**What to build:** A notebook or script opens a session with `toft.init()` and then calls toft
through `toft.<group>` with nothing to pass around; a script can write `with toft.init() as s:`
and have the session closed at the end of the block. Each session keeps one tenant for its
whole life, can change its environment at any time, and gets a token that the new `sessions`
module records. A tenant session can read the personal level but never change it, and a
personal session reaches no tenant.

**Blocked by:** 06 Tenants and the personal level

**Status:** done

**Design:** "Sessions", "Personal, tenant and global", "Levels"

**Port from:** debox foundation plan Task 7, the session part
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/session.py` at 1291f13. `toft.init`, `use` and `current`, the token, the `sessions`
module and the personal rules are new in toft.

## Acceptance criteria

- [x] `toft.init()` opens a session, makes it the process's current one and returns it;
      `toft.<group>` and the returned `Session` reach the same facades. Calling `toft.<group>`
      before `toft.init()` fails with `NO_SESSION` and the hint `toft.init()`. There is no
      `toft.session()`.
- [x] `with toft.init() as s:` closes the session at the end of the block, also when the block
      raises: the Dispatcher's handlers are shut down and the session is recorded as closed.
- [x] The tenant is chosen as in ticket 06. `toft.use(tenant=...)` switches it before the
      session's first call; after that call it is `TENANT_LOCKED` with the hint to restart the
      kernel, and while `TOFT_TENANT` is set any other tenant is `TENANT_LOCKED`.
- [x] `toft.use(environment="prod")` changes the environment at any time; a name that breaks
      the tenant name rule is `INVALID_NAME`.
- [x] `toft.init(**module_configs)` takes a typed config per module; a config of the wrong
      class, or for a module that is not registered, is refused with `INVALID_CONFIG` and the
      close name.
- [x] Every notebook and script session gets a token, its id (a ULID). The `sessions` module
      records it in the tenant's `sessions` catalog with the tenant, the environment, the
      notebook that opened it when the kernel can tell (JupyterLab's or VS Code's variables),
      the process id, when it opened, its last call (updated on each call) and when it expires.
- [x] `toft.current()` returns the tenant, environment, token, expiry and running jobs (none
      until ticket 30); `sessions.list` shows each open session with its notebook, tenant,
      environment and expiry (`toft sessions list` once ticket 08 lands).
- [x] From a tenant session, an S0 operation at the personal level runs and an S1 or S2 one is
      refused with `PERSONAL_READ_ONLY` (hint: open a personal session, or promote). How a
      session reaches personal is chosen A/B and recorded in the pull request.
- [x] A personal session (`toft.init(tenant="personal")`) reaches no tenant: a test dispatches
      every way it can and gets no tenant's row or file.
- [x] The session README shows the notebook and script examples, the tenant rules and
      `toft.current()`; ticket 07 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, when it was built: how a tenant session reaches personal, chosen A/B (AGENTS.md,
  "Choosing between approaches").
  - **A: a read-only personal Dispatcher beside the tenant's.** The session holds a second
    Dispatcher on `TenantContext(personal, read_only=True)`, made on first use and reached as
    `s.personal.<group>` (and `toft.personal`). The Dispatcher's `refuse_by_tenant` refuses
    its S1 and S2 operations with `PERSONAL_READ_ONLY`, a child's and a planned call's too.
    Handlers stay as they are: each one sees one level.
  - **B: one Dispatcher, the level per call.** Handlers get a second, read-only context of
    personal, and a call names its level (`level="personal"`, or the `personal:` prefix);
    the Dispatcher refuses S1 and S2 at personal, and each handler opens personal's catalogs
    itself for the calls that name it.
  - Compared: *fit with the rules*: A keeps "one Dispatcher bound to one tenant" and needs
    no handler to know two levels; B makes every handler carry and choose between two. *Safety*:
    under A a handler bound to personal cannot reach the tenant's catalogs and the tenant's
    handlers cannot reach personal's, and the refusal is made once, before the call runs;
    under B both levels sit in every handler's context and read-only holds only where each
    handler gets it right. *Simplicity and testability*: A is one flag on `TenantContext`,
    one refusal and a second Dispatcher (about 30 lines), tested once at the Dispatcher; B
    touches every module.
    *Cost to change later*: A leaves resolving `personal:` names to the modules that keep
    them (artifacts, docs), which read personal through the session's reader or the console's
    personal session; B would have to be undone handler by handler. **Chose A**, the design's
    own example. No spike was needed: B's cost shows in its shape.
  - A's runs go to the tenant session's run store, never personal's, so nothing a tenant
    session typed reaches personal's history; a test holds it with a fake run store.
- 2026-12-17, calls made while building:
  - `toft.session` (`src/toft/session.py`, a root) holds `Session`, `init`, `use`, `current`
    and a minimal `Facade` (methods return the `ExecutionResult`, a failure raises its
    error); ticket 08 gives the facades real signatures, `Rows` and `Item`. The `toft`
    module's class resolves `toft.<group>` to the current session's group ahead of a package
    of the same name (`toft.sessions` is the facade, not the package), and hides
    `toft.session` with an AttributeError naming `toft.init()`. `NO_SESSION` is also an
    `AttributeError`, so `hasattr` and Tab completion stay quiet. A command group named like
    toft's own or a session's own (`use`, `current`, `personal`, `core`, ...) is
    `FACADE_NAME_CLASH` (INTERNAL), as debox refused one that hid a session attribute.
  - `Dispatcher` gains `session_id` (the token; an id of its own when not given) and
    `session_call` (caller `session`, child-only operations only, else `NOT_CHILD_ONLY`), as
    debox had them; ticket 04 had left both to ticket 11, which can now use them.
    `TenantContext` and the `Tenant` protocol gain `read_only`.
  - The session records itself at `toft.init()` (`sessions.open`), on each call
    (`sessions.touch`, before the call) and when it closes (`sessions.close`). These are
    hidden, child-only, `SESSION_ONLY` and S0 (only the session's own record changes, so an
    archived tenant's sessions record themselves; ticket 11's temp operations made the same
    call). They write, but the design's S0 covers "the steps a read needs", and every call,
    a read too, needs its session recorded. They refuse a read-only context themselves
    (`PERSONAL_READ_ONLY`): the session never runs them on its personal reader, and the
    read-only catalog would refuse them anyway, but this way the error says why and
    personal's catalog is never opened. A failed touch never fails the call: the result
    gets a `SESSION_NOT_RECORDED` warning.
  - "The first call" is any call through the session, a read of personal included; the
    session's own bookkeeping does not count. `toft.use(tenant=...)` before it closes the
    session in the old tenant and opens one in the new, with a new token, so no token links
    two tenants' catalogs. `toft.init()` again closes the current session. Once a current
    session made a call, the process keeps that tenant for good: `toft.init()` or `use()` in
    another is `TENANT_LOCKED`, also after the session closed (the same reason as `use`: the
    data stays in memory). Sessions opened as `Session(...)` (the console's) are never
    current, so their calls do not fix the process's tenant, but they open only in it once
    it is fixed.
  - Changing the environment starts the session's handlers again (a new Dispatcher, the same
    token), so a handler never keeps what it opened for the old environment.
  - A config of the wrong class is refused by the Dispatcher's existing `INVALID_CONFIG`;
    the session adds the one for a module that is not registered, with the close name.
    `toft.init(tenant=...)` names the tenant, so the `tenant` module's config can't be passed.
  - Read-only is enforced in the catalogs too, not only by tier: every path of a read-only
    context is a `ReadOnlyPath`, and a `Catalog` at one, however it is made, opens the file
    with SQLite's `mode=ro` (a URI that also reaches a UNC path) and `query_only`, and never
    makes, migrates or switches it to WAL (`CATALOG_READ_ONLY`, `CATALOG_MISSING`,
    `CATALOG_OUTDATED`). So an S0 read leaves personal's catalog byte for byte the same
    (SQLite may leave `-wal`/`-shm` files beside a WAL file). Files are ticket 10's.
    `PERSONAL_READ_ONLY` also applies to operations that need no tenant. `sessions.list`
    reads an existing catalog only, so reading makes no file.
  - A call keeps its Dispatcher: one the session leaves (an environment change, a close) is
    closed when its last running call ends, so no handler shuts down under a call. A call
    after `close()` is `SESSION_CLOSED`.
  - While a session is open `toft.sessions` is the facade, so a facade gives an imported
    submodule of its package (`import toft.sessions.catalog as m` works). pytest's
    `monkeypatch.setattr("toft.sessions....")` string form does not; the README says to pass
    the module.
  - No `atexit` close: a session left open stays `open` until it expires (`expired` in
    `sessions.list`), so ticket 29 can resume it after the kernel restarts.
  - Expiry is 12 hours after the last call (or the opening), a constant in
    `toft.sessions.catalog` (`IDLE`): the design fixes it, and no one asked for a setting.
  - The notebook: VS Code's `__vsc_ipynb_file__` in the kernel's namespace, else
    JupyterLab's `JPY_SESSION_NAME`; `None` for a script.
  - The root `conftest.py` closes the current session and clears the process's tenant
    after every test.
- 2026-12-17, for later tickets:
  - 08: a CLI command's session has no token and must not be recorded: give `Session` a way
    to open without `sessions.open`/`touch`/`close` (debox's `record=False`). Replace the
    minimal facade; keep `toft.<group>` resolving groups ahead of packages. Leave out of
    the facades the groups a session can never run (`tenant`: TENANT_COMMAND_IN_TENANT).
    `toft.use()` has no way back to no environment; decide whether it needs one.
  - 09: `sessions.open`, `touch` and `close` run on every call: mark them unrecorded
    (`recorded = False`), as ticket 11's temp operations. A run from `s.personal` lands in the
    tenant's history; a `level` field may be worth adding.
  - 11: the sweep at open and close goes through `session_call`; it must not count as the
    session's first call. The personal reader shares the session's `session_id`: its temp
    scopes should live in the tenant's temp, never personal's.
  - 13, 51 and others: an S0 read at personal opens personal's catalogs; open only an
    existing catalog on a read (as `sessions.list` does), so a tenant session leaves
    personal's folders as they were.
  - 15: `notebook.start` sets `TOFT_TENANT` (already `TENANT_LOCKED` for any other tenant);
    the notebook-folder rule (`TENANT_MISMATCH`) is yours. A kernel started for an
    environment needs a variable that names it (`TOFT_ENVIRONMENT`?), which `toft.init()`
    does not read yet.
  - 29: `toft.init(token)` and `"@last"`, `sessions.finish`, `SESSION_EXPIRED`, and a status
    for finished sessions (the `status` column has no CHECK, so a new status needs no
    migration). `sessions.touch` today revives an expired open session; decide whether a call
    after expiry is refused.
- 2026-12-17, fixes from the standards and spec reviews (and the builder's own reviewer):
  - Isolation: read-only travels with the paths (`ReadOnlyPath`), so a handler that builds
    its catalog from personal's `root` cannot write it; `Session(...)` honours the process's
    tenant (`TENANT_LOCKED`); the read-only URI reaches a UNC path; only a plain
    `SQLITE_READONLY` is `CATALOG_READ_ONLY` (its extended codes come from reads and stay
    `CATALOG_UNAVAILABLE`); the read-of-personal test pins the folder listing. An S0 handler
    can still write a file into personal: ticket 10's Comments take it, with the probe.
  - Glossary: "environment" names only toft's environment ("process variables", "a variable
    the kernel sets"); `personal_read_only`'s hint says what is promoted instead of "item";
    "check" is gone from the code and these Comments; `toft`'s docstring says "workbench".
  - Standards: one `create` fixture for every unit test (`tests/unit/conftest.py`), one
    `Tenant` fake in test_catalog.py; `SESSION_ONLY`'s hint gives `toft.sessions.list()`
    (ticket 08's Comments: switch it to the CLI form); no private state is reached from
    another class or module (`_Process` holds the current session and the process's tenant,
    `reset_process()` is the documented test reset, `Personal` is given its call, sessions
    expose `groups`, `context` and `token`); the reserved names have one source
    (`toft.CORE_PACKAGES`, `toft.ROOTS`, `toft.RESERVED`; the architecture checker reads the
    first two from `src/toft/__init__.py`, and a session's own names come from `dir(Session)`);
    no duplicates (`Choice` validates a tenant and an environment once, `init()` resolves
    once, `Dispatcher._parent_run`, `toft.dispatch.failed_result`); names (`_Facades`, not a
    level; `_call(..., personal=True)`; `warning`; `_record_open`; `Opening`; the session
    keeps only `expires_at`; `Path` types); the dispatch README's long line is wrapped.
