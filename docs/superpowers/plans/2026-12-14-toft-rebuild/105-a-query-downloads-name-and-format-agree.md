# 105: A query download's name and format agree

**What to build:** `toft db download erp --sql "..." --to-scope out --to-name orders.csv` never
writes Parquet into a file named `orders.csv`. Today it does and says nothing, because `format`
is `parquet` unless it is given. `files.write` refuses such a name; db follows the same rule.

**Blocked by:** 71 db: `fetch_*` and `download`

**Status:** ready-for-agent

**Design:** "db (`toft-db`)", "files (`toft-files`)" (`files.write`: "an extension naming another
format is `INVALID_PARAMS` with the right name"), "Writing files (`FileTarget`)"

**Port from:** Nothing: a fault in what ticket 71 built.

## Acceptance criteria

- [ ] A `to_name` whose ending names another format than `format` is `INVALID_PARAMS` before any
      query runs. The hint gives both ways out: `--format csv`, or the name `orders.parquet`. A
      dry run says the same.
- [ ] An ending that no format claims, and a name with none, are kept as today.
- [ ] `files.write` and `db.download` use one shared piece for the rule, not a second copy.
- [ ] A name with fields (`orders_{date}.csv`) is judged by its ending too, and DDL
      (`--objects`, `.sql`) works as before.
- [ ] The db README, the help text and this ticket's status are updated (`Status: done`,
      criteria ticked).

## Comments

- 2026-12-22, seen while confirming ticket 104: `to_name="alive.csv"` gave a file that starts
  with `PAR1`.
