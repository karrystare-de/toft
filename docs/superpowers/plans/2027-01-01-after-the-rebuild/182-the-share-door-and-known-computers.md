# 182: The share door and known computers

**What to build:** The plugin `toft-share`: this computer's key, the list of known computers, the door, and sending and fetching between two that know each other.

**Blocked by:** 168 A parcel for someone else

**Status:** ready-for-agent

**Design:** "The pieces", "On the wire" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `share.mark` makes a known computer mine (it asks, as logins may go there then) or someone else's; `share.rename` names this computer for others too. `share.fetch(dry_run=True)` says what is offered, or that nothing waits.
- [ ] The key is in the keyring, named after the certificate; on the disk it is only encrypted and for the moment in which `ssl` loads it. The certificate has no name of a person or computer.
- [ ] The door is closed at every start, opens on one private IPv4 address and port 53420, and closes at its time, with its sheet, when the address is gone, after sleep and with the console. Each tried with a clock and a tick that are handed in.
- [ ] TLS 1.3 alone, ALPN `toft-share/1`, no client certificate, no tickets. The caller leaves before its first byte when the key isn't the picked computer's. The listener checks the signature over `BIND`.
- [ ] A parcel goes only to the computer it was made for; another known one that asks gets nothing.
- [ ] Every limit of the table in "On the wire" has a test. Junk, cut-off, too long, too deep and out of turn end the connection with no answer.
- [ ] A parcel with logins is encrypted with a password that toft makes and sends inside TLS; no login lies readable on either disk.
- [ ] `share.new_key` says that the old key still counts elsewhere, and lists where.
- [ ] No test listens on another address than `127.0.0.1`, and none touches the real keyring. `spake2` is not needed yet.
- [ ] The console's server answers on `127.0.0.1` alone, as before (its own test stands).
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
