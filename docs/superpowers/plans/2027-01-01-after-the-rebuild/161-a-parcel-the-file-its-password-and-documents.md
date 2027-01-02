# 161: A parcel: the file, its password, and documents

**What to build:** The first parcel from end to end, with documents and their pictures as its things: plan, export, look, take, in the terminal and a notebook.
The file's two forms, and the way a module says how its things are carried.

**Blocked by:** nothing

**Status:** done

**Design:** "The file", "Who knows how a thing is carried", "Taking in" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] `ModuleSpec.carried` names, by artifact type, the version of its document and the hidden operations `needs`, `out` and `take`; the docs plugin has them. The architecture check holds.
- [x] Without a password `NAME-DATE.toft.zip`, with one `NAME-DATE.toft`: AES-256-GCM in frames of 1 MiB, scrypt with a salt of its own, frames bound to their place, the last one marked. Moved, left out, cut off or changed by one bit: refused, each tried.
- [x] The head is read without the rest: what, for whom, sizes, which toft. One that is too new is refused before anything is copied (`PARCEL_TOO_NEW`).
- [x] The reader has caps for members, sizes, depth and ratio, and refuses a path that leaves its folder, a name that Windows reserves and two names that differ in case alone. A set of hostile files is in the tests.
- [x] Ids stay. The same parcel taken twice does nothing the second time. `parcel.undo` puts what one take brought into the trash.
- [x] A document with all its versions, pictures and links comes out equal, byte for byte where it has bytes.
- [x] No password is in a run, a log, an error, the shell's history or a temp file. A kill at any step leaves no half parcel and no half-taken thing (`parcel.doctor` finds and clears what is left).
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

What the tickets after this one find, and what was left to them:

- A module has its things carried by four hidden operations, not three: `back` takes back what a take brought. docs'
  `parcels.py` is the example, and `toft.dispatch.carried` says what each gives.
- 165: a thing that is here and is not the same stays as it is (`other`), from whomever it comes, and a taken name refuses the
  whole take until `names` gives another.
- No take looks into another tenant *(owner, 2 January 2027)*. So the same id can be in two levels of one toft, each with a thing of
  its own. One that was made in another tenant warns (`PARCEL_FROM_ANOTHER_TENANT`, *(owner, 2 January 2027)*).
- 166: an archived tenant is read-only, and an export writes into its catalog which half file is its own, so it can't be
  exported yet.
- 168: for someone else nobody looks through the texts yet. The plan and the export warn of it (`NOT_LOOKED_THROUGH`).
