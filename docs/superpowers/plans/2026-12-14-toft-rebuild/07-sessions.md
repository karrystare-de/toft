# 07: Sessions

**What to build:** A notebook or script opens a session with `toft.init()` and then calls toft
through `toft.<group>` with nothing to pass around; a script can write `with toft.init() as s:`
and have the session closed at the end of the block. Each session keeps one tenant for its
whole life, can change its environment at any time, and gets a token that the new `sessions`
module records. A tenant session can read the personal level but never change it, and a
personal session reaches no tenant.

**Blocked by:** 06 Tenants and the personal level

**Status:** ready-for-agent

**Design:** "Sessions", "Personal, tenant and global", "Levels"

**Port from:** debox foundation plan Task 7, the session part
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/session.py` at 1291f13. `toft.init`, `use` and `current`, the token, the `sessions`
module and the personal rules are new in toft.

## Acceptance criteria

- [ ] `toft.init()` opens a session, makes it the process's current one and returns it;
      `toft.<group>` and the returned `Session` reach the same facades. Calling `toft.<group>`
      before `toft.init()` fails with `NO_SESSION` and the hint `toft.init()`. There is no
      `toft.session()`.
- [ ] `with toft.init() as s:` closes the session at the end of the block, also when the block
      raises: the Dispatcher's handlers are shut down and the session is recorded as closed.
- [ ] The tenant is chosen as in ticket 06. `toft.use(tenant=...)` switches it before the
      session's first call; after that call it is `TENANT_LOCKED` with the hint to restart the
      kernel, and while `TOFT_TENANT` is set any other tenant is `TENANT_LOCKED`.
- [ ] `toft.use(environment="prod")` changes the environment at any time; a name that breaks
      the tenant name rule is `INVALID_NAME`.
- [ ] `toft.init(**module_configs)` takes a typed config per module; a config of the wrong
      class, or for a module that is not registered, is refused with `INVALID_CONFIG` and the
      close name.
- [ ] Every notebook and script session gets a token, its id (a ULID). The `sessions` module
      records it in the tenant's `sessions` catalog with the tenant, the environment, the
      notebook that opened it when the kernel can tell (JupyterLab's or VS Code's variables),
      the process id, when it opened, its last call (updated on each call) and when it expires.
- [ ] `toft.current()` returns the tenant, environment, token, expiry and running jobs (none
      until ticket 30); `sessions.list` shows each open session with its notebook, tenant,
      environment and expiry (`toft sessions list` once ticket 08 lands).
- [ ] From a tenant session, an S0 operation at the personal level runs and an S1 or S2 one is
      refused with `PERSONAL_READ_ONLY` (hint: open a personal session, or promote). How a
      session reaches personal is chosen A/B and recorded in the pull request.
- [ ] A personal session (`toft.init(tenant="personal")`) reaches no tenant: a test dispatches
      every way it can and gets no tenant's row or file.
- [ ] The session README shows the notebook and script examples, the tenant rules and
      `toft.current()`; ticket 07 is `Status: done`, criteria ticked.
