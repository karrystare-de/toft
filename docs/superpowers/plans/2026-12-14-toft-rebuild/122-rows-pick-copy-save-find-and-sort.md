# 122: Rows: pick, copy, save, find and sort

**What to build:** Rows that came can be picked and copied for Excel, saved whole, searched and
sorted.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "What the screen review settled", "The console"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 31, 40.

## Acceptance criteria

- [x] Shift with the arrows, Shift with a click and Ctrl+A pick cells, rows and columns; Ctrl+C
      copies them as Excel reads them, null as empty; a button copies them with the column
      names.
- [x] A text with tabs, line breaks or quotes, a date, a decimal and a formula-like text
      (`=1+1`) arrive in Excel as they are and run nothing. The notice says when Excel would
      round a number of more than 15 digits.
- [x] "Save all rows" opens the download's form with the query, the profile and the format
      filled in; the values are asked for where they are not kept.
- [x] Ctrl+F in the grid finds in the rows that came: how many, next, previous, "in the 400 rows
      that came"; `@name` goes to a column.
- [x] A press on a column's head sorts the rows that came, and says so: smallest first, then
      largest first, then back to the order they came in.
- [x] It works by keyboard alone, and at 5,000 rows of 100 columns each act takes under a tenth
      of a second.
- [x] The same on the Queries screen and on a lake table's rows; copying records no run and no
      row is kept.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `DataGrid.vue` copies one cell and draws the cells in sight only, so the browser's
  own find misses the rest. `db.download` exists.
- 2026-12-26, as built: the clipboard gets a table (HTML, in Office's own words) and the same as text
  with tabs. Tests read what the page puts there, and a headless Edge read that HTML and wrote it anew:
  the formats were still in it. No clipboard was read. **Nobody has pasted it into a real Excel
  yet**: the owner should, once, with a text `=1+1`, a number of 17 digits, a date and a line break.
- 2026-12-26: "Save all rows" of a lake table needed an operation that writes a table to a file.
  There was none, so the dataset plugin has `dataset.download` now. It also takes `sql` over the
  lakes, for ticket 123.
- 2026-12-26: a run's values are in the page's memory with its rows, so the form always has them.
  After a reload there are neither, and the run asks for the values again.
- 2026-12-26: `folded` in `console/src/gridfind.ts` is the one place that says which letters are the
  same. Ticket 117 can put the rule for the whole console there, or point it at its own.
- 2026-12-26, after the reviews: a sample's rows (a dry run's, or those that break a rule) come with
  long texts cut, and nobody has the rest: a copy and the box say how much there is, never "whole".
- 2026-12-26: `tests/cells.json` joins the texts that `console/rows.py` writes to the patterns by which
  the page sorts and copies them. It found that one day past the year 9999 failed a whole batch, and that
  intervals sorted by their letters; both are repaired.
- 2026-12-26: this is made for Edge and Chrome. Firefox drops Office's `x:num` from the clipboard, and a
  number format is no guard, as Excel changes a value such as `1.5` before it formats it.
