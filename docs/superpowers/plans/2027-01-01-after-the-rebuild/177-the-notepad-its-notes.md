# 177: The Notepad: its notes

**What to build:** Many notes in each level, kept as they are typed and without a name: the table of notes in the docs plugin's catalog, and the operations that list, show, write, tag, delete and bring back.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] The docs catalog gets a table of notes by its next migration. An unsaved note is no artifact and no document: a test asks every list, count, review, graph, filter and name completion of Knowledge and Artifacts, and finds none of its words.
- [ ] `docs.note_new` and `docs.note_draft` keep a text as it is typed, by the rule for two writers; a kill between two letters loses at most what was typed since the last one that was kept. No text, first line or tag of a note is in run history, a log or an error.
- [ ] `docs.notes` gives all that a row and a card show in one answer: group (pinned, unsaved, saved), name, when it was touched, first words, checklist done and in all, SQL, picture, tags, old or not. 1,000 notes in under 200 ms.
- [ ] Words find notes by text and tags, by the one rule for finding words (case, marks, Vietnamese). Ctrl+K finds notes too; the search of Knowledge finds no unsaved one.
- [ ] A note is called by its first line that says something, without its marks; one with only a picture is "A picture". One that is empty is not kept once it is left.
- [ ] Each note keeps where its cursor was, and the level which note was open last.
- [ ] To the trash and back, for 30 days, with its text, tags and pin; `docs.gc` takes what is past that. toft deletes and saves no note by itself, however old: a test sets the clock a year on.
- [ ] A picture that only an unsaved note shows counts as used in the Library. Renaming a thing changes its name in the links of unsaved notes too.
- [ ] A pin (Alt+.) holds a note by its address; it shows the first line as it is now, and is marked once the note is gone. The backup has the notes, and a restore brings them back.
- [ ] `toft note "TEXT"` in a terminal makes an unsaved note; `toft note` lists them, `toft note --show NOTE` prints one.
- [ ] Personal and each tenant have their own, and a tenant reads Personal's read-only. Global has none.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02: this was "The Notepad: its document", one document of the kind `notepad` in each level. The owner asked for many notes, saved and unsaved, as in
  Notepad++. What it had of turning a part into a thing is ticket 195, and saving is 194. The age of each paragraph is gone: a note gets old, not a line.
- 190 says that this ticket gives `spells: true` for the Notepad: that is 178's now, which brings the page.
