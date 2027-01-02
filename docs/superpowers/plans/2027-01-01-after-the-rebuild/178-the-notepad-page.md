# 178: The Notepad page

**What to build:** G Z: the list of notes on the left and the note on the right, with the editor that documents have. Writing, saving, finding, pinning, the trash.

**Blocked by:** 177 The Notepad: its notes, 194 A note is saved

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** "toft mockup the Notepad with many notes", an HTML file the owner has, approved on 2 January 2027; the board Notepad of January no longer holds

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] G Z opens the note that was open last, with the cursor where it was. Alt+N makes a new one at once and asks nothing; an empty one that is there is taken instead of a second.
- [ ] It keeps itself as one types and says so ("Keeping…", "Kept today 10:04"). Closing the tab, the browser or the computer loses no note, and nothing ever asks "save changes?".
- [ ] The list has Pinned, Unsaved and Saved as in the mockup. A note that one writes in moves up only when it is left.
- [ ] Ctrl+S on an unsaved note opens the form, filled in: name, kind, tags (the level's own to pick, those whose words are in the text first) and, in Personal, the level. Enter saves, Esc leaves the note as it was. On a saved one Ctrl+S keeps a version.
- [ ] F2, Alt+G, Alt+S, Alt+U and F8 as in the design. Versions of an unsaved note says that they begin with Ctrl+S.
- [ ] Search narrows the list and marks what it found there and in the text; Alt+X shows all again, with the note that was open before.
- [ ] Unsaved notes not touched for 30 days have the mark with the day in its tip; the foot of the list counts them and shows only them.
- [ ] Del in the list moves to the trash without a question, with Undo; the cursor goes to the next note. The foot leads to the trash, where each can be brought back.
- [ ] Under 700 px list and note take turns. Alt+J puts a page beside it, which then comes first after `[[`; Alt+V goes over.
- [ ] Spell help is on in the text alone (190), and the page's file is in `console/tests/fields.test.ts`. What is typed in the search is in no address.
- [ ] The keys are in `acts.ts` and in the design's tables, and none of them is one that the editor has in a document. They are tried in a real window with a Vietnamese keyboard (UniKey), or the pull request says that they weren't.
- [ ] Scratch and it link to each other. An empty level shows an empty note that says what it is for. Global has no Notepad.
- [ ] By keyboard alone, in light and dark, at 1,024 px. With 1,000 notes, walking the list stays quick.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02: the page had one notepad for each level. Giving a part its place is ticket 196 now, cards and several notes at once are 197.
