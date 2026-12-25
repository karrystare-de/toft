# 134: Tenants told apart at a glance

**What to build:** Each tenant has a colour and a number of its own, so a note or a run does not
go to the wrong employer.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Personal, tenant and global", "The global view"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 61, 66.

## Acceptance criteria

- [ ] Each tenant gets a colour of a fixed set as it is made, no two alike until the set is used
      up; the owner can change it on the Tenants screen and with `toft tenant`.
- [ ] It is on the tenant's dot, its name in the switcher, a line under the header and the tab's
      icon; the tenant's name always stands beside it. Personal and Global keep theirs.
- [ ] A tenant keeps the number it got, so Alt+2 is the same one next year; a new one takes the
      next free number.
- [ ] Archived tenants stand under "More" and are still found with Ctrl+K.
- [ ] The colours keep their contrast, and differ for eyes that see red and green alike.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `LevelDot.vue` knows Personal or not; `TopBar.vue` gives a key by place, and
  `core/tenant.py` sorts by name. Ticket 96 shows the same colours on screen 34.
