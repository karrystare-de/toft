# 66: The weekly review

**What to build:** Once a week the owner looks back and plans ahead. The Weekly review
(screen 5) shows what got done, what is still open, what was written and what failed that
week. The owner plans or drops each open task from the review, and the review can be marked
finished only once every open task is planned or dropped.

**Blocked by:** 64 Initiatives, 65 The schedule

**Status:** ready-for-agent

**Design:** "Capture, the inbox and the day" (weekly review), "Screens", "Console QoL"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] Screen 5 shows, for the week: tasks done, tasks still open, documents created or changed,
      and failed runs, each opening its artifact or run.
- [ ] The current week is shown by default, and earlier weeks can be opened.
- [ ] Each open task can be planned or dropped from the review, each a recorded change with an
      Undo notice.
- [ ] Marking the review finished while any open task is neither planned nor dropped is
      refused, with a hint that says how many are left and how to plan or drop them.
- [ ] With none left, marking it finished is a recorded run, and the week shows as finished.
- [ ] Finishing a review works from the CLI too, with `--json`.
- [ ] Loading the review records no run.
- [ ] Matches the approved mockup (the existing mockup for screen 5).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56's mockups: the design keeps a finished review as a document of kind
  `review`, which is not one of the 15 kinds the docs plugin has. This ticket adds it, and says
  whether it has a template on screen 14.
