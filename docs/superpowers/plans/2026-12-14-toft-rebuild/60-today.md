# 60: Today

**What to build:** The owner starts the day on one screen. Today (screen 1) shows the tasks due
today and those carried over, today's daily log, running jobs and recent failures, for the
current level, and `toft today` prints the same in a terminal. From Today the owner can open
the daily log, finish a task or follow a job without leaving the screen.

**Blocked by:** 55 The daily log, 57 Tasks, 59 Quick capture and the inbox

**Status:** ready-for-agent

**Design:** "Capture, the inbox and the day", "Screens", "The CLI", "Runs (module `runs`)",
"Console QoL", "What it is" (what is recorded)

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 1 shows the current level's open tasks due today and the ones carried over (open
      and due before today), today's daily log, running jobs and recent failed runs.
- [ ] Opening today's daily log from Today makes it from its template the first time, with the
      carry-over offer of ticket 55.
- [ ] Marking a task done from Today is a recorded change with an Undo notice, and the task
      leaves the list.
- [ ] A running job shows its live log and a cancel button (`runs.cancel`); a failed run opens
      its run and log.
- [ ] `toft today` prints the same tasks, daily log, running jobs and failures in a terminal,
      and `--json` gives them as the result contract.
- [ ] Loading Today and polling its running jobs record no run.
- [ ] Each empty part (no tasks due, no log yet, no jobs) says what to do next.
- [ ] On an archived tenant, Today still shows everything, as its reads are S0.
- [ ] Matches the approved mockup (the existing mockup for screen 1).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
