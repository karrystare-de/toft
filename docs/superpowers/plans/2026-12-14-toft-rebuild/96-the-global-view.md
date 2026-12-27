# 96: The global view

**What to build:** The owner sees all their levels side by side on screen 34: each level's facts
and trends, and the global schedule with personal's entries in full and every tenant's entries
as busy-only blocks. Only counts, dates and durations leave a tenant: each module that keeps
records answers a hidden S0 count operation, and the `tenants` module asks each level in turn
and keeps no copy of the answers.

**Blocked by:** 65 The schedule, 95 Promote, 134 Tenants told apart at a glance

**Status:** done

**Design:** "The global view", "Personal, tenant and global", "The schedule (`schedule`
plugin)", "What it is", "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Each module that keeps records has a hidden, child-only S0 operation that returns counts,
      dates and durations only; a top-level call is `CHILD_ONLY`.
- [x] The `tenants` module asks each level in turn through the `TenantGateway` and keeps no
      copy: no catalog gains a row from the answers.
- [x] For each tenant and for personal, the view shows when it was created, when it was last
      active, its status (active or archived), the storage it uses, and how many documents,
      tasks, projects, lake tables and runtimes it holds.
- [x] Screen 32 ("Tenants and settings") shows when each tenant was last active, from the same
      answers.
- [x] Screen 32 shows what each tenant holds ("Holds"), from the same answers.
- [x] Each tenant has a colour of its own, the same on screens 32 and 34, as the mockups have it.
- [x] It shows trends by day or week: runs, failed runs and job time; tasks done, open and
      overdue; documents created and changed; lake size and its growth; hours in meetings and
      in time blocks.
- [x] The global schedule shows personal's entries in full and each tenant's entries as
      busy-only blocks, with a time and a length and no title or detail.
- [x] Nothing else leaves a tenant: a test plants a distinctive name in a tenant's document,
      task, schedule entry and lake table, and finds it in no response of the global view.
- [x] The global level is read-only: it has no knowledge base and no graph, and nothing on the
      screen changes a level. Loading it records no run.
- [x] Matches the approved mockup (ticket 93).
- [x] The console's README, the tenants README and this ticket's status are
      updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): the global week shows entries only. A task's
  deadline has no length, so it is not in it; the trends count open and overdue tasks.
- 2026-12-23, from ticket 94: "Last active", "Holds" and the tenants' colours are in screen 32's
  mockup, and no operation had them, so that page came without them. They are this ticket's.
- 2026-12-25, from the screen review: the tenants' colours are made in ticket 134; this one
  shows them on screen 34.
- 2026-12-26, built, with these calls:
  - The answers come from two commands: `toft tenant overview` (facts and trends) and `toft tenant week`
    (when the owner is busy). One gate in the tenants module (`toft.tenants.gate`) lets only numbers,
    moments, days and a short list of codes out of a tenant.
  - An archived tenant is in the facts and the trends, and not in the week.
  - A tenant's entry tells its time and its length, not whether it is a meeting or a time block. It has
    its tenant's colour at its edge, on the mockup's grey.
  - What the files take comes after the rest, one level at a time, as it reads every folder.
  - What was open and late in a week gone by is worked out from what the tasks say now: toft keeps
    no history of them. The screens say late, never overdue (the glossary, since ticket 60), and count as
    late what Today does: no task that waits for somebody.
  - An entry that takes no time (`free`, since ticket 65) is in no hour, as a deadline is in none: a
    tenant's is not told at all, and personal's shows in the week and overlaps with nothing.
