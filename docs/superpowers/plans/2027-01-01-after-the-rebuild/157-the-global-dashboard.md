# 157: The Global dashboard

**What to build:** The page that starts a day when more than one level has work, in place of today's comparisons, which become its second tab, Numbers.

**Blocked by:** 152 The mockups of January approved, 156 The menus, Pinned and Recent

**Status:** ready-for-agent

**Design:** "The menus and the Global dashboard" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Global of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] **What needs a look**, worst first, each line a count, a level and a link to the page there that shows just those: failed and not seen, late, Doctor's findings, a backup older than its rule.
- [ ] A card for each level with due today, late, runs going on, captures waiting, last active and size; it leads to that level's Today. Archived ones fold into one line.
- [ ] Captures waiting and the age of the last backup go through `toft.tenants.gate`, and the gate's test names them. No title, name or text of a tenant is on the page or in its answer.
- [ ] **Numbers** has all that screen 34 has now, and its address still leads there.
- [ ] A level that can't be read says so on its card and holds up none of the others; the page is there in under a second with ten levels of 10,000 runs.
- [ ] With one level, and with none, the page says what to do next.
- [ ] A failed run counts until the list of failed runs of its level was open after it failed; where that is kept is not emptied by "Forget recent".
- [ ] A quiet morning says when Doctor looked last and how old the oldest backup is. A level that can't be read makes the week say that free hours may not be free.
- [ ] In the week a tenant's entry is its name and a length, never a title; personal's has its title.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
