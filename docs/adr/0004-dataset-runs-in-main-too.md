---
status: accepted
---

# Dataset reads and writes lake tables in main too

Main is the owner's data workspace, and reading and saving lake tables is what happens there
most. So the dataset plugin runs in two places. In main, it reads lake tables into Arrow,
writes Arrow back to them, runs one sandboxed SELECT over them (`fetch_*(sql=...)`),
checks a written table's contract, and opens a table's Delta log to say what it holds
(`show`, `history`), and does nothing else that opens a Delta table or runs DuckDB. In a runtime, it is a step in a job, such as an Oracle read whose rows a dataset
write puts into a lake. Linking a source to a lake always needs a runtime.

This means deltalake (about 160 MB) and duckdb are installed in main, against the earlier rule
that main never installs a driver. Only dataset's code may import them, so main cannot touch a
Delta table or run DuckDB except through dataset. The other choices were a worker start for every read and save from a
notebook (slow for the most common action) or moving the notebook into a runtime (which would
need every driver and credential in one place). The cost is that the same operations run in
two places and are tested in both.

*Amended 2026-12-22:* the SQL fetch joined main's reads, and duckdb joined deltalake in
main's `main` extra, as ticket 32's criteria asked ("Main's extra and the plugin's feature
need DuckDB 2 or later"): a query is a lake read, so it runs where its call runs.

*Amended 2026-12-22 (ticket 34):* the contract check joined main's work. A table with a
contract has its rules checked before each write commits, and a write runs where its call
runs, so a write from a notebook runs DuckDB in main for them. Sending just that write to a
runtime was the other choice: it would make saving to a guarded table slow, and give one
operation two places to run. The check uses the sandbox the SQL fetch uses, on a connection
of its own; a rule's own SQL sees the table and its relationship targets only. A write to a
table with no contract still opens no DuckDB. `stats`, `check` and `reconcile`, which read
whole tables because someone asked for just that, still run in a runtime.

*Amended 2026-12-25:* the hint of a refused rule names the table's columns, so main opens the
table's Delta log for it, as `show` does: while it plans a `check`, and as a contract is set. A rule
that is not refused opens nothing.

*Amended 2026-12-26 (ticket 122):* `dataset.download` joined main's reads. It reads what a fetch
reads, a table or one sandboxed SELECT, and its rows go to a Parquet or CSV file in a scope as they
come. It is the same decision: the owner asked for the rows, and they are read where the call runs.
Starting a runtime was the other choice: that takes longer than the read of most tables, and the file
would come from the same code. Unlike `fetch_all`, it holds one batch at a time, so a large table takes
main's time and not its memory. `stats`, `check` and `reconcile` still run in a runtime: they read a
whole table to compute, and give no rows.
