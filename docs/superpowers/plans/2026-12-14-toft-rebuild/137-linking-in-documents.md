# 137: Linking in documents

**What to build:** The editor's comforts for links: what is mentioned, where, and what is
broken.

**Blocked by:** 58 The editor's full QoL

**Status:** ready-for-agent

**Design:** "The editor" (Linking), "Artifacts (module `artifacts`)"

**Port from:** Nothing: new in toft. Split from 58.

## Acceptance criteria

- [ ] `[[` suggests every artifact by name (personal's with the `personal:` prefix inside a
      tenant) and offers to create a document when nothing matches. Suggestions record no run.
- [ ] Backlinks each show the sentence around the link; unlinked mentions (this document's name
      in plain text elsewhere) can be linked in one click, with Undo.
- [ ] Links show a preview on hover and on a key; a list of broken links offers suggested fixes.
- [ ] The side panel shows a local graph.
- [ ] Matches the approved mockup (the existing mockup for screen 10).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: These were ticket 58's; it was split on 2026-12-25.
