# 116: Ctrl+K looks into SQL, tasks and columns, and does things

**What to build:** Ctrl+K finds a saved query by its SQL, a task by its description and a table
by a column, and it starts the plain acts: New task, New note, today's log, what this page can
do.

**Blocked by:** 115 Go to a screen by keyboard, and open the thing itself, 117 One rule for
finding words, with or without marks

**Status:** ready-for-agent

**Design:** "Console QoL", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 21, 22.

## Acceptance criteria

- [ ] What is typed is looked for in saved SQL, tasks' descriptions and lake columns too; each
      hit shows the line it was found in, and personal's are marked.
- [ ] About ten acts in plain words (New task, New document, New query, Today's log, Back up now
      and so on) open the screens' own forms; "new" shows them.
- [ ] A group "On this page" has the acts of the page the owner is on, from the same
      registrations as F1.
- [ ] The last line is always "New note" with what was typed as its title.
- [ ] Nothing found offers the closest names. The answer comes as fast as it did: it is measured
      on a level with 5,000 artifacts, 500 queries and 2,000 tasks.
- [ ] Searching records no run, and no word that was typed is in an address or in a log.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/screens/search.py` `_both` asks `artifacts.search` and `docs.search`
  only; `query.search` indexes the SQL already. Tasks' descriptions are searched nowhere.
