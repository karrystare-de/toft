# 184: Arrivals

**What to build:** Arrivals at Global, in the terminal and as operations: look, accept, refuse, and its cleaning up.

**Blocked by:** 182 The share door and known computers

**Status:** ready-for-agent

**Design:** "Arrivals, from the receiver's side" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] A parcel stays one file, in a folder with an id of toft's own, until it is accepted. What is left of a broken one goes at the next start.
- [ ] Without a question only from a known computer: 2 GB each, 5 GB and 20 in all, and while 10 GB stay free. Else it asks, with size and room.
- [ ] `share.look` says from whom and how toft knows, each thing with kind and size, and marks what can run. It shows texts as text and nothing that could call out.
- [ ] `share.accept` is `parcel.take` into one level with what it asks; a whole tenant becomes a tenant. Its Undo is that one's.
- [ ] A name from outside is at most 40 characters, without control and direction characters, and is never formatted, in a terminal too.
- [ ] Refused is deleted; unseen for 30 days it goes to the trash, and a password of toft's own goes from the keyring with it.
- [ ] Nothing runs, no environment is made and nothing is opened by any of it.
- [ ] A parcel that came as a file can be put into Arrivals, and is from someone else until the owner says at the look that it is theirs.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
