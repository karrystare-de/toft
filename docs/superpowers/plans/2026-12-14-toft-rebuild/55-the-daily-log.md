# 55: The daily log

**What to build:** The owner keeps one log per day. Opening today's log makes it from the
daily log template the first time, and offers to carry over the unticked checklist lines of
the most recent earlier log. The owner can step to the previous and next day. A daily log is
a document of kind daily log, so it has versions, search and links like any other. The
console gets the Daily log screen (screen 11).

**Blocked by:** 51 Documents, 111 The Knowledge home and the document page

**Status:** done

**Design:** "Daily log", "Documents", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] Asking for today's log returns the level's daily log for today, made from the daily log
      template the first time; asking again the same day returns the same document.
- [x] A daily log is a `document` of kind daily log, with drafts, versions, search and
      `[[ ]]` links like any other document.
- [x] The owner can step to the previous and next day's log from the console and the CLI.
- [x] When today's log is made, the unticked checklist lines of the most recent earlier log
      (days with no log are skipped) are offered for carry-over; the owner picks which, and
      the picked lines are added to today's log as one recorded change with an Undo notice.
- [x] Nothing is carried over unless the owner accepts, and no offer is made when there is no
      earlier log or it has no unticked lines.
- [x] Each level keeps its own daily logs: a tenant's and personal's never mix, and the global
      level has none.
- [x] On an archived tenant, making today's log is refused with `TENANT_ARCHIVED`, and past
      logs can still be read.
- [x] Every daily log operation takes `--json`, and every expected error has a hint.
- [x] Matches the approved mockup (the existing mockup for screen 11).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
