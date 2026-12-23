# 110: A kill while a job starts leaves nothing behind

**What to build:** When main is killed in the moment it starts a job's worker, no process stays on
the machine and no temp scope stays taken. Today, on Windows, the worker can stay suspended for
good: it was made suspended, so that it could be put in its job object before it ran any code, and
main died before it resumed it. It runs nothing, ends never, and holds its temp scope
(`TEMP_BUSY`) until someone ends it in the Task Manager.

**Blocked by:** 104 A collected job's files reach their scope

**Status:** claimed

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
- [ ] The design, the storage and sessions READMEs, and this ticket's status are updated
      (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, found while other tickets were reviewed: 2 of 20 kills of a CLI call that was
  starting its worker left it suspended, and its temp scope answered `TEMP_BUSY` until it was ended
  by hand. In `RuntimeProcess.__init__` the process is made with `CREATE_SUSPENDED`, then
  `_join_job`, then `_resume`: a `BaseException` between them ends it, a kill does not.
- An option to look at first: a job object that kills on close, joined at creation
  (`PROC_THREAD_ATTRIBUTE_JOB_LIST`), and made to outlive main only once the worker runs. The
  process is then never outside a job object, and Windows ends it with main.
- 2026-12-23, paused, all but done. The worker is born in its job object now (the option above),
  never suspended, and a job's worker is given its own handle to that object once it is made, so
  it outlives main from then on. Killed at each step between the two, main left a process at 70 of
  70 steps before, and at none now. A job that never began ends `interrupted` (`unsent` in its temp
  scope tells it from a lost one). A resumed notebook did not list its running jobs: it does now.
  No sweep ends a process, so none can end another program's. 50 starts, median: about 190 ms
  before, 5 ms now.
- Still open: whole sessions killed at each step were tried only for a job, at 36 steps of the
  first 246 of 688 (nothing left, run `interrupted`, temp scope gone at each); a job with a secret
  and a cursor were not. The affected tests have not run whole on the last commit.
- A limit that was there before: where main is a venv's Python inside a job object that lets nothing
  break away, a job ends with that object and `JOB_ENDS_WITH_MAIN` is not said (runtimes README).
