# 94: Tenant settings and the Tenants screen

**What to build:** Each tenant has settings kept as records in `TenantCatalog`, changed only
through operations (`toft tenant settings`), never a settings file. The first setting is the
promote word list: the employer's company names, system names, hosts and codes that promote
scans for. The console's Tenants and settings screen (screen 32) manages tenants and their
word lists.

**Blocked by:** 46 The console, with Runs and jobs, 93 Mockups: vault, promote, tenants and
settings, global

**Status:** ready-for-agent

**Design:** "Tenants", "`TOFT_HOME`", "Promote", "Personal, tenant and global", "The global
view", "Screens", "Console QoL"

**Port from:** Nothing: new in toft. Tenants as debox built them are debox
`src/debox/tenants/` at 1291f13, ported by ticket 06.

## Acceptance criteria

- [ ] `toft tenant settings NAME` shows a tenant's settings (with `--json`), and setting its
      promote word list there replaces the list; the settings are records in `TenantCatalog`,
      and no settings file is read or written.
- [ ] An unknown tenant is `TENANT_NOT_FOUND` with close names, and a missing name is asked
      for in a terminal; names complete in the shell.
- [ ] The word list never leaves its tenant: a test sets a distinctive word and finds it in no
      response of the global view and in no other tenant's or personal's session.
- [ ] Screen 32 lists every tenant and personal with display name, status, and created and
      archived dates, and creates, archives (after a confirm) and unarchives tenants;
      personal shows no archive action, and archiving it from the CLI is refused.
- [ ] Screen 32 edits a tenant's word list as a recorded dispatch, with a notice and Undo;
      loading the screen records no run.
- [ ] Screen 32 says that the global schedule always shows tenants as busy-only, and offers no
      setting to change it.
- [ ] Matches the approved mockup (ticket 93).
- [ ] The tenants README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): a tenant's word list can be read only in that
  tenant's own session; from personal and Global the page gives how many words it has, and at Global
  it is read-only. Archiving says how many runs are still going, and that the tenant's secrets stay
  in the OS keyring: archive its profiles in the vault first when they are done with for good.
- 2026-12-23: tenant commands leave no run today, as they belong to no tenant's history. "As a
  recorded dispatch" is this ticket's to settle: say in which level's history each one stands.
