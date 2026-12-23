# 93: Mockups: vault, promote, tenants and settings, global

**What to build:** Clickable mockups of the four safety and global screens that have none
yet, reviewed and approved by the owner before their build tickets start: 30 Vault, 31
Promote, 32 Tenants and settings, and 34 Global schedule and metrics. They are throwaway (the
console is built in Vue), but they are the reference for the layout and content of these
screens, and the design text wins where the two differ.

**Blocked by:** None (can start immediately)

**Status:** done

**Design:** "Screens", "Security", "Console QoL", "Personal, tenant and global", "Promote",
"The global view", "Tenants", "Copy without showing", "Vault and connectors (module `vault`,
main)"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 30 Vault lists the level's profiles with their name, platform, environment tag,
      classification, settings and whether a secret is set, never a value; it adds, edits,
      archives and tests a profile, and has a copy button that copies a secret without showing
      it.
- [x] Screen 31 Promote picks what to promote (documents and designs, saved queries, saved
      pipelines, presets, a project's tracked source files), shows the dry run's list and
      every finding (what, the line, what matched), lets the owner edit the copy or drop it,
      and offers Confirm only once no finding is open.
- [x] Screen 32 Tenants and settings lists every tenant and personal with display name,
      status, created and archived dates; it creates, archives and unarchives tenants
      (personal can't be archived), edits each tenant's promote word list, and says the global
      schedule always shows tenants as busy-only.
- [x] Screen 34 shows each level side by side: its facts (created, last active, status,
      storage used, how many documents, tasks, projects, lake tables and runtimes), its trends
      by day or week (runs, failed runs and job time; tasks done, open and overdue; documents
      created and changed; lake size and growth; hours in meetings and time blocks), and the
      global schedule with personal's entries in full and each tenant's as busy-only blocks.
- [x] The global screen shows metadata only: no artifact name, title or content from a tenant.
- [x] All four use the console's shared layout and navigation and its shared parts (record
      table, run form, calendar, diff viewer), as the existing mockups for screens 1–5, 9–13
      and 16–18 do, with the level switcher (global included).
- [x] They show the console's QoL: Ctrl+K, quick capture, Undo notices, confirms before
      archiving, keyboard hints on buttons, and empty states that say what to do next.
- [x] No screen shows a secret.
- [x] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [x] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, the owner approved all four screens as shown:
  https://claude.ai/artifact/6cw5oE4dju9n3nWRV5Urnh (version `1798018421-eb02`; private to the
  owner). One page per screen: `Main` is 30 Vault, `Promote` 31, `Tenants` 32 and `Global` 34.
- **Approved with them:**
  - Testing a production profile from the console asks first, then makes its one call in a session
    of its own, opened in production. The rest of the console stays where it is.
  - Archiving a profile deletes its secret, as `vault.archive` does, so its notice has no Undo.
    Archived profiles are listed.
  - A secret is typed into a field that shows nothing, with the words "typed, hidden" beside it.
  - A tenant's word list can be read only in that tenant. Elsewhere the page gives how many words
    it has. At Global the Tenants page is read-only.
  - An archived tenant can still be promoted from.
  - The scan looks for the tenant's own name too, whatever its list says. Words match in any case,
    and inside longer words.
  - A copy whose name personal has already is refused until it is given another.
  - What a promoted query or pipeline names (a profile, a table, another saved thing) is not copied
    with it: the page says so.
- **Where the design is silent, and the mockups had to choose:** a credential that was found is
  covered in promote's editor and never sent to the page (95); an archived tenant's secrets stay
  in the OS keyring, and the archive dialog says so (94); a task's deadline has no length, so it is
  not in the global week (96); what `field` is in `vault.copy` (97).
- **What these screens need that no operation gave when they were drawn,** by the ticket that
  builds it: each profile's last test and settings in the list, archived profiles, and what names a
  profile (97); word lists and how many words each has (94); the scan and its findings (95); all
  counts and trends (96); schedule entries (65). `tenant.promote` and `tenant.settings` are the
  designer's names: the real operations win.
