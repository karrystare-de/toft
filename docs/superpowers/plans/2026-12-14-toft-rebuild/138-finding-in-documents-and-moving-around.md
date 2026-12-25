# 138: Finding in documents and moving around

**What to build:** A document opens at the words that were looked for, what is used daily is
pinned, and lists of documents are worked on many at once.

**Blocked by:** 58 The editor's full QoL, 113 One set of keys, and F1 shows them, 117 One rule
for finding words, with or without marks

**Status:** ready-for-agent

**Design:** "The editor" (Finding and moving around), "One set of keys", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 23, 24, 25,
26, 27, 29; split from 58.

## Acceptance criteria

- [ ] A hit opens the document at the first match, with all of them lit up until Esc; the same
      from Ctrl+K.
- [ ] Ctrl+F on a document, a log or a design goes into the text and opens its find, wherever
      the focus was.
- [ ] The Knowledge home finds in texts too: those whose text has the word stand under those
      whose title has it, each with its line.
- [ ] One Pin button with one key on every document, query, table, pipeline, task, project and
      preset; pinned and recently opened things stand on the Knowledge home, in place of
      "Recently changed", and in Ctrl+K.
- [ ] The daily log has a day field and a small month in which the days that have a log are
      marked.
- [ ] Saved views, an outline beside long documents, focus mode, and two documents side by side.
- [ ] Nested tags (`oracle/performance`) are suggested as they are typed. Lists offer bulk tag,
      change kind and archive; each takes `dry_run=True`, and the change has a notice with Undo.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `openAt` in `fresh.ts` hands a heading to the next page already.
  `artifacts/views.py` pins any artifact by id; the console's only Pin is in `SavedViews.vue`.
  `DailyPage.vue` shows eight days.
