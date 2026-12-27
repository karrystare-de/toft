# 125: Names as you type: SQL words, lake tables, the last columns

**What to build:** Ctrl+Space in a SQL box offers SQL words, the values already named, the
level's lake tables with their columns, and the columns of the last result.

**Blocked by:** 124 SQL over lake tables in the console

**Status:** done

**Design:** "What the screen review settled", "The console"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 34, first
step.

## Acceptance criteria

- [x] Ctrl+Space offers them, and a dot after a table or its alias offers its columns; what is
      typed is matched without marks, in any case.
- [x] It offers words of the engine that is picked, and never offers inside a text or a comment.
- [x] Nothing is asked of a database, and it records no run. With 2,000 tables it answers in
      under a tenth of a second.
- [x] Arrows, Enter, Tab and Esc work as in other editors, also with an input method on.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/src/editor/sql.ts` only colours, and `editor.ts` loads no completion.
- 2026-12-25, from the approved mockup (ticket 112): the list opens after two letters
  or a dot, or with Ctrl+Space; Enter or Tab takes a name. With no names loaded it says so and offers
  "Load the names".
- 2026-12-27, built: no name is marked until Down or Ctrl+Space, so what is typed stays as it was typed
  (measured, in the design). A profile's line says "SQL words, and the names in the text", as both are
  offered; the board had "SQL words only". `SqlEditor` has a place in that line (`names`) for ticket
  126's "Load the names".
