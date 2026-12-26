# 60: Today

**What to build:** The owner starts the day on one screen. Today (screen 1) shows the tasks due
today and those carried over, today's daily log, running jobs and recent failures, for the
current level, and `toft today` prints the same in a terminal. From Today the owner can open
the daily log, finish a task or follow a job without leaving the screen.

**Blocked by:** 55 The daily log, 57 Tasks, 59 Quick capture and the inbox, 118 Undo for an
hour, and a job that ended says so, 129 What reads a table, and which pipelines are behind, 130
Doctor warns of old backups, and the trash can be looked into

**Status:** done

**Design:** "Capture, the inbox and the day", "Screens", "The CLI", "Runs (module `runs`)",
"Console QoL", "What it is" (what is recorded)

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 1 shows the current level's open tasks due today and the ones carried over (open
      and due before today), today's daily log, running jobs and recent failed runs.
- [x] Opening today's daily log from Today makes it from its template the first time, with the
      carry-over offer of ticket 55.
- [x] Marking a task done from Today is a recorded change with an Undo notice, and the task
      leaves the list.
- [x] A running job shows its live log and a cancel button (`runs.cancel`); a failed run opens
      its run and log.
- [x] `toft today` prints the same tasks, daily log, running jobs and failures in a terminal,
      and `--json` gives them as the result contract.
- [x] Loading Today and polling its running jobs record no run.
- [x] Each empty part (no tasks due, no log yet, no jobs) says what to do next.
- [x] On an archived tenant, Today still shows everything, as its reads are S0.
- [x] A waiting task whose day has come stands in Next and on Today as "Chase: the DBA team",
      and the waiting card is sorted by day.
- [x] A line of today's plan that links to a task shows the task's state, and one tick does
      both, with one Undo.
- [x] Recent failures go back to the last visit when that was more than three days ago, until
      "Seen" is pressed; the card says since when.
- [x] A due task that links to a pipeline or a preset shows its last run and Run, which opens
      the form; when that run succeeded, its notice offers to tick the task.
- [x] Today names the pipelines whose inputs are newer (ticket 129), and says how old the last
      backup is once that is over seven days, each with its button.
- [x] Matches the approved mockup (the existing mockup for screen 1).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-25, from the screen review: points 43, 49, 50 and 55 are criteria now, and Today shows
  what tickets 129 (42) and 130 (6) find.
- 2026-12-26, built. What was settled stands in the design ("Capture, the inbox and the day"), and how a
  part is added in `plugins/day/README.md`. The operations are a plugin of its own, `day`, as what Today
  shows belongs to six others. What differs from the board: "Cancel…" where it has "Stop…", as on every
  page; the name of a run opens it, so it has no button for that; the Schedule and "Last week's review"
  come with 65 and 66; two cards more, for the pipelines to run again and the last backup; the end of a
  running job's log stands under it. A running call in main has no "Cancel…": it says where to stop it.
- For 65: the Schedule is a part in `PARTS` (`toft_day/show.py`), which gives `toft today` its lines too, and
  a card in `TodayPage.vue`, first in `.day-side`, as on the board. For 66: "how many entries of the
  review are left" is such a part, and "Copy as update" can read `day.show wide=True`. An operation that a
  page asks for and that says there what it refuses belongs in `OWN` (`toft_day/catalog.py`), or it shows
  as a failure.
