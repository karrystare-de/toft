# 104: A collected job's files reach their scope

**What to build:** A download (or any job that writes files) whose kernel is killed ends as it
would have: the session that finishes the job puts its files into their scope. Today the job
runs to its end, and then its files are refused and swept away.

**Blocked by:** 30 Jobs outlive their kernel

**Status:** ready-for-agent

**Design:** "Sessions" (Jobs outlive the kernel that started them), "Temp scopes"

**Port from:** Nothing: a fault in what tickets 11, 12 and 30 built.

## Acceptance criteria

- [ ] A test with a real worker first shows the fault: a session starts a job that defers a
      `storage.write_file` of a file it staged, its process is killed while the job runs, and
      the next session's collect gives the run `partial`, `NOT_STAGED`, and no file.
- [ ] The session that takes a job's end (`take_end`, once) also takes over the job's temp
      scope, through storage and only for the runtimes module: the file lands where the call
      said, the run is `success`, and its report lists the file as a live job's does.
- [ ] A scope is taken over only from a session that is gone, and only for a job that ended:
      a live session's scope, a scope made for another module, and a second session that
      collects at the same time are refused, each with a test.
- [ ] It holds for every operation that stages files in a job (`db.download`,
      `httpapi.download`, `transfer.download`, `files.*`), for `storage.write_files` (a staged
      folder), and for a job of personal's.
- [ ] `if_exists` still decides at that moment: a file made in the meantime is refused, kept
      or replaced as the call said.
- [ ] After the collect the job's temp scope is gone, with nothing left for a sweep; a collect
      that dies half way leaves what the next session can finish or sweep, and no file twice.
- [ ] The design ("Temp scopes" says a session uses its own scopes only), the storage and
      runtimes READMEs, and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 75's review, confirmed on main 98df82c with `db.download` of a slow
  SQLite query: left alone, `alive.csv` is written; with the kernel killed after 4 s, the run
  is `partial` with `NOT_STAGED` ("`staged` is not a file inside a temp scope of this
  session") and the scope has no file. The refusal is `in_temp` in
  `src/toft/storage/writing.py` (`row.session_id != session`): the collecting session has its
  own id, and nothing hands the job's scope over. `collect` is in `src/toft/runtimes/jobs.py`.
