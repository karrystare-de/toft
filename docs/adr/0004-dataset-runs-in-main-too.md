---
status: accepted
---

# Dataset reads and writes lake tables in main too

Main is the owner's data workspace, and reading and saving lake tables is what happens there
most. So the dataset plugin runs in two places. In main, it reads lake tables into Arrow,
writes Arrow back to them and runs one sandboxed SELECT over them (`fetch_*(sql=...)`), and
does nothing else. In a runtime, it is a step in a job, such as
an Oracle read whose rows a dataset write puts into a lake. Linking a source to a lake always
needs a runtime.

This means deltalake (about 160 MB) and duckdb are installed in main, against the earlier rule
that main never installs a driver. Only dataset's code may import them, so main cannot touch a
Delta table or run DuckDB except through dataset. The other choices were a worker start for every read and save from a
notebook (slow for the most common action) or moving the notebook into a runtime (which would
need every driver and credential in one place). The cost is that the same operations run in
two places and are tested in both.

*Amended 2026-12-22:* the SQL fetch joined main's reads, and duckdb joined deltalake in
main's `main` extra, as ticket 32's criteria asked ("Main's extra and the plugin's feature
need DuckDB 2 or later"): a query is a lake read, so it runs where its call runs.
