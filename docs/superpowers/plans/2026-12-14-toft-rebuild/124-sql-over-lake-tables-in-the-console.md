# 124: SQL over lake tables in the console

**What to build:** The Scratch page asks the level's lake tables in SQL, and the rows of an
older version can be read.

**Blocked by:** 123 The Scratch page

**Status:** ready-for-agent

**Design:** "Dataset", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 32.

## Acceptance criteria

- [ ] "The lakes" stands among the profiles of the Scratch page; tables are named as
      `LAKE.TABLE` and answer in the same grid.
- [ ] "Query it" on a table's page opens the Scratch page with a first statement, without losing
      what is there.
- [ ] "Read these rows" on an older version shows its rows, and the statement says which version
      it reads.
- [ ] A failed rule on a table offers the statement that finds the rows that break it.
- [ ] It runs in main, holds no more memory than a fetch does, can be cancelled, and never
      changes a table.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `dataset.fetch_many(sql=)` runs in main already; `RowsTab.vue` reads 50 rows
  without a filter; `HistoryTab.vue` sends an older version to a notebook.
- 2026-12-25, from the approved mockup (ticket 112): "Save as query" is grey on the
  lakes and says why. A saved query runs on a profile; one that runs on lake tables would be a new
  kind of query (owner: not now).
- 2026-12-26, from ticket 123: "The lakes" is a choice on the Scratch page already, over
  `dataset.fetch_many(sql=)`, in the same grid, with "Save as query" grey. A statement goes to the end
  of the box by `put` and `place` of `console/src/screens/queries/puts.ts`; the page takes none from an
  address yet.
