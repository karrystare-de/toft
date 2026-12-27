# 139: What a document can do: fill-ins, tasks, a runbook's Run

**What to build:** A document fills in its template, turns a line into a task when asked, and
lets a runbook start its steps.

**Blocked by:** 58 The editor's full QoL

**Status:** done

**Design:** "The editor" (Templates and daily use), "What the screen review settled", "Runs
(module `runs`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 59; split from
58.

## Acceptance criteria

- [x] A new document fills its template's fill-ins (date, title, initiative). "Add missing
      sections" brings an older document up to its kind's template without changing its text;
      its dry run lists them.
- [x] A checklist line becomes a real task, linked both ways, only when the owner asks; saving a
      document never makes one.
- [x] `![[preset:NAME]]` alone on a line draws a card with the preset's name, its last run and
      Run, which opens the form, filled in; it never starts by itself, and production asks. The
      text stays as typed.
- [x] In a tenant, personal's preset is refused with the way to copy it first; a preset that is
      gone is a line that says so.
- [x] Any document can be printed (and so saved as PDF), and a link to it copied.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `![[name]]` shows a library file today (ticket 53). These were ticket 58's, but
  for the runbook.
- 2026-12-27: What shows each, in the order above. Fill-ins: `plugins/docs/tests/test_fill_ins.py` (ticket 61)
  and `test_missing_sections.py`, whose dry run lists them; on the page `console/tests/documents.test.ts`. A
  task: `test_make_task.py`, with the test that no other call makes one. The card: `test_mentions.py`,
  `tests/unit/console/test_documents_screen.py` and `console/tests/intext.test.ts`, where Run is a link to the
  form, and so are personal's preset and one that is gone. Paper: `console/tests/{reading,print}.test.ts`; the link:
  `documents.test.ts`. All of it was looked at in Edge, 1440 and 1024 wide, and the printed document as a PDF.
- 2026-12-27: The calls, each with the other option, are in the design under "What a document can do".
- 2026-12-27: Two reviews found 19 points, all mended. The worst: a line that was typed on in lost its link, a link
  could lead to another task of the same title, Ctrl+Z took the link and left the task, "Add missing sections" stood still
  on long prose, and paper lost words behind a comment. The tests are in the same files, and `test_create_for.py` of work.
- 2026-12-28: Joined with ticket 137. A text with one link of each kind: `test_two_kinds_of_link.py`. Two faults showed only
  then, and are mended: a task's link stayed after its Undo when words of its line had become a link meanwhile, and "Link it"
  could not be undone when what was typed behind its link ended in `]]` too. Ten more tests for breaks that nobody saw.
