# 177: The Notepad: its document

**What to build:** The kind `notepad` in the docs plugin, and the operation that turns a part of it into a thing.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] There is one in a level, made at the first letter; two pages that write at once make one.
- [ ] It is in no list of documents, no review and no count, and can't be trashed or archived; search finds it and the backup has it.
- [ ] `docs.notepad_to(kind=…)` makes the thing and puts a link in the part's place, or nothing with `take_out`, in one run; its Undo takes back both.
- [ ] A part that holds a picture or a link keeps it. A part that was changed meanwhile is refused, and nothing is lost.
- [ ] The text comes with the age of each paragraph, by its versions.
- [ ] `toft note` in a terminal adds a line; `toft note --show` prints it.
- [ ] A capture, and a line of today's log, are made without a form; `docs.notepad_to` says for a part which kind is the likely one (SQL a query, one line a task, else a document) and reads a task's day from its words.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
