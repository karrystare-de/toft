# 138: Finding in documents and moving around

**What to build:** A document opens at the words that were looked for, what is used daily is
pinned, and lists of documents are worked on many at once.

**Blocked by:** 58 The editor's full QoL, 113 One set of keys, and F1 shows them, 117 One rule
for finding words, with or without marks

**Status:** done

**Design:** "The editor" (Finding and moving around), "One set of keys", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 23, 24, 25,
26, 27, 29; split from 58.

## Acceptance criteria

- [x] A hit opens the document at the first match, with all of them lit up until Esc; the same
      from Ctrl+K.
- [x] Ctrl+F on a document, a log or a design goes into the text and opens its find, wherever
      the focus was.
- [x] The Knowledge home finds in texts too: those whose text has the word stand under those
      whose title has it, each with its line.
- [x] One Pin button with one key on every document, query, table, pipeline, task, project and
      preset; pinned and recently opened things stand on the Knowledge home, in place of
      "Recently changed", and in Ctrl+K.
- [x] The daily log has a day field and a small month in which the days that have a log are
      marked.
- [x] Saved views, an outline beside long documents, focus mode, and two documents side by side.
- [x] Nested tags (`oracle/performance`) are suggested as they are typed. Lists offer bulk tag,
      change kind and archive; each takes `dry_run=True`, and the change has a notice with Undo.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `openAt` in `fresh.ts` hands a heading to the next page already.
  `artifacts/views.py` pins any artifact by id; the console's only Pin is in `SavedViews.vue`.
  `DailyPage.vue` shows eight days.
- 2026-12-28, what the next tickets need to know: every way to a place in a text is `goAnd` of
  `editor/sight.ts`, and what changes the size of a text's box goes through `stayPut`, so that the cursor's
  line stays. A link to a hit is made with `atWords` (`sought.ts`), and the server and the page find its
  line by one rule (`console/tests/found.json`). One document on both sides has one keeper (`keeper.ts`):
  ask it, never the editor, for the text that is typed, and `about()` for what the document is before a page of
  it has an answer. A new page of a thing takes its Pin from `PinButton`
  and `useVisit`. What stands at the foot of the window calls `useFoot` (`foot.ts`), and rows and notices
  keep clear of it.
- 2026-12-28, not done here: a query found by its SQL, a task by its description and a library file by its
  text open without their words lit; two documents are compared by eye, as "Compare" is of two versions of
  one; and ticks stand on the Knowledge home and on Artifacts only.
