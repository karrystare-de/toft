# 96: The global view

**What to build:** The owner sees all their levels side by side on screen 34: each level's facts
and trends, and the global schedule with personal's entries in full and every tenant's entries
as busy-only blocks. Only counts, dates and durations leave a tenant: each module that keeps
records answers a hidden S0 count operation, and the `tenants` module asks each level in turn
and keeps no copy of the answers.

**Blocked by:** 65 The schedule, 95 Promote, 134 Tenants told apart at a glance

**Status:** ready-for-agent

**Design:** "The global view", "Personal, tenant and global", "The schedule (`schedule`
plugin)", "What it is", "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Each module that keeps records has a hidden, child-only S0 operation that returns counts,
      dates and durations only; a top-level call is `CHILD_ONLY`.
- [ ] The `tenants` module asks each level in turn through the `TenantGateway` and keeps no
      copy: no catalog gains a row from the answers.
- [ ] For each tenant and for personal, the view shows when it was created, when it was last
      active, its status (active or archived), the storage it uses, and how many documents,
      tasks, projects, lake tables and runtimes it holds.
- [ ] Screen 32 ("Tenants and settings") shows when each tenant was last active, from the same
      answers.
- [ ] Screen 32 shows what each tenant holds ("Holds"), from the same answers.
- [ ] Each tenant has a colour of its own, the same on screens 32 and 34, as the mockups have it.
- [ ] It shows trends by day or week: runs, failed runs and job time; tasks done, open and
      overdue; documents created and changed; lake size and its growth; hours in meetings and
      in time blocks.
- [ ] The global schedule shows personal's entries in full and each tenant's entries as
      busy-only blocks, with a time and a length and no title or detail.
- [ ] Nothing else leaves a tenant: a test plants a distinctive name in a tenant's document,
      task, schedule entry and lake table, and finds it in no response of the global view.
- [ ] The global level is read-only: it has no knowledge base and no graph, and nothing on the
      screen changes a level. Loading it records no run.
- [ ] Matches the approved mockup (ticket 93).
- [ ] The console's README, the tenants README and this ticket's status are
      updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): the global week shows entries only. A task's
  deadline has no length, so it is not in it; the trends count open and overdue tasks.
- 2026-12-23, from ticket 94: "Last active", "Holds" and the tenants' colours are in screen 32's
  mockup, and no operation had them, so that page came without them. They are this ticket's.
- 2026-12-25, from the screen review: the tenants' colours are made in ticket 134; this one
  shows them on screen 34.
