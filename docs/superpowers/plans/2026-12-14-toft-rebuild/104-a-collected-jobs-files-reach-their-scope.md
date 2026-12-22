# 104: A collected job's files reach their scope

**What to build:** A download (or any job that writes files) whose kernel is killed ends as it
would have: the session that finishes the job puts its files into their scope. Today the job
runs to its end, and then its files are refused and swept away.

**Blocked by:** 30 Jobs outlive their kernel

**Status:** done

**Design:** "Sessions" (Jobs outlive the kernel that started them), "Temp scopes"

**Port from:** Nothing: a fault in what tickets 11, 12 and 30 built.

## Acceptance criteria

- [x] A test with a real worker first shows the fault: a session starts a job that defers a
      `storage.write_file` of a file it staged, its process is killed while the job runs, and
      the next session's collect gives the run `partial`, `NOT_STAGED`, and no file.
- [x] The session that takes a job's end (`take_end`, once) also takes over the job's temp
      scope, through storage and only for the runtimes module: the file lands where the call
      said, the run is `success`, and its report lists the file as a live job's does.
- [x] A scope is taken over only from a session that is gone, and only for a job that ended:
      a live session's scope, a scope made for another module, and a second session that
      collects at the same time are refused, each with a test.
- [x] It holds for every operation that stages files in a job (`db.download`,
      `httpapi.download`, `transfer.download`, `files.*`), for `storage.write_files` (a staged
      folder), and for a job of personal's.
- [x] `if_exists` still decides at that moment: a file made in the meantime is refused, kept
      or replaced as the call said.
- [x] After the collect the job's temp scope is gone, with nothing left for a sweep; a collect
      that dies half way leaves what the next session can finish or sweep, and no file twice.
- [x] The design ("Temp scopes" says a session uses its own scopes only), the storage and
      runtimes READMEs, and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-22, from ticket 75's review, confirmed on main 98df82c with `db.download` of a slow
  SQLite query: left alone, `alive.csv` is written; with the kernel killed after 4 s, the run
  is `partial` with `NOT_STAGED` ("`staged` is not a file inside a temp scope of this
  session") and the scope has no file. The refusal is `in_temp` in
  `src/toft/storage/writing.py` (`row.session_id != session`): the collecting session has its
  own id, and nothing hands the job's scope over. `collect` is in `src/toft/runtimes/jobs.py`.
- 2026-12-23, the flaky `test_two_sessions_sweeping_at_once_remove_everything_once` (CI run
  51128200740, Windows, part 6: `('success 1 0', '')`), fixed here in a commit of its own. The
  warning was `TEMP_NOT_REMOVED`: "the leftover temp/scopes/<id> was not removed (TEMP_BUSY)".
  A row's temp scope is discarded under its gone session's lock, so by one sweep only; what no
  row owns was removed under no lock, so two sweeps emptied one folder at once. On Windows
  each holds the folder it empties against a swap, so the other's `rmdir` of it is refused
  (error 32: TEMP_BUSY), or its path no longer resolves (PATH_OUTSIDE_SCOPE). Now one sweep at
  a time removes what no row owns, holding `temp/leftovers.lock`; another leaves it to that
  one and says nothing of it. The other option, to look again after a refusal, depends on how
  long the first takes, so it was not taken. Two sweepers over 5 leftovers, 60 rounds: 17
  rounds warned before, none after (nor three sweepers over 6, 100 rounds). The CI test, 100
  rounds with 4 busy processes, passes before and after (its race never came up here), so
  `test_a_sweep_leaves_alone_what_another_one_is_removing` makes the moment itself: it failed
  with that very warning before. The CI test's sweepers now print each warning they give.
- 2026-12-23, the fault first seen in a test with a real worker (echo's new `echo.stage`, its
  kernel a process killed half way): `('partial', ['NOT_STAGED'])`, 3 runs of 3. Now
  `runtimes.collect` runs `storage.temp_take_over` before it takes the job's end. That order,
  since until the end is taken every sweep keeps the scope as a running job's, and from then
  on it is an open session's: at no moment can a sweep take it. The other order (the end, then
  the scope) leaves a moment when the scope is a gone session's and no running job's.
- 2026-12-23, when another open session has the scope, or its lock can't be taken, the collect
  leaves the job for the next try. A scope no try can take (gone, or not the runtimes
  module's) stops nothing: the run ends with what is wrong.
- 2026-12-23, a session that dies after it took the end, half way through the files, leaves
  those not yet moved unmoved: the next sweep removes them with the scope. Applying them later
  would need a record of what was applied, so that no file is written twice. As before this
  ticket, its run then stays `running` in the catalog and shows as `interrupted`.
- 2026-12-23, who stages files in a job today: `db.download`, `httpapi.download` and
  `transfer.download`, each with a test (`test_left_job.py`). The `files` plugin's
  `write`, `pack` and `unpack` stage in main, with no job, so nothing of theirs is collected.
  No operation defers `storage.write_files` from a job yet: `echo.stage` with `folder` stands
  in for one. Run history keeps no `files` of any run, so the report that lists them is
  `runtimes.collect`'s own (`collected[].files`).
- 2026-12-23, the scripts that showed the fault, run again on a real runtime (`db.download` of a
  slow SQLite query, its kernel killed after 4 s): both runs are `success`, `alive.csv` and
  `killed.csv` are in the scope, and `temp/scopes/` and `temp/sessions/` are empty after.
