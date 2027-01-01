# 185: A security review of the door, the PIN and Arrivals

**What to build:** A fresh reviewer with the designs and the code, told to break it: as a stranger on the network, as someone in between, as a known computer that
was taken over, and with hostile files.

**Blocked by:** 183 The PIN, 184 Arrivals

**Status:** ready-for-agent

**Design:** "Who could do harm, and what stops them" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Each row of that table was attacked on `127.0.0.1` with code written for it, and the report says what was tried and what came of it.
- [ ] The eleven points of the review of 1 January 2027 hold in the code, each with the test that shows it.
- [ ] Every must is mended with a test that failed before. What is left is in the README under "Not stopped".
- [ ] `spake2` was looked at again: a newer version, known faults, and whether CPace has an RFC number.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
