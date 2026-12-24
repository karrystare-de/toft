# 110: A kill while a job starts leaves nothing behind

**What to build:** When main is killed in the moment it starts a job's worker, no process stays on
the machine and no temp scope stays taken. Today, on Windows, the worker can stay suspended for
good: it was made suspended, so that it could be put in its job object before it ran any code, and
main died before it resumed it. It runs nothing, ends never, and holds its temp scope
(`TEMP_BUSY`) until someone ends it in the Task Manager.

**Blocked by:** 104 A collected job's files reach their scope

**Status:** done

**Design:** "Sessions" (Jobs outlive the kernel that started them), "Temp scopes"

**Port from:** Nothing: a fault in what ticket 30 built (`src/toft/storage/procs.py`).

## Acceptance criteria

- [x] A test first shows the fault without waiting on luck: a process of its own starts a worker and
      dies at each step between its creation and its first line of code, and what is left on the
      machine is listed after each.
- [x] After a kill at any of those steps no process is left, or the next session's sweep ends it.
      It ends only a process that is certainly a worker toft started: never by its pid alone.
- [x] The run that was starting ends `interrupted`, and its temp scope is gone after the next sweep.
- [x] A worker that did start still outlives main, and one that serves a cursor still ends with
      it: `tests/` for both stay as they are.
- [x] The same look at POSIX, where nothing is suspended: a worker whose main died before it sent
      the job ends by itself.
- [x] Looked at in the same place: a notebook that resumes its session after a restart lists the
      jobs that still run, as the sessions README's "Finishing" says ("takes them over, so it lists
      them"). A test holds that for a worker with a real process, or the README is put right.
- [x] The design, the storage and sessions READMEs, and this ticket's status are updated
      (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, found while other tickets were reviewed: 2 of 20 kills of a CLI call that was
  starting its worker left it suspended, and its temp scope answered `TEMP_BUSY` until it was ended
  by hand. In `RuntimeProcess.__init__` the process is made with `CREATE_SUSPENDED`, then
  `_join_job`, then `_resume`: a `BaseException` between them ends it, a kill does not.
- An option to look at first: a job object that kills on close, joined at creation
  (`PROC_THREAD_ATTRIBUTE_JOB_LIST`), and made to outlive main only once the worker runs. The
  process is then never outside a job object, and Windows ends it with main.
- 2026-12-23, built. The worker is born in its job object (the option above), never suspended. A
  job's worker is given its own handle to that object right after it was made, and outlives main
  from then on; until then, and for a cursor always, Windows ends it with main. From there to the
  ticket, and on POSIX from the fork, a worker that reads the end of its stdin exits by itself.
  So no sweep ends a process, and none can end another program's. A job that never began ends
  `interrupted` (the file `unsent` in its temp scope tells it from a lost one).
- What was seen: main killed at each of the 70 steps from the worker's creation to its resume left
  a process at every one before (a script). At none now: a test in `test_procs.py` kills main at
  each step of a start, a job's and a cursor's, on Windows, Linux and macOS.
- Whole sessions, killed at sampled steps from the worker's creation to the end of the call, then
  the next session opened (a script, on Windows): a job at 142 steps, a job with a secret at 84, a
  cursor at 57, and a job at 40 with the next session opened at once. No process and no temp scope
  was left at any. The run ended `interrupted`; from the whole ticket on, the job ended as any
  other does (`success`, collected; `JOB_ENDED_WITH_MAIN` for one with a secret). A worker took
  up to 6 s to end by itself, on a machine whose processors were all busy.
- A resumed notebook did not list the jobs that still ran, though the README said so. It does now:
  the new session takes them over as it records itself.
- Speed, as "`procs.start` in main, from its call to its return": 59 to 83 ms before and 3.5 to
  4.6 ms now (medians of 50 starts, old and new code by turns on one machine; about 190 and 5 ms
  on the same machine under load). The old start looked through every thread on the machine to
  find the one to resume, so it cost more the more ran. It is not what a call takes: the worker's
  first output came after 135 to 181 ms before, 76 to 101 ms now.
- What a job's worker leaves running ends with it on Windows, also when main is gone; before, it
  ran on then, and ended with the call only while main lived. Nothing toft or its plugins start
  is concerned: uv, git, a project's tests, VS Code and other editors are started by main. A
  handler of someone's own that opens a program from a worker sees it close as the call ends, as
  it did before whenever main lived. A cursor's worker ends with main and a job's outlives it as
  before; their tests are unchanged.
- A limit, older than this ticket: main runs in a job object that lets nothing break away (some
  schedulers and service hosts), and its Python is a venv's. Windows then says nothing as the job
  is started, so `JOB_ENDS_WITH_MAIN` is not said, and the job ends with that object. A venv's
  `python.exe` is a launcher that runs the real Python in a job object of its own, which lets its
  children break away; that is the one Windows asks. To see it, take the test
  `test_a_job_started_where_no_breakaway_is_allowed_says_it_ends_with_main` and start its main with
  `sys.executable` in place of the base interpreter: main says `0` for "ends with main", and the
  job is gone with it all the same. Asking a second process whether it is in any job object does
  not tell the two apart where main's object allows breakaway but sits in another. In the runtimes
  README; a ticket of its own if it matters to anyone.
- 2026-12-23, after the review. A run that never ended is told by its process's start time too, not
  by its pid alone: a command killed mid-call showed as `running` again, for good, once Windows gave
  its pid to another program (twice in 29 kills). Run history has a new column for it
  (`process_started`, schema version 5); a run from before is told by its pid, as it was. The list
  of 10,000 runs, old and new code by turns on a busy machine (medians of 15, two rounds): the first
  50 took 10 to 13 ms before and 13 to 32 ms now, 1000 with every column 85 to 122 ms and 88 to 115.
  With 2000 runs left `running`, `--status interrupted` took 309 to 327 ms and takes 160 to 193, the
  counts 217 to 236 ms and 96 to 110. The file is 9% larger.
- On macOS a process's start is read from `ps` in UTC now, not in local time: the end of summer
  time, or a journey, would make each run and job that still runs look gone. A process that is
  gone is told without `ps`, so a long history stays quick to list.
- Also from the review: a job begins though a virus scanner holds its new `unsent` for a moment (it
  was `JOB_NOT_BEGUN` at once; it is tried again for up to 2 s now, as a catalog's move is).
- A job's run shows `interrupted` for the moment between its worker's end and main's own record of
  it (seen while main was suspended). Left as it is: main's record puts it right.
- Found, not mended here: an operation that runs in a runtime can't read personal from a tenant's
  session. `s.personal.dispatch("echo.say", text="hi")` in a session of `acme` ends
  `CATALOG_READ_ONLY` or `PATH_READ_ONLY` before a worker starts, as `runtimes.ensure` writes each
  use of a runtime to personal's own catalog. So no such job can be killed as it starts; should one
  start some day, its run is ended in the session's own tenant, where it is kept (a test).
  2026-12-24, mended: such a call runs in the session's own tenant's runtime
  (`tests/unit/runtimes/test_personal_reads.py` kills it as it starts, too).
