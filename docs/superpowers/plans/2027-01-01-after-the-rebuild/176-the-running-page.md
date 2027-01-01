# 176: The Running page

**What to build:** After G: S R. What is going on, since when, how much memory, and Stop.

**Blocked by:** 152 The mockups of January approved, 175 Who is running, and Stop

**Status:** ready-for-agent

**Design:** "Running" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Running of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] It is the mockup's page at a level and at Global, and is in both menus.
- [ ] While it is open it asks every 3 seconds, and not while the tab is hidden. When nobody looks nothing is counted (a test says so).
- [ ] A row that ends stays for a moment and says how it ended; the focus doesn't jump.
- [ ] Stop asks where something is lost (a notebook's variables), and not where nothing is.
- [ ] A notebook unused for more than a day has a mark, and toft ends none by itself.
- [ ] Empty, it says that nothing is running and where one starts something.
- [ ] One table in three parts *(owner)*: ends by itself, stays until you end it, ends where it was started; each part says what happens when one does nothing. Above it what toft holds of the memory.
- [ ] The words are Cancel, Stop, Close and End; what was stopped and can be run again is offered by the notice. Alt+C stops, Alt+K keeps a result open, Alt+T tries again.
- [ ] A session's line has *Finish now* as the Sessions page has it. At Global, Enter on a line shows it in its level.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
