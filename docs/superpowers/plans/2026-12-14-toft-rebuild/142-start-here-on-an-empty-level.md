# 142: Start here, on an empty level

**What to build:** On the first day at a new employer, one card says what is still missing and
opens each form.

**Blocked by:** 60 Today, 112 Mockups: what the screen review adds

**Status:** done

**Design:** "What the screen review settled", "Capture, the inbox and the day", "Personal,
tenant and global"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 58.

## Acceptance criteria

- [x] Today of an empty level has a card "Start here": a profile, a lake, what to bring along
      from personal, the first backup; each line opens its form and is ticked by what is there,
      not by a click.
- [x] "New tenant" opens Today of the new tenant with this card, and "Three things to do first"
      on the tenant's page is gone.
- [x] It goes when all is done or when it is dismissed, and can be shown again from the Tenants
      screen.
- [x] The page a console without a tenant opens on has a "New tenant" button instead of a
      command.
- [x] What a line needs in a terminal says the whole command, with this tenant's name.
- [x] Matches the approved mockup (ticket 112).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `OpeningPage.vue` tells to type `toft tenant create`, though screen 32 has the
  form. Ticket 98 copies personal's things one by one.
- 2026-12-25, from the approved mockup (ticket 112, board `StartHere`): the card shows in tenants
  only, not in Personal. A line that is there shows what is there and opens its screen. "What you bring
  from Personal" can't tick itself when nothing is wanted: Dismiss ends the card then.
- 2026-12-27: built in PR #231. The calls are in the design under "What the screen review settled" and "Today", and
  the table of what makes a line done in `plugins/day/README.md`. What shows each criterion:
  1. The part `start` of `day.show` (`plugins/day/tests/test_start.py`: each line by what is there, and "not known"
     when that can't be read) and its card (`console/tests/start.test.ts`).
  2. `console/tests/tenants.test.ts`, "a new tenant"; the three steps and `?new=yes` are gone.
  3. `console/tests/start.test.ts` and `tests/unit/console/test_today_screen.py`: dismissed, undone, shown again.
  4. `console/tests/nolevel.test.ts`: at every address, with the command beside the button.
  5. `test_an_empty_tenant_lacks_all_four_and_each_says_its_whole_command`.
  6. The differences from the board are listed in the PR, each with its reason.
- 2026-12-27, for tickets that add a line to the card: it is an entry of `LINES` in `plugins/day/src/toft_day/start.py`
  and of `OF` in `console/src/screens/today/StartCard.vue`. A read that fails must raise or warn: the line then says
  "Not known". What is there and not ready yet says so in `Found.lacks`.
- 2026-12-27: whether the card was dismissed is kept as how a screen was left (`artifacts.keep_screen`, screen `today`),
  so it is no run and goes with a backup.
- 2026-12-27, from the two reviews: a line says of what it ticks what that lacks, and ticks no lake without its
  folder and no backup that lost a part, is dated later than now or is older than the tenant. The card shows
  while something is missing, not for what can't be told. Its commands ask for the names they need. Only a
  backup's secrets are encrypted, which the board had otherwise: the owner's choice of that day is to keep it so,
  and the pages, the README and the design say it.
