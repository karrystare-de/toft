# 06: Tenants and the personal level

**What to build:** The owner creates a tenant for each employer, lists, shows, archives and
unarchives them, and toft lays out each tenant's private folders under `TOFT_HOME`. Creating
the first tenant also creates `personal`, the owner's own level: it is kept like a tenant, its
name is reserved, and it is never archived. When no tenant is named, toft picks the only
employer tenant, never counting personal.

**Blocked by:** 03 Contracts and catalogs, 04 The Dispatcher and the handler lifecycle

**Status:** ready-for-agent

**Design:** "Personal, tenant and global", "Tenants", "`TOFT_HOME`", "Sessions"

**Port from:** debox foundation plan Task 5
(`git show c2b9c7d:docs/superpowers/plans/2026-12-06-foundation.md`); debox
`src/debox/core/tenant.py`, `src/debox/core/paths.py` and `src/debox/tenants/` at 1291f13. The
personal level is new in toft.

## Acceptance criteria

- [ ] `tenant.create(name="acme")`, which runs without a tenant context, makes
      `TOFT_HOME/tenants/acme/` with `catalogs/`, `files/` and `temp/` at mode 0700, and a row
      in `tenants.sqlite` (mode 0600) with name, display_name, status `active` and created_at.
- [ ] On a home with no tenant, the first `tenant.create` also makes `personal` the same way;
      `tenant.create(name="personal")` is refused with `TENANT_NAME_RESERVED`, and
      `tenant.archive(name="personal")` is refused with a hint that personal is never archived.
- [ ] A name that does not match `^[a-z0-9][a-z0-9_-]{0,99}$`, or is a Windows reserved name,
      is refused with `INVALID_NAME` and the rule in the hint; an existing name is
      `TENANT_EXISTS`, whose hint offers `toft tenant show NAME` or another name.
- [ ] `tenant.list` lists every tenant with its status, personal marked as the personal level,
      and which one is current; `tenant.show(name)` shows one; an unknown name is
      `TENANT_NOT_FOUND` with a close-name hint.
- [ ] `tenant.archive` sets the status to `archived` with archived_at and `tenant.unarchive`
      sets it back; repeating either reports `already` and changes nothing. The context of an
      archived tenant says `archived`, so the Dispatcher refuses its S1 and S2 operations.
- [ ] Without a named tenant, toft takes `TOFT_TENANT`, then the single employer tenant
      (personal is not counted). With two or more and none named it is `TENANT_REQUIRED`, whose
      hint lists the names; with none it is `TENANT_REQUIRED` with the hint
      `toft tenant create NAME`. Asking for a tenant other than a set `TOFT_TENANT` is
      `TENANT_LOCKED`.
- [ ] `TenantContext(name, root, environment, archived)` is frozen and gives
      `catalog_path(module)`, `files_root` and `temp`; environment names follow the tenant name
      rule (`INVALID_NAME`).
- [ ] A path under another tenant's folder is refused with `OTHER_TENANT_PATH`, decided by file
      identity, not spelling (`TENANTS/Acme` on a case-insensitive volume counts), except
      personal's folder, which a tenant may read.
- [ ] A test opens tenant A and tenant B side by side and finds nothing of A (no row, no file)
      reachable through B.
- [ ] The tenants README explains tenants, the personal level and how to create the first
      tenant; ticket 06 is `Status: done`, criteria ticked.

## Comments

- 2026-12-17, from ticket 04's review: the Dispatcher has no `needs_tenant` yet. This ticket
  adds `Handler.needs_tenant: ClassVar[bool] = True`, False only for the tenant commands,
  which run on `Dispatcher(None, ...)`. The preflight then refuses an operation that needs a
  tenant on a Dispatcher without one with `TENANT_REQUIRED` (the hint lists the names, or
  says `toft tenant create NAME`), after the unknown-operation check, so nothing is recorded.
  As in debox (`runtime/dispatcher.py`, `_preflight`), `TENANT_ARCHIVED` applies only to an
  operation that needs a tenant. `TenantContext` must satisfy `toft.dispatch.Tenant` (name,
  environment, archived).
