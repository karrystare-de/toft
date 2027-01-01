# 178: The Notepad page

**What to build:** The notepad with the editor that documents have, and one key for each thing a part can become.

**Blocked by:** 152 The mockups of January approved, 177 The Notepad: its document

**Status:** ready-for-agent

**Design:** "The Notepad" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Notepad of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] G Z opens it with the cursor where it was last. It keeps itself as one types, as documents do.
- [ ] With a part picked, or standing in a paragraph, Alt+K and one key make a document, task, query, capture or line of today's log. A capture and a log line are kept at once *(owner)*; the others show their form, filled in, and Esc there leaves the notepad as it was.
- [ ] Undo in the editor takes back the link and the thing.
- [ ] Lines older than 30 days have a thin mark with the date in its tip. The foot says how many there are, and Alt+F goes from one to the next.
- [ ] Scratch and it link to each other. An empty notepad says in two lines what it is for.
- [ ] By keyboard alone, in light and dark, at 1,024 px.
- [ ] Without picking, the key takes a block of SQL or a table whole, a heading with what follows, a paragraph with the heading right above it, a list's line alone; the foot says it before.
- [ ] Alt+N names a page beside it. Global has no Notepad.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
