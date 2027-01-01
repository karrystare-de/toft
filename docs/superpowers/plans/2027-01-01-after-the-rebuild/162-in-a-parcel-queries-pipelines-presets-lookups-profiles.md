# 162: In a parcel: queries, pipelines, presets, lookups, profiles

**What to build:** Each of these kinds says what it needs, writes itself as a document and takes one in. What a need needs comes too, until nothing new comes.

**Blocked by:** 161 A parcel: the file, its password, and documents

**Status:** ready-for-agent

**Design:** "What is in one", "Who knows how a thing is carried" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] A pipeline brings its queries, lookups, profiles (settings alone) and `runtime.toml`, and names the lake tables it reads; all revisions come along.
- [ ] What a thing is only linked to is offered, one step, and never ticked by itself. What personal's thing is named by a tenant's comes as a thing of its own, and is named as that.
- [ ] **A profile is never a new version of one that is here and never gets a login that is here**: it arrives as "needs a login". A parcel with the id of my profile and another host: no stored login goes there (tried with a fake driver that says what it was given).
- [ ] Logins go only into a parcel "for me" with a password, and are taken into the keyring with the thing, or not at all.
- [ ] Nothing that came runs, and a job or preset that came is not due at once.
- [ ] Each kind: out, into another home, out again: the two parcels hold the same.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
