# 172: The quick panel

**What to build:** A narrow panel at the right edge that finds, shows, copies and runs, while the page beside it stays as it is.

**Blocked by:** 152 The mockups of January approved, 155 Pages seen and pinned

**Status:** ready-for-agent

**Design:** "The quick panel" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Ctrl+` opens and closes it on every page of a level, and the cursor is then where it was, also in the SQL box and a document.
- [ ] Before anything is typed it shows the last things used in it. Typing finds over all kinds in under 100 ms with 5,000 things; `q:`, `l:`, `t:` narrow.
- [ ] Each kind has the acts of the design. *Insert* puts the SQL or a name where the cursor was, as one step of undo.
- [ ] **No password is ever in the page**: *Copy password* goes the way "Copy without showing" goes, and leaves the clipboard after the same time. The test for it reads the page, its storage and every answer.
- [ ] Production asks as on every page, and a yes given on a page doesn't hold in the panel.
- [ ] It stays from page to page of the level and closes with a change of level. Under 1,000 px it covers the page, and Esc gives it back.
- [ ] Ctrl+` is no key of UniKey, Edge or the SQL box; on a keyboard without it the menu opens the panel, and the key can be changed as others can.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
