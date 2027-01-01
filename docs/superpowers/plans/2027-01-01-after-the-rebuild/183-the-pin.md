# 183: The PIN

**What to build:** A PIN share in both directions, and "Remember this computer", which is how a computer is added.

**Blocked by:** 182 The share door and known computers

**Status:** ready-for-agent

**Design:** "The PIN", "Adding one", "On the wire" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] The flow is the design's, step by step: the receiver is SPAKE2's A and proves first; the PIN is spent when a proof was looked at, under one lock, whatever connection or direction it came by.
- [ ] A third party that passes all messages on gets nothing. Each field of each message changed in turn: both stop.
- [ ] Guess, don't prove, hang up, a thousand times: no try is used and no proof of the sender's was sent. Two right proofs for one PIN at once: one gets in.
- [ ] A PIN that was typed at second 28 counts; one from before the last doesn't. Three wrong ones end it at either side, with the address they came from.
- [ ] The parcel is always "for someone else", whatever is ticked. A known computer that can't be reached never leads to a PIN by itself.
- [ ] Remember: kept only when both said yes, mine or someone else's asked at each, a name that is there asks whether it is the same computer.
- [ ] The PIN is in no run, log, error, address, shell history or the browser's storage. `spake2>=0.9,<0.10` is used in one module, which checks the length first.
- [ ] Every answer that depends on the PIN goes out 250 ms after its question, right or wrong.
- [ ] *Add* is a PIN share of nothing: both are known to each other after it, and nothing else moved.
- [ ] Closing what shows the PIN ends the sharing.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
