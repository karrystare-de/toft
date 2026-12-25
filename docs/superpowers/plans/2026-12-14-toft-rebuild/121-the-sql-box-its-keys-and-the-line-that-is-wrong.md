# 121: The SQL box: its keys, and the line that is wrong

**What to build:** The SQL box behaves as a SQL editor does, and a refused statement says which
line and word it is about.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "One set of keys", "What the screen review settled", "db (`toft-db`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 13, 33.

## Acceptance criteria

- [x] Ctrl+/ comments lines in and out, Enter keeps the indent, brackets and quotes close, and
      one key goes to the rows and one back. Ctrl+Enter runs the words that are picked, else the
      statement at the cursor; semicolons inside texts and comments part nothing.
- [x] The keys stand under the box and in F1.
- [x] A refused statement of Oracle, PostgreSQL, SQLite and of lake tables says the line and the
      word ("line 14: REGIN") from the position the driver gives, never from its message, and
      the box marks the word.
- [x] The position is right with bind names, with tabs, with Vietnamese letters before it, and
      when only a part of the text was run.
- [x] The commonest codes have a sentence in plain words (no such column, no such table, a
      missing bracket); the driver's own message is kept nowhere.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `editor.ts` has one keymap for prose and SQL. `plugins/db/src/toft_db/errors.py`
  turns ORA-00904 into DB_FAILED, "the call failed"; no engine reads the driver's offset.
- 2026-12-25, built:
  - **The keys.** The keys of the box stand under it, on every page that has one, and F6 only where
    the page runs what is in it. F1's sheet is ticket 113's: the page's keys know those the box takes
    itself (`useTakenKey` in `console/src/keys.ts`), with what each does, for that sheet to list.
  - **One place cuts a text into statements:** the page (`console/src/editor/statements.ts`), with a
    table of cases for each engine. It splits words as `toft.core.sql_text` does: 1,600 random texts,
    split by the server, hold it to that. What may run is still the server's to say.
  - **A block is one statement,** so that no half of one runs: on Oracle from `BEGIN`, `DECLARE` or
    `CREATE FUNCTION` to a line that holds only `/`, as in SQL*Plus; on PostgreSQL `BEGIN ATOMIC`; on
    SQLite `CREATE TRIGGER`.
  - **The place of each engine.** Oracle gives bytes of UTF-8 and PostgreSQL letters, in what was
    sent. Python's SQLite gives none, and DuckDB gives one only for a text it cannot read. For those
    two the *name* that is wrong is read from the message and looked for in the text; where it stands
    at several places, the engine is asked about each, and when none is surely the one no line is
    said. No other word of a message is used, and none is kept.
  - **The word is said** when it is a sign, a bind or a name without quotes. A string, a number and a
    name in quotes may be a value, so they are marked and not said.
  - **Lines in run history** are those of the SQL that was sent. The page shows the box's own.
  - **For ticket 123:** `SqlEditor` with `runs`, and `useToRun` (`screens/queries/torun.ts`): what is
    sent, what it is called, why it can't run, and the box's line of a refusal. `useKey('F6')` is in
    the box; it emits `toRows`.
