# 120: Queries keep what was typed

**What to build:** Edited SQL, and the text of a new query, are kept as they are typed; a query
remembers its profile and its values.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "What the screen review settled", "query (`toft-query`)", "The Queries screen's
cursor"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 2, 36.

## Acceptance criteria

- [x] `query.draft` keeps one draft for each query and one for the new query, unrecorded, two
      seconds after the last letter; saving or throwing it away drops it, and that has Undo.
- [x] A reload, a crash and a restart bring the text back, marked as not saved; two tabs on one
      query never overwrite each other in silence.
- [x] A text that holds a credential is not kept, and the page says so.
- [x] The profile, the batch size and the kind of each value are kept with the query; the values
      themselves stay in the page's memory, as a run form's do. A date value offers today and
      yesterday.
- [x] A backup has the drafts, promote and "Use here" leave them out, and an archived tenant
      refuses them.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/src/screens/queries/drafts.ts` keeps them in the page's memory;
  `RunCard.vue` holds profile, values and kinds itself. `docs.draft` is the model.
- 2026-12-25: built. The drafts are rows of the query plugin's catalog (its migration 3).
  `query.draft OF` takes what it is a draft of: a query's id, or `new`; a Scratch page (ticket 123)
  adds a word of its own. The rule of two writers is `toft.dispatch.writing` now, for documents,
  queries and ticket 119. `query.remember` keeps the profile, the rows at a time and the kinds.
