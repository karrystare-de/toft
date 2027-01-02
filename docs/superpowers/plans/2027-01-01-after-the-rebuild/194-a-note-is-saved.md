# 194: A note is saved

**What to build:** `docs.note_save`: an unsaved note becomes a document with a name, a kind and tags, and stays in the Notepad.

**Blocked by:** 177 The Notepad: its notes

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Saved, it is a document as `docs.add` makes one: in Knowledge, with its first version, links, search and mentions. Its note keeps its id, address, pin and tags, and `docs.notes` lists it under Saved.
- [ ] There is one text. What is written in the Notepad is on the document's page and the other way round; a rename, another kind, tags and the trash are the same from both sides.
- [ ] A first line that is the name goes out of the text, unless it is a paragraph that is all there is.
- [ ] A name that is taken is refused for one note, with the form as it was; of several at once it gets a number, as documents do.
- [ ] Several at once: each as a note, by its first line, in one run with one Undo. What can't be saved is named, and the others are.
- [ ] From Personal into a tenant: the document is made in the tenant, by a session of the tenant that reads Personal, and then the note leaves Personal's list. Pictures go along. A kill between the two leaves both and loses nothing, and the same call again finishes it. The tenant keeps nothing else of Personal. From a tenant into another level it is refused, with Promote as the hint.
- [ ] Undo for an hour makes it an unsaved note again, in the level it came from, with its first line and with what was typed since. It is refused when the document was changed in a way that an unsaved note can't hold (another kind since, a design made of it), with the reason.
- [ ] A document that began elsewhere is not in the Notepad. One that was archived leaves the list and comes back with Unarchive.
- [ ] A kill at any step leaves the note, the document, or both, never neither; `docs.doctor` finds and mends a half one.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
