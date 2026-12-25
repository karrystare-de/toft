# 133: A narrow window: the menu as a drawer, heads that stay

**What to build:** toft fits beside VS Code: under 1,000 px the menu is a drawer, and a long
table keeps its filters and its head in sight.

**Blocked by:** 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "Console QoL", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 60, 64.

## Acceptance criteria

- [ ] Under 1,000 px the menu is a drawer with a button and a key; it closes after a click and
      gives the focus to the page. The same key folds it at any width, and that is remembered.
- [ ] The page's head and content are the first thing seen after each click.
- [ ] The filters and the head of a table stay under the header while its rows scroll, also in a
      table that scrolls sideways.
- [ ] At 700, 860, 1024 and 1440 px no page scrolls sideways, and the level switcher fits.
- [ ] Matches the approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `style.css` puts the menu above the page under 1,000 px. `.scroll { overflow-x:
  auto }` and `table { overflow: clip }` stand in the way of a head that stays; only the row
  grid has one.
- 2026-12-25, from the approved mockup (ticket 112, board `Narrow`): the key is Ctrl+\
  (owner), which works inside a text too. Under 1,000 px the level switcher is one button with a list,
  and the filters stand behind one button, "Filters". Where the page itself has under 800 px, the
  environment stands beside "Runs in", so that no column is lost. Two pages do not fit beside each
  other under 1,000 px: the second opens in a tab.
