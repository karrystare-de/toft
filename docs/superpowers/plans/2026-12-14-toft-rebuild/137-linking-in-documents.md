# 137: Linking in documents

**What to build:** The editor's comforts for links: what is mentioned, where, and what is
broken.

**Blocked by:** 58 The editor's full QoL

**Status:** done

**Design:** "The editor" (Linking), "Artifacts (module `artifacts`)"

**Port from:** Nothing: new in toft. Split from 58.

## Acceptance criteria

- [x] `[[` suggests every artifact by name (personal's with the `personal:` prefix inside a
      tenant) and offers to create a document when nothing matches. Suggestions record no run.
- [x] Backlinks each show the sentence around the link; unlinked mentions (this document's name
      in plain text elsewhere) can be linked in one click, with Undo.
- [x] Links show a preview on hover and on a key; a list of broken links offers suggested fixes.
- [x] The side panel shows a local graph.
- [x] Matches the approved mockup (the existing mockup for screen 10).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: These were ticket 58's; it was split on 2026-12-25.
- 2026-12-27: What shows each criterion. The calls are in the design, "Links as you write".
  1. Names and the new note: `tests/unit/artifacts/test_linkable.py` (every type, `personal:`, no other
     tenant, no run), `console/tests/linknames.test.ts` and `naming.test.ts`. 55 to 110 ms with 20,000
     artifacts.
  2. Backlinks: `test_backlinks.py`, `console/tests/links.test.ts`. Unlinked mentions:
     `test_plain_words.py`, `test_unlinked.py`, `console/tests/unlinked.test.ts` (one click, refused once the
     text is another, Undo). 190 to 300 ms with 5,000 documents.
  3. The preview: `test_first_lines.py`, `test_previews.py`, `console/tests/peek.test.ts` and
     `looking.test.ts`. Broken links: `test_broken_links.py`, `test_near_names.py`,
     `console/tests/broken.test.ts` and `stands.test.ts`. 20 ms without one, 0.2 s with two, 0.9 s with 200.
  4. The local graph is there since ticket 54, and shows what is linked here at once (seen in Edge).
  5. Looked at in Edge at 1440 and 1024 wide beside the board of screen 10. Two things differ: the board
     has no broken links, so they are in its Links panel; and its preview says "Ctrl+click opens beside", which
     nothing does yet: Ctrl+click in a text opens the link here, as before.
  6. The READMEs of the console, of docs and of artifacts, the design and the glossary.
- 2026-12-27: After two reviews. A place is changed only when it is known to be that one, and every link that a
  text had is there still (`test_plain_words.py`, `test_unlinked.py`). The board's foot under the `[[` list is there.
  Mentions by an alias are not: a document has none, and in plain words a former title mostly means
  something else by now. Broken links of a text with 3,000 links to sections: 0.9 s (it was 15 s).
