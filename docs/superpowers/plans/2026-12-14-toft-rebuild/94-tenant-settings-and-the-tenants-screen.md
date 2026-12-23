# 94: Tenant settings and the Tenants screen

**What to build:** Each tenant has settings kept as records in `TenantCatalog`, changed only
through operations (`toft tenant settings`), never a settings file. The first setting is the
promote word list: the employer's company names, system names, hosts and codes that promote
scans for. The console's Tenants and settings screen (screen 32) manages tenants and their
word lists.

**Blocked by:** 46 The console, with Runs and jobs, 93 Mockups: vault, promote, tenants and
settings, global

**Status:** done

**Design:** "Tenants", "`TOFT_HOME`", "Promote", "Personal, tenant and global", "The global
view", "Screens", "Console QoL"

**Port from:** Nothing: new in toft. Tenants as debox built them are debox
`src/debox/tenants/` at 1291f13, ported by ticket 06.

## Acceptance criteria

- [x] `toft tenant settings NAME` shows a tenant's settings (with `--json`), and setting its
      promote word list there replaces the list; the settings are records in `TenantCatalog`,
      and no settings file is read or written.
- [x] An unknown tenant is `TENANT_NOT_FOUND` with close names, and a missing name is asked
      for in a terminal; names complete in the shell.
- [x] The word list never leaves its tenant: a test sets a distinctive word and finds it in no
      response of the global view and in no other tenant's or personal's session.
- [x] Screen 32 lists every tenant and personal with display name, status, and created and
      archived dates, and creates, archives (after a confirm) and unarchives tenants;
      personal shows no archive action, and archiving it from the CLI is refused.
- [x] Screen 32 edits a tenant's word list as a recorded dispatch, with a notice and Undo;
      loading the screen records no run.
- [x] Screen 32 says that the global schedule always shows tenants as busy-only, and offers no
      setting to change it.
- [x] Matches the approved mockup (ticket 93).
- [x] The tenants README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): a tenant's word list can be read only in that
  tenant's own session; from personal and Global the page gives how many words it has, and at Global
  it is read-only. Archiving says how many runs are still going, and that the tenant's secrets stay
  in the OS keyring: archive its profiles in the vault first when they are done with for good.
- 2026-12-23: tenant commands leave no run today, as they belong to no tenant's history. "As a
  recorded dispatch" is this ticket's to settle: say in which level's history each one stands.
- 2026-12-23, built:
  - **Where a tenant command stands:** in the history of the tenant it names, reads too, as if that
    tenant's own session had made it. `tenant.create` is a tenant's first run. `tenant.list`, a
    refused create, and a tenant that is not there or is not the one `TOFT_TENANT` names leave no
    run. Personal's own stand in personal's. An archived tenant's history takes its archive and unarchive.
  - **The operations:** `tenant.settings` shows, `tenant.set_promote_words` replaces the list, and
    `tenant.undo_settings` puts back what the last change replaced, within an hour. They run without
    a tenant and in the tenant's own session; the console uses the second, so only that level's
    address answers with a word.
  - **For ticket 95:** the words are in `toft.tenants.settings`, cleaned, each once, and
    `toft.tenants.words.word_key` is what two are compared by. Reading them changes nothing, also in
    an archived tenant. `tenant.settings` gives each setting's last change under its name
    (`changes`), and an undo finds the setting by the run, so a second setting needs no new shape.
  - **For ticket 96:** `word_count` is in `tenant.list` and `tenant.show`. "Last active", what a
    tenant holds and a colour for each tenant are in the mockup, and in no operation: the page leaves
    them out, and ticket 96 has a criterion for each.
  - An older toft can't open a home that this one opened: `CATALOG_TOO_NEW`.
- 2026-12-23, from the reviews: **a job that has ended in an archived tenant waits.** To finish it
  there lost what it made. Its run and its temp scope stay as they are until the tenant is brought
  back, and archiving says how many runs go on and how many jobs wait (`RUNS_GO_ON`, `JOBS_WAIT`).
  **A read erases nothing:** what Undo kept is in no answer after its hour, and the next change of
  the tenant list erases it from the disk.
- 2026-12-24, with the document page (ticket 111): the console looks up a level's status at each
  request, so a session from before an archive is asked nothing more. Text typed and not saved as the
  tenant is archived waits on its page, or in the console when the page was closed.
