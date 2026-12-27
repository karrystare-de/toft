# 66: The weekly review

**What to build:** Once a week the owner looks back and plans ahead. The Weekly review
(screen 5) shows what got done, what is still open, what was written and what failed that
week. The owner plans or drops each open task from the review, and the review can be marked
finished only once every open task is planned or dropped.

**Blocked by:** 64 Initiatives, 65 The schedule, 136 Tasks: words at a line's end, and many at
once

**Status:** done

**Design:** "Capture, the inbox and the day" (weekly review), "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Screen 5 shows, for the week: tasks done, tasks still open, documents created or changed,
      and failed runs, each opening its artifact or run.
- [x] The current week is shown by default, and earlier weeks can be opened.
- [x] Each open task can be planned or dropped from the review, each a recorded change with an
      Undo notice.
- [x] Marking the review finished while any open task is neither planned nor dropped is
      refused, with a hint that says how many are left and how to plan or drop them.
- [x] With none left, marking it finished is a recorded run, and the week shows as finished.
- [x] Finishing a review works from the CLI too, with `--json`.
- [x] Loading the review records no run.
- [x] What is typed as notes is a draft of the review's document from the first letter; until
      the review is finished, Today says how many entries are left.
- [x] "Another day" gives many open tasks a day at once (ticket 136).
- [x] "Copy as update", in the review and on Today, and `toft today --standup`: plain lines
      under Done, In progress, Waiting and Next, titles as they are written; lines can be
      unticked first.
- [x] Matches the approved mockup (the existing mockup for screen 5).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56's mockups: the design keeps a finished review as a document of kind
  `review`, which is not one of the 15 kinds the docs plugin has. This ticket adds it, and says
  whether it has a template on screen 14.
- 2026-12-25, from the screen review: points 51 to 53 are criteria now.
- 2026-12-26: built up to the finish. 2026-12-27: Today's line, "Copy as update", `toft today
  --standup`, and the kind `review` with a template on screen 14, which a level can replace. With ticket 65
  merged, a time block of the schedule plans the task it is about, until it is over
  (`schedule.set_aside`).
- 2026-12-27, against the mockup of screen 5: a row has "Plan…", which asks for the day, where that has
  "Plan this week", and the task is on Today that day, not a line of Monday's log too. The notes are saved
  as they are typed. What is still open is tasks and captures, as
  the design has it: that also lists unticked lines of a daily log, which the next log takes over, and a
  design's open questions, which the Review queue asks about. "Write a case study" beside a failed run is
  not built: neither the design nor a criterion has it, and the owner is asked. The
  mockup has no step for the schedule.
