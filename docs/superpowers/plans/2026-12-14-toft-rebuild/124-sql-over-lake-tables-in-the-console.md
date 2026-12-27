# 124: SQL over lake tables in the console

**What to build:** The Scratch page asks the level's lake tables in SQL, and the rows of an
older version can be read.

**Blocked by:** 123 The Scratch page

**Status:** done

**Design:** "Dataset", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 32.

## Acceptance criteria

- [x] "The lakes" stands among the profiles of the Scratch page; tables are named as
      `LAKE.TABLE` and answer in the same grid.
- [x] "Query it" on a table's page opens the Scratch page with a first statement, without losing
      what is there.
- [x] "Read these rows" on an older version shows its rows, and the statement says which version
      it reads.
- [x] A failed rule on a table offers the statement that finds the rows that break it.
- [x] It runs in main, holds no more memory than a fetch does, can be cancelled, and never
      changes a table.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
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
- 2026-12-27: built in PR #194. The calls are in the design under "SQL", "The Scratch page" and "The Lakes
  screen". An older version is `sales."orders@3"`, a part of the table's name; "Query it" and "Query them"
  put a statement and never run it, "Read these rows" does. The statement for a broken rule is the
  check's own query (`toft.core.rules.statement`), written when it is asked for.
- 2026-12-27, found on the way and mended: `dataset.contract` took NaN and the infinities as accepted values,
  and then each check of that table failed with `NOT_JSON`, as a job's call is JSON; its writes went on and
  were tested by them. A new contract is refused with one, and says to write it as a text (`'NaN'`). One that
  was kept before means what it meant.
- 2026-12-27, for ticket 125: older versions are offered as `LAKE."TABLE@N"`; `dataset.history` says which can
  still be read (`readable`); `console/src/screens/lakes/statement.ts` knows which names need quotes, and
  which table no statement reads (`whyNoSql`: its lake is archived). A query's report says what it read
  (`read`), also while its cursor is open.
- 2026-12-27, from both reviews: Cancel stops a query over the lakes (`toft.core.interrupts.stopped_by`), as it
  only said so before; a refused write's count stands beside that of the table's own rows; a table of an
  archived lake has no statement, and says why.
