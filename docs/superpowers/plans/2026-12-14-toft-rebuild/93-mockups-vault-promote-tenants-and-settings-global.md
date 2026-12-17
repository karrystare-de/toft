# 93: Mockups: vault, promote, tenants and settings, global

**What to build:** Clickable mockups of the four safety and global screens that have none
yet, reviewed and approved by the owner before their build tickets start: 30 Vault, 31
Promote, 32 Tenants and settings, and 34 Global schedule and metrics. They are throwaway (the
console is built in Vue), but they are the reference for the layout and content of these
screens, and the design text wins where the two differ.

**Blocked by:** None (can start immediately)

**Status:** ready-for-human

**Design:** "Screens", "Security", "Console QoL", "Personal, tenant and global", "Promote",
"The global view", "Tenants", "Copy without showing", "Vault and connectors (module `vault`,
main)"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 30 Vault lists the level's profiles with their name, platform, environment tag,
      classification, settings and whether a secret is set, never a value; it adds, edits,
      archives and tests a profile, and has a copy button that copies a secret without showing
      it.
- [ ] Screen 31 Promote picks what to promote (documents and designs, saved queries, saved
      pipelines, presets, a project's tracked source files), shows the dry run's list and
      every finding (what, the line, what matched), lets the owner edit the copy or drop it,
      and offers Confirm only once no finding is open.
- [ ] Screen 32 Tenants and settings lists every tenant and personal with display name,
      status, created and archived dates; it creates, archives and unarchives tenants
      (personal can't be archived), edits each tenant's promote word list, and says the global
      schedule always shows tenants as busy-only.
- [ ] Screen 34 shows each level side by side: its facts (created, last active, status,
      storage used, how many documents, tasks, projects, lake tables and runtimes), its trends
      by day or week (runs, failed runs and job time; tasks done, open and overdue; documents
      created and changed; lake size and growth; hours in meetings and time blocks), and the
      global schedule with personal's entries in full and each tenant's as busy-only blocks.
- [ ] The global screen shows metadata only: no artifact name, title or content from a tenant.
- [ ] All four use the console's shared layout and navigation and its shared parts (record
      table, run form, calendar, diff viewer), as the existing mockups for screens 1–5, 9–13
      and 16–18 do, with the level switcher (global included).
- [ ] They show the console's QoL: Ctrl+K, quick capture, Undo notices, confirms before
      archiving, keyboard hints on buttons, and empty states that say what to do next.
- [ ] No screen shows a secret.
- [ ] The owner approves each screen; any difference from the design text found in review is
      recorded, and the design is fixed where it is the one that is wrong.
- [ ] The mockup link is recorded under a `## Comments` heading in this ticket, and this
      ticket's status is updated (`Status: done`, criteria ticked).
