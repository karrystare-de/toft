# 191: An undo sees a change of the same moment

**What to build:** An undo refuses when something was worked on since. It takes an equal time in milliseconds for "not worked on", and the computer's clock moves in steps of
about 16 ms: a change in the same step as the one that is undone would be taken away with it.

**Blocked by:** 144 One clock

**Status:** ready-for-agent

**Design:** "The inside", 1 (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: found in the review of ticket 144.

## Acceptance criteria

- [ ] With a clock that stands still (`toft.testing.StillClock`) the inbox, schedule and work suites pass: 47 of their tests failed so on 1 January 2027.
- [ ] A change made in the same millisecond as the one that is undone is seen, and the undo refused as it is for a later one. Tried for each undo of the three plugins, docs' and artifacts'.
- [ ] An older toft's catalog opens, and its undo windows still hold.
- [ ] `TickingClock` goes, if nothing needs it any more.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
