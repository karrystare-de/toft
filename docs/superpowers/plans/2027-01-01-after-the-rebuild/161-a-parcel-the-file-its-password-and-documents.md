# 161: A parcel: the file, its password, and documents

**What to build:** The first parcel from end to end, with documents and their pictures as its things: plan, export, look, take, in the terminal and a notebook.
The file's two forms, and the way a module says how its things are carried.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "The file", "Who knows how a thing is carried", "Taking in" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `ModuleSpec.carried` names, by artifact type, the version of its document and the hidden operations `needs`, `out` and `take`; the docs plugin has them. The architecture check holds.
- [ ] Without a password `NAME-DATE.toft.zip`, with one `NAME-DATE.toft`: AES-256-GCM in frames of 1 MiB, scrypt with a salt of its own, frames bound to their place, the last one marked. Moved, left out, cut off or changed by one bit: refused, each tried.
- [ ] The head is read without the rest: what, for whom, sizes, which toft. One that is too new is refused before anything is copied (`PARCEL_TOO_NEW`).
- [ ] The reader has caps for members, sizes, depth and ratio, and refuses a path that leaves its folder, a name that Windows reserves and two names that differ in case alone. A set of hostile files is in the tests.
- [ ] Ids stay. The same parcel taken twice does nothing the second time. `parcel.undo` puts what one take brought into the trash.
- [ ] A document with all its versions, pictures and links comes out equal, byte for byte where it has bytes.
- [ ] No password is in a run, a log, an error, the shell's history or a temp file. A kill at any step leaves no half parcel and no half-taken thing (`parcel.doctor` finds and clears what is left).
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
