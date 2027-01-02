# 196: A part gets its place, on the page

**What to build:** Alt+K in a note: a menu with the five places, and the form for three of them.

**Blocked by:** 178 The Notepad page, 195 A part of a note gets its place

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** "toft mockup the Notepad with many notes", an HTML file the owner has, approved on 2 January 2027; the board Notepad of January no longer holds

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] With a part picked, or standing in a paragraph, Alt+K and one key make a document, task, query, capture or line of today's log. A capture and a log line are kept at once *(owner)*; the others show their form, filled in, and Esc there leaves the note as it was.
- [ ] Without picking, the key takes a block of SQL or a table whole, a heading with what follows, a paragraph with the heading right above it, a list's line alone; the foot says it before.
- [ ] The likely place has the focus. Each place says what it would make. Query is off where there is no SQL, and says why. S opens the SQL in Scratch and leaves the words here.
- [ ] L in the menu and Alt+L in the form: a link stays, or nothing.
- [ ] Undo in the editor takes back the link and the thing, and the notice has *Open it*.
- [ ] By keyboard alone, in light and dark, at 1,024 px.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- 2027-01-02: these criteria were ticket 178's.
