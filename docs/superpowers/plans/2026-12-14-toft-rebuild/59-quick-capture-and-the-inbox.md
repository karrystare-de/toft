# 59: Quick capture and the inbox

**What to build:** The owner saves a thought the moment it comes, with nothing else required,
and sorts it later. Ctrl+Shift+Space anywhere in the console, or `toft capture "text"`, saves a
note, task, idea, link or file to the current level's inbox; at the global level it goes to
personal's inbox. Each capture is made as what it is, marked unsorted. The Inbox (screen 2)
lists the level's unsorted artifacts and sorts or deletes one or many at once, with Undo.

**Blocked by:** 51 Documents, 53 Library files, 57 Tasks, 113 One set of keys, and F1 shows
them, 114 Walk every list by keyboard, 118 Undo for an hour, and a job that ended says so, 136
Tasks: words at a line's end, and many at once

**Status:** done

**Design:** "Capture, the inbox and the day", "Artifacts (module `artifacts`)" (the inbox),
"Console QoL", "The CLI", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] `toft capture "text"` saves a note to the current level's inbox with nothing else
      required and prints its name and id; `--json` gives the result contract.
- [x] A capture can be a note, task, idea, link or file, and is made as what it is with
      `unsorted` set: a note or an idea is a document of that kind, a link is a document of
      kind reference holding the URL, a task is a task, and a file is a library file.
- [x] Inside a tenant, a capture goes to the tenant's inbox, never to personal's; at the
      global level it goes to personal's inbox.
- [x] Ctrl+Shift+Space opens the Quick capture dialog (screen 3) from any console screen, and
      saving it needs only the text.
- [x] The Inbox (screen 2) lists the current level's unsorted artifacts, and only those.
- [x] Sorting an artifact (giving it a kind or links) clears its `unsorted` flag through
      `artifacts.sort`; it is filed at once, asks nothing, and shows a notice with Undo.
- [x] Deleting an inbox artifact moves it to the trash, from which it can be restored.
- [x] Many artifacts can be sorted or deleted at once; `dry_run=True` lists what would change
      and changes nothing.
- [x] On an archived tenant, capture is refused with `TENANT_ARCHIVED`; from a tenant session,
      sorting personal's artifacts is refused with `PERSONAL_READ_ONLY`.
- [x] Capture asks for missing text in a terminal, every expected error has a hint, and
      loading the Inbox records no run.
- [x] The Inbox is sorted by keyboard: arrows walk it, one key files a capture as it is
      suggested and goes to the next, and there are keys for the kind, for skipping and for
      deleting, each on its button. The ticket writes down how a suggestion is made.
- [x] Capture opened on a run, a table, a query or a document has "About: this run" ticked and
      keeps the link; those pages, and a failed run, have "Make a task", which opens the same
      box.
- [x] A line for the daily log is a sixth thing to capture, and `toft log "text"` does it too:
      it goes to the end of today's Log section with the time in front, makes the log when there
      is none, is not in the Inbox, and has Undo.
- [x] A paste says what it is: a lone web address becomes a link, a picture or a file a file
      with a name from its time, several lines stay a note. The change is shown, and one key
      takes it back.
- [x] A day, `!high` and `#tag` at the end of the line are read with ticket 136's reader and
      shown as chips.
- [x] Matches the approved mockups (the existing mockups for screens 2 and 3).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 10's review: a file captured from outside toft is an `OutsidePath`
  param; add the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by module, then
  by params class (ticket 10 keyed it by class, so a field of another class is refused), and
  declare what it reaches in its metadata, `field(metadata={"outside": Outside(...)})`
  (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True` for a folder and
  what is inside it; `write=True` only if the operation writes or removes it).
- 2026-12-25, from the screen review: points 14 and 45 to 48 are criteria now; the window for
  other programs is 140. The approved pictures of what is new are ticket 112's.
- 2026-12-25, from the approved mockup (ticket 112, board `Capture`): the kinds have letters
  with Alt (N, T, I, L, F, and G for today's log), as the numbers belong to the levels. The box
  saves to the level one is in. A note that ends in a day or `!high` stays a note, with the words in
  its title; Alt+T makes it a task (owner). Of several lines the first is the title, and the only
  one read. In a list of weekdays today's own name means next week.
- 2026-12-26, from ticket 113: every key is in `console/src/acts.ts` now, and none of the box's is there
  yet. Alt+T is "Try again" on every page, and makes a note a task in this box (owner): add that act
  here, and name it in `console/tests/acts.test.ts` ("of the table and of the shell do nothing else
  anywhere") as the one exception, beside `confirm`. The box has its keys by `useOwnKeys(true)`, so no
  key of the page works under it. Check the letters of the kinds against `ACTS` the same way.
- 2026-12-26, built. What was settled stands in the design ("Capture, the inbox and the day"), and how
  a suggestion is made in `plugins/inbox/README.md`. Three things differ from what is written above.
  An idea is Alt+E and not Alt+I, which Edge keeps for itself in a text. The flag is cleared by
  `artifacts.relink`, in the one change that links the thing too, by the rule of `artifacts.sort`.
  "Make a task" is Alt+F, as Alt+T is "Try again" on every page. For 60, 61 and 140: `inbox.capture`
  and `docs.daily_line` do the whole of it, and `artifacts.find unsorted=True` is what waits; the
  console's box is `capturing.value = { level }` (`console/src/screens/inbox/capturing.ts`).
- 2026-12-26, after two reviews. Undo asks each step before it takes back the first (`work.undo_refused`,
  `docs.undo_refused`, `artifacts.relink look=True`). What is sent from the box is a draft of its own
  until it is captured (`underway.ts`), sent again by one word (`once`). A box over a page that closes by
  the key that sends it calls `useSecond` (`moment.ts`), so that a second press reaches nothing below.
  The card of the Inbox fills in the title, the day and the tags (`inbox.sort title, due, tags`). A
  library file has "Make a task" under More, without a key: Alt+F picks files there. For 116:
  `takeNote(level, text)` (`capturing.ts`) opens the box with a note that says `text`.
