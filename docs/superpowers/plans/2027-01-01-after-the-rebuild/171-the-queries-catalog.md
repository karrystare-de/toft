# 171: The Queries catalog

**What to build:** The saved queries as a catalog, in place of today's list; Scratch becomes the second tab.

**Blocked by:** 152 The mockups of January approved, 158 A saved query over lake tables, 159 A query's rows into a lake table

**Status:** ready-for-agent

**Design:** "Queries, as a catalog" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] The filter goes over name, tags, description and SQL, with the keys that every list has; tags are chips; sorted by last run, name or most used; pinned first.
- [ ] Walking the list with the arrows changes the right side and runs nothing. With 2,000 queries a step takes under 50 ms.
- [ ] Right: description, SQL in colours, parameters with what was typed last, what it runs on, who uses it, the last five runs with rows and time.
- [ ] Alt+R runs it and its rows show there. Before that the place says when it ran last; no row of an earlier run is kept.
- [ ] What was typed for a parameter is kept for this query, never one that is marked secret, and never in run history.
- [ ] Every act of the design is there by key and in the menu, for several where it says so. "Save rows as a table…" is on a query over the lakes, and on Scratch.
- [ ] Both old addresses still lead there. Share is there once 170 is built.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
