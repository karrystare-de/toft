---
status: accepted
---

# The owner's work stays local, in storage and SQLite catalogs, never in git

Everything the owner creates (documents, tasks, catalogs, saved queries, data) lives under
`TOFT_HOME` in storage scopes and SQLite catalogs. None of it is committed or pushed with
toft's source. This keeps the source repository pure: a fresh checkout holds no state and
nothing personal or employer-owned can leak into it. Working fully local is enough for now.
The cost is no remote history or sync of the owner's work; backups cover that instead. A
project's own git is the project's business and is not affected.
