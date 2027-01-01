# 172: The quick panel

**What to build:** A narrow panel at the right edge that finds, shows, copies and runs, while the page beside it stays as it is.

**Blocked by:** 152 The mockups of January approved, 155 Pages seen and pinned, 193 What the quick panel asks

**Status:** ready-for-agent

**Design:** "The quick panel" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Panel of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Ctrl+` opens and closes it on every page of a level, and the cursor is then where it was, also in the SQL box and a document.
- [ ] Before anything is typed it shows the last things used in it. Typing finds over all kinds in under 100 ms with 5,000 things; `q:`, `l:`, `t:` narrow.
- [ ] Each kind has the acts of the design. *Insert* puts the SQL or a name where the cursor was, as one step of undo.
- [ ] **No password is ever in the page**: *Copy password* goes the way "Copy without showing" goes, and leaves the clipboard after the same time. The test for it reads the page, its storage and every answer.
- [ ] Production asks before each run, and a yes given on a page doesn't hold in the panel. The yes takes no key in its first half second.
- [ ] It stays from page to page of the level and closes with a change of level. The page beside it gets narrower *(owner)*, and at 1,024 px the menu folds while it is open. Under 1,000 px it covers the page, and closes after an insert.
- [ ] Esc goes back one step, then closes. The panel's key goes into it from the text and closes it from there, with the cursor where it was; a thin mark shows the place meanwhile.
- [ ] Ctrl+` is no key of UniKey, Edge or the SQL box; on a keyboard without it the menu opens the panel, and the key can be changed as others can.
- [ ] It has a button at the right end of the header. At Global the button says why it doesn't open there.
- [ ] It opens from a notebook too: JupyterLab hands the key over, or the README says that it can't.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
