# 116: Ctrl+K looks into SQL, tasks and columns, and does things

**What to build:** Ctrl+K finds a saved query by its SQL, a task by its description and a table
by a column, and it starts the plain acts: New task, New note, today's log, what this page can
do.

**Blocked by:** 115 Go to a screen by keyboard, and open the thing itself, 117 One rule for
finding words, with or without marks

**Status:** done

**Design:** "Console QoL", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 21, 22.

## Acceptance criteria

- [x] What is typed is looked for in saved SQL, tasks' descriptions and lake columns too; each
      hit shows the line it was found in, and personal's are marked.
- [x] About ten acts in plain words (New task, New document, New query, Today's log, Back up now
      and so on) open the screens' own forms; "new" shows them.
- [x] A group "On this page" has the acts of the page the owner is on, from the same
      registrations as F1.
- [x] The last line is always "New note" with what was typed as its title.
- [x] Nothing found offers the closest names. The answer comes as fast as it did: it is measured
      on a level with 5,000 artifacts, 500 queries and 2,000 tasks.
- [x] Searching records no run, and no word that was typed is in an address or in a log.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/screens/search.py` `_both` asks `artifacts.search` and `docs.search`
  only; `query.search` indexes the SQL already. Tasks' descriptions are searched nowhere.
- 2026-12-26: built in PR #200. The calls are in the design under "What Ctrl+K looks into, and what it does".
- 2026-12-26, how a table is found by a column: A, a copy of the columns in dataset's catalog, which a table
  written by another program leaves behind; B, read from the tables and kept in the console's memory. B is
  taken: 300 tables take 4.4 s once after a start, while the box is open and says how far it is, and a look for
  what changed takes a millisecond a table.
- 2026-12-26, how a task is found by its description: A, a search index with a step of the catalog; B, the
  descriptions are read. B is taken: 25 to 60 ms for 2,000 tasks, about 0.7 s for 20,000, and 2 s for a word with
  its marks that nearly all of them have. No catalog has a step.
- 2026-12-26, measured in Edge on a level with 5,000 artifacts, 500 queries, 2,000 tasks and 300 tables: from the
  last letter to the names 157 and 175 ms before, 153 and 160 ms after (the middle of 24 texts, twice). The rest is
  asked after that, and only of a text that stands.
- 2026-12-26, with ticket 59 merged: the note goes to quick capture (`takeNote`), and nothing of it to the form of
  a new document any more.
