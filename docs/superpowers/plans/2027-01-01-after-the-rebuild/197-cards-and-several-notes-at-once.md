# 197: Cards, and several notes at once

**What to build:** Alt+B shows the notes as cards, and in the list and the cards several can be ticked: put together, saved, tagged, moved to the trash.

**Blocked by:** 178 The Notepad page

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** "toft mockup the Notepad with many notes", an HTML file the owner has, approved on 2 January 2027; the board Notepad of January no longer holds

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Cards show the first lines as they look in the note (checklists, SQL, tables, a picture), in columns without gaps, in the same three groups. Arrows go to the card that stands there.
- [ ] The filters stand above the cards with their numbers: All, Unsaved, Saved, With a checklist, With SQL, With a picture, Older than 30 days. One with nothing in it isn't shown.
- [ ] Enter opens a card's note, and Esc there goes back to the cards, to the same place. Which of the two was used last is remembered for the level.
- [ ] Space, Ctrl+click and the tick of a row tick one; Shift with an arrow or a click ticks up to there; Ctrl+A all that is shown. Another search or filter takes the ticks away.
- [ ] `docs.note_join` makes one unsaved note in the order of the list, a line between them, each with its name as a heading, and with the tags of all. The unsaved ones go to the trash, the saved ones stay. One run, one Undo; `dry_run` says what it would do.
- [ ] Save, *Tag…* and the trash work on all ticked in one run with one Undo, and say how many. Saved ones among them are passed over by Save.
- [ ] By keyboard alone, in light and dark, at 1,024 px. 1,000 notes as cards open in under a second.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
