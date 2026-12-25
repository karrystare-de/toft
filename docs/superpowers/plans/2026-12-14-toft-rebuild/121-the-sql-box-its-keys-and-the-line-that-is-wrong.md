# 121: The SQL box: its keys, and the line that is wrong

**What to build:** The SQL box behaves as a SQL editor does, and a refused statement says which
line and word it is about.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "One set of keys", "What the screen review settled", "db (`toft-db`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 13, 33.

## Acceptance criteria

- [ ] Ctrl+/ comments lines in and out, Enter keeps the indent, brackets and quotes close, and
      one key goes to the rows and one back. Ctrl+Enter runs the words that are picked, else the
      statement at the cursor; semicolons inside texts and comments part nothing.
- [ ] The keys stand under the box and in F1.
- [ ] A refused statement of Oracle, PostgreSQL, SQLite and of lake tables says the line and the
      word ("line 14: REGIN") from the position the driver gives, never from its message, and
      the box marks the word.
- [ ] The position is right with bind names, with tabs, with Vietnamese letters before it, and
      when only a part of the text was run.
- [ ] The commonest codes have a sentence in plain words (no such column, no such table, a
      missing bracket); the driver's own message is kept nowhere.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `editor.ts` has one keymap for prose and SQL. `plugins/db/src/toft_db/errors.py`
  turns ORA-00904 into DB_FAILED, "the call failed"; no engine reads the driver's offset.
