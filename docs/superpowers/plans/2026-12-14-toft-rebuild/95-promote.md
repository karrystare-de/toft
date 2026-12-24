# 95: Promote

**What to build:** The owner copies something they wrote in a tenant (a document or design, a
saved query, a saved pipeline, a preset, or a project's tracked source files) up to personal,
after a scan for the employer's details. Promote is a dry run by default, listing what would
be copied and every finding; the copy needs `confirm=True`, happens only when no finding is
open, and leaves no trace of the tenant. The `tenants` module owns it through a
`TenantGateway`, and screen 31 is its console page.

**Blocked by:** 13 Artifacts, 37 The connected project template, 51 Documents, 68 Re-run and
presets, 72 The query plugin, 82 Pipeline: the catalog, 94 Tenant settings
and the Tenants screen

**Status:** done

**Design:** "Promote", "Personal, tenant and global", "Tenants", "Tests", "Screens", "Console
QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Only what the owner wrote qualifies: documents (designs included), saved queries, saved
      pipelines, presets and a project's tracked source files. Promoting a lake table, a file
      in a scope, a project's `inputs/` or `outputs/`, or a run is refused, with a hint naming
      what qualifies.
- [x] The scan reads the text of everything to be promoted for the tenant's word list,
      credentials (key and token shapes, `password=`, connection strings), email addresses, IP
      addresses and hostnames; each finding names what it is in, the line and what matched,
      and a credential finding names its kind, never the value.
- [x] `promote(items)` is a dry run by default, in a terminal and in the console: it lists
      what would be copied and every finding, and copies nothing.
- [x] With `confirm=True` it copies only when no finding is open; while one is, nothing is
      copied and the hint says to edit the copy or drop it.
- [x] The copy is made through personal's own operations, with new ids, no link to a tenant
      artifact and no tenant name: a test searches personal's catalogs, files and run history
      afterwards for the tenant's name and ids, and finds none.
- [x] A project's tracked source files reach personal without their git history, as a fresh
      repository with one commit.
- [x] The tenant's run history records the promote; personal's records only that the copies
      were created.
- [x] The session gives the `tenants` module a `TenantGateway` that dispatches one operation
      in another level's session, recorded in both; any other module that uses it is refused
      with `GATEWAY_OWNED`, and the gateway reads no catalog itself.
- [x] A credential planted in a document is found by the scan and appears in no result, run
      or log.
- [x] Screen 31 picks what to promote, shows the dry run's list and findings, edits a copy or
      drops it and scans again, and offers Confirm only once no finding is open; loading the
      screen records no run.
- [x] Matches the approved mockup (ticket 93).
- [x] The tenants README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): the scan looks for the tenant's own name
  (its name and its display name) as well as its word list, in any case and inside longer words; a
  name that personal has already is refused until the copy is given another; what a promoted query
  or pipeline names is not copied, and the dry run warns of each; a credential that was found is
  covered in the editor, and its text never reaches the page.
- 2026-12-23: an archived tenant can still be promoted from. Nothing else may change in one, and
  the promote is recorded in its history: say how that fits `TENANT_ARCHIVED`.
- 2026-12-24, from building it: what the ticket left open is settled in the design, "Promote" (the
  copy is made of the text that call scanned; one copy after the other, the first that fails stops
  the rest; an archived tenant; two histories; tasks and links stay). `TenantGateway` reaches
  personal alone from a tenant: ticket 96 widens it for the global view.
- 2026-12-24, with pipeline sources (ticket 103): the profile, scope, lookup and saved query that a
  source names are told like the rest, and its SQL, address and params are scanned. A saved query
  that comes along is copied before the pipeline that runs it.
- 2026-12-24, decided by the owner: a tenant whose name is a common word (`work`, `data`) makes a
  finding of every word that holds it, and nothing lets a finding pass. There is no mark "this one
  is fine": Promote stays strict.
