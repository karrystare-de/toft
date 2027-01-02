# 195: A part of a note gets its place

**What to build:** `docs.note_to`: a part of a note, saved or not, becomes a document, task, query, capture or line of today's log.

**Blocked by:** 177 The Notepad: its notes, 194 A note is saved

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `docs.note_to(kind=…)` makes the thing and puts a link in the part's place, or nothing with `take_out`, in one run; its Undo takes back both.
- [ ] The thing is made by its own module, by child dispatch. When it is refused, the note is as it was; a kill between the two leaves no thing that nobody finds (as `docs.make_task` has it).
- [ ] A part that holds a picture or a link keeps it. A part that was changed meanwhile is refused, and nothing is lost.
- [ ] A capture, and a line of today's log, are made without a form.
- [ ] It says for a part which kind is the likely one (SQL a query, one line a task, else a document), what name it would have, and reads a task's day from its words.
- [ ] In a saved note the link is a `mentions` link as any other; in an unsaved one it is none until the note is saved.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02: these criteria were ticket 177's, for one notepad in each level.
