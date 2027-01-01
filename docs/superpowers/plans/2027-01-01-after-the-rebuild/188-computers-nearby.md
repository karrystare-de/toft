# 188: Computers nearby

**What to build:** The small message every 2 seconds while Receive is on or a sheet waits, and the tiles that come from it. It may wait: an address that is typed once
does the work where the network passes nothing on.

**Blocked by:** 186 The Share sheet

**Status:** ready-for-agent

**Design:** "Finding each other" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Only who can be reached says so. An open sheet listens and sends nothing.
- [ ] A message is at most 512 bytes and has name, port and half of the key's SHA-256, and nothing of a tenant.
- [ ] A tile reads "known" only after a connection has shown the key. A false message with a known half key changes no address that is kept.
- [ ] At most 30 tiles, whatever is sent; junk is dropped. Nothing is ever connected to because of a message.
- [ ] The sheet never says that nobody is there.
- [ ] No test sends to the network: the socket is handed in.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
