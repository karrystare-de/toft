# 142: Start here, on an empty level

**What to build:** On the first day at a new employer, one card says what is still missing and
opens each form.

**Blocked by:** 60 Today, 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Capture, the inbox and the day", "Personal,
tenant and global"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 58.

## Acceptance criteria

- [ ] Today of an empty level has a card "Start here": a profile, a lake, what to bring along
      from personal, the first backup; each line opens its form and is ticked by what is there,
      not by a click.
- [ ] "New tenant" opens Today of the new tenant with this card, and "Three things to do first"
      on the tenant's page is gone.
- [ ] It goes when all is done or when it is dismissed, and can be shown again from the Tenants
      screen.
- [ ] The page a console without a tenant opens on has a "New tenant" button instead of a
      command.
- [ ] What a line needs in a terminal says the whole command, with this tenant's name.
- [ ] Matches the approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `OpeningPage.vue` tells to type `toft tenant create`, though screen 32 has the
  form. Ticket 98 copies personal's things one by one.
- 2026-12-25, from the approved mockup (ticket 112, board `StartHere`): the card shows in tenants
  only, not in Personal. A line that is there shows what is there and opens its screen. "What you bring
  from Personal" can't tick itself when nothing is wanted: Dismiss ends the card then.
