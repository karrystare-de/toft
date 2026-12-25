# 122: Rows: pick, copy, save, find and sort

**What to build:** Rows that came can be picked and copied for Excel, saved whole, searched and
sorted.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "What the screen review settled", "The console"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 31, 40.

## Acceptance criteria

- [ ] Shift with the arrows, Shift with a click and Ctrl+A pick cells, rows and columns; Ctrl+C
      copies them as Excel reads them, null as empty; a button copies them with the column
      names.
- [ ] A text with tabs, line breaks or quotes, a date, a decimal and a formula-like text
      (`=1+1`) arrive in Excel as they are and run nothing. The notice says when Excel would
      round a number of more than 15 digits.
- [ ] "Save all rows" opens the download's form with the query, the profile and the format
      filled in; the values are asked for where they are not kept.
- [ ] Ctrl+F in the grid finds in the rows that came: how many, next, previous, "in the 400 rows
      that came"; `@name` goes to a column.
- [ ] A press on a column's head sorts the rows that came, and says so: smallest first, then
      largest first, then back to the order they came in.
- [ ] It works by keyboard alone, and at 5,000 rows of 100 columns each act takes under a tenth
      of a second.
- [ ] The same on the Queries screen and on a lake table's rows; copying records no run and no
      row is kept.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `DataGrid.vue` copies one cell and draws the cells in sight only, so the browser's
  own find misses the rest. `db.download` exists.
