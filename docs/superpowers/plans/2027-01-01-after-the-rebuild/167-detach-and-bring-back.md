# 167: Detach, and bring back

**What to build:** Detach in the six steps of the design. At each step until the last the tenant is whole and here.

**Blocked by:** 166 A whole tenant in one file

**Status:** ready-for-agent

**Design:** "Export, detach, attach" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Who has it open is named, with an offer to stop the notebooks. With a job running or a session open it is refused, and nothing changed.
- [ ] What would be lost is named before anything is written: logins without a password, worktrees outside, commits that are in no branch.
- [ ] The parcel is read from its first byte to its last before anything goes. One that was damaged on the disk: the tenant stays, and the page says so.
- [ ] A change made between writing and closing is noticed, and the parcel made again or the detach stopped.
- [ ] `parcel.bring_back` within 30 days has the tenant back as it was, logins too, without the file. Its name taken meanwhile: it asks for another.
- [ ] After 30 days it goes with its secrets, and not before; `parcel.doctor` says what is due. Killed at each step: the tenant is here, or detached, never neither.
- [ ] personal can't be detached, and says why. The question names the tenant and how large it is, and wants its name typed.
- [ ] `parcel.detached` says whether the parcel still lies where it was written, with its path.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
