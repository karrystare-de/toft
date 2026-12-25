# 60: Today

**What to build:** The owner starts the day on one screen. Today (screen 1) shows the tasks due
today and those carried over, today's daily log, running jobs and recent failures, for the
current level, and `toft today` prints the same in a terminal. From Today the owner can open
the daily log, finish a task or follow a job without leaving the screen.

**Blocked by:** 55 The daily log, 57 Tasks, 59 Quick capture and the inbox, 118 Undo for an
hour, and a job that ended says so, 129 What reads a table, and which pipelines are behind, 130
Doctor warns of old backups, and the trash can be looked into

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
- [ ] A waiting task whose day has come stands in Next and on Today as "Chase: the DBA team",
      and the waiting card is sorted by day.
- [ ] A line of today's plan that links to a task shows the task's state, and one tick does
      both, with one Undo.
- [ ] Recent failures go back to the last visit when that was more than three days ago, until
      "Seen" is pressed; the card says since when.
- [ ] A due task that links to a pipeline or a preset shows its last run and Run, which opens
      the form; when that run succeeded, its notice offers to tick the task.
- [ ] Today names the pipelines whose inputs are newer (ticket 129), and says how old the last
      backup is once that is over seven days, each with its button.
- [ ] Matches the approved mockup (the existing mockup for screen 1).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-25, from the screen review: points 43, 49, 50 and 55 are criteria now, and Today shows
  what tickets 129 (42) and 130 (6) find.
