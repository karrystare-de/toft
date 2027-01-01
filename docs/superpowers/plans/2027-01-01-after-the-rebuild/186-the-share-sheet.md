# 186: The Share sheet

**What to build:** The tiles beside "As a file": known computers, Add, With a PIN; the sending with its progress; and the way round when the other can't be
reached.

**Blocked by:** 152 The mockups of January approved, 170 As a file: the Share sheet's first tile, 185 A security review of the door, the PIN and Arrivals

**Status:** ready-for-agent

**Design:** "Share, from the sender's side", "Who has to be reachable" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Mockup:** board Share of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] It is the mockup's sheet, by mouse and keyboard, from every thing and from several.
- [ ] A known computer that is there: Send, the tile fills up, Delivered. One that asks first: Waiting, Accepted or Refused, then Delivered.
- [ ] One that can't be reached: "Let them get it from you" with this computer's address. It never changes to a PIN by itself.
- [ ] The PIN is large, with the seconds it has left, and is read out digit by digit by a screen reader. After three wrong ones the three ways on are there.
- [ ] Before the first opening of the door the page says what Windows will ask, what a yes and a No mean, and shows the rule to copy. toft changes no rule.
- [ ] Esc closes the sheet and the sending goes on; the header shows it with Stop.
- [ ] Nothing of a PIN or password stays in the page after it.
- [ ] In the PIN's last five seconds the sheet says to wait for the next one. Closing the sheet while a PIN shows ends the sharing; a parcel that waits for a known computer goes on for an hour at most.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
