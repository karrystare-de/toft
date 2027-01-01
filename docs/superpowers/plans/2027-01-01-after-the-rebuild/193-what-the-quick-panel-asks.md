# 193: What the quick panel asks

**What to build:** The operations behind the quick panel: one search over five kinds, what was used last, and a short look at a table.

**Blocked by:** 155 Pages seen and pinned

**Status:** ready-for-agent

**Design:** "The quick panel" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] One search over saved queries, profiles, tables, presets and tools of a level, with the kind as a filter; under 100 ms with 5,000 things. Each kind's module answers for its own, by child dispatch.
- [ ] What was used last in the panel is a list for each level, by kind, kept beside Recent and not in it. Copying a password is a use, and the list says nothing but the profile.
- [ ] A lake table's columns with types, rows, size, last write and first 20 rows come in one answer.
- [ ] A saved query runs from outside its page with at most 100 rows back, and can be stopped.
- [ ] No answer holds a password, an address with a login in it, or what was typed for a parameter marked secret.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
