# 165: Names that are taken, and what came home changed

**What to build:** What happens when a name or an id is here already, for things of mine and of someone else's, and one list that shows it before it is done.

**Blocked by:** 162 In a parcel: queries, pipelines, presets, lookups, profiles, 163 In a parcel: tasks, initiatives, templates, library files, notebooks, 164 In a parcel: lake tables and projects

**Status:** ready-for-agent

**Design:** "Taking in" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Every row of the table there is a test: not here, the same, newer from me, changed on both sides, and from someone else.
- [ ] Who it is from is taken from how it came, never from what the file says: a file without a password is someone else's until the owner says at the look that it is theirs.
- [ ] **From someone else nothing that is here is changed by default.** "As a new version of mine" is a choice for one thing at a time, with the difference and what uses it. My pipeline sent back with one step changed: mine still runs as it was.
- [ ] Another name goes through presets, pipelines, rules, links and documents that came along. In a notebook or a project's code it can't, and says where the old name stands.
- [ ] A query, preset or pipeline from someone else names no profile of mine until I pick one, with its host and environment shown.
- [ ] One run does all or nothing, and its Undo also puts the old version back on top of what was changed.
- [ ] A day's log from someone else always comes as a note, also on a day that has no log here, and whatever kind it says it is *(call)*: `toft docs daily` never opens theirs as mine.
- [ ] What came from someone else keeps "from NAME, DATE, not run here yet", and its first run asks once with what it reaches: profile, host, tables it writes.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- The criterion that refused a thing whose id is in another tenant of this toft (`PARCEL_OF_ANOTHER_TENANT`) is dropped: no take
  looks into another tenant *(owner, 2 January 2027)*, so toft can't tell.
- A parcel of mine that was made in one tenant and is taken into another warns, and goes on (`PARCEL_FROM_ANOTHER_TENANT`, *(owner,
  2 January 2027)*, built in 161). The one list that this ticket makes keeps that warning above it.
