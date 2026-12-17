# 59: Quick capture and the inbox

**What to build:** The owner saves a thought the moment it comes, with nothing else required,
and sorts it later. Ctrl+Shift+Space anywhere in the console, or `toft capture "text"`, saves a
note, task, idea, link or file to the current level's inbox; at the global level it goes to
personal's inbox. Each capture is made as what it is, marked unsorted. The Inbox (screen 2)
lists the level's unsorted artifacts and sorts or deletes one or many at once, with Undo.

**Blocked by:** 51 Documents, 53 Library files, 57 Tasks

**Status:** ready-for-agent

**Design:** "Capture, the inbox and the day", "Artifacts (module `artifacts`)" (the inbox),
"Console QoL", "The CLI", "Personal, tenant and global"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] `toft capture "text"` saves a note to the current level's inbox with nothing else
      required and prints its name and id; `--json` gives the result contract.
- [ ] A capture can be a note, task, idea, link or file, and is made as what it is with
      `unsorted` set: a note or an idea is a document of that kind, a link is a document of
      kind reference holding the URL, a task is a task, and a file is a library file.
- [ ] Inside a tenant, a capture goes to the tenant's inbox, never to personal's; at the
      global level it goes to personal's inbox.
- [ ] Ctrl+Shift+Space opens the Quick capture dialog (screen 3) from any console screen, and
      saving it needs only the text.
- [ ] The Inbox (screen 2) lists the current level's unsorted artifacts, and only those.
- [ ] Sorting an artifact (giving it a kind or links) clears its `unsorted` flag through
      `artifacts.sort`; it is filed at once, asks nothing, and shows a notice with Undo.
- [ ] Deleting an inbox artifact moves it to the trash, from which it can be restored.
- [ ] Many artifacts can be sorted or deleted at once; `dry_run=True` lists what would change
      and changes nothing.
- [ ] On an archived tenant, capture is refused with `TENANT_ARCHIVED`; from a tenant session,
      sorting personal's artifacts is refused with `PERSONAL_READ_ONLY`.
- [ ] Capture asks for missing text in a terminal, every expected error has a hint, and
      loading the Inbox records no run.
- [ ] Matches the approved mockups (the existing mockups for screens 2 and 3).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-17, from ticket 10's review: a file captured from outside toft is an `OutsidePath`
  param; add the field to `OUTSIDE_FIELDS` in `scripts/architecture.py`, keyed by module, then
  by params class (ticket 10 keyed it by class, so a field of another class is refused), and
  declare what it reaches in its metadata, `field(metadata={"outside": Outside(...)})`
  (`toft.core.scoped_paths.Outside`: a file to read by default; `folder=True` for a folder and
  what is inside it; `write=True` only if the operation writes or removes it).
