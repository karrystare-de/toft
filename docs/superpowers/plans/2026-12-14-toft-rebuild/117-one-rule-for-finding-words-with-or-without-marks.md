# 117: One rule for finding words, with or without marks

**What to build:** "doi soat don hang" finds "Đối soát đơn hàng" everywhere: in every search,
every filter of a list and every highlight.

**Blocked by:** 63 Stages and starting a project from a design, 98 Use here: personal items in a
tenant

**Status:** done

**Design:** "What the screen review settled", "Artifacts (module `artifacts`)", "Documents"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 3.

## Acceptance criteria

- [x] One function in `toft.core.search` folds a text (no marks, `đ` as `d`, any case), and one
      in the console does the same; a test holds both to one table of cases, Vietnamese typed
      composed and decomposed included.
- [x] Artifacts, documents, queries, tasks and every filter use it; words are found in any
      order.
- [x] A hit that has the marks as they were typed comes before one that has not.
- [x] The search indexes are built again once, each by a step of its catalog; a level with
      100,000 documents says how far it is, and a kill in the middle leaves a catalog that
      opens.
- [x] What is lit up in a result is the word of the text, marks and all.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `core/search.py` `without_accents` keeps `đ` on purpose today; unicode61 finds
  nothing for "doi soat". `TasksPage.vue`, `LakesPage`, `GraphPage`, `scopes.ts` and `marks.ts`
  only lower the case.
- One way for each catalog: an older toft can't open it afterwards. The PR says so.
- 2026-12-26, the rule: a Latin letter loses its marks, `đ` is `d`, `ß` is `ss`, in any case; any other
  letter is itself. `folded` in `toft.core.search` and in `console/src/marks.ts`, one table of cases
  in `console/tests/words.json`. A wrong mark still finds (`đồi` finds `đối`), after what has it as it was
  typed. A word typed without marks asks for none, so today's order holds. A tone in its old or new
  place (`hoà`, `hòa`) counts as the same. A filter of a list keeps the list's own order.
- 2026-12-26, how the index learns `đ`: A, plain SQL replaces the letter as a text goes into the index;
  B, a search asks for both letters. A is taken: the index is as large and as quick as before, while B
  asks 16 questions for a word with four `d`. A costs one step of each catalog.
- 2026-12-26, what comes first: documents have a second index, of the words with their marks (33 MB for
  100,000 documents, beside 557), as reading the texts of 94,000 hits took 8 s against 0.25 s. The other
  catalogs look at the rows that they found.
- 2026-12-26, the steps, for 100,000 documents of 349 MB: documents 42 s, 557 to 591 MB; artifacts 4 s;
  5,000 queries 1 s, 16 to 26 MB; 5,000 lookups 0.3 s. A terminal hears how far it is once a second. In the
  console the first search of such a level says "Looking…" until then. A second toft waits a minute, says
  for what, and is then told to try again.
- 2026-12-26: the artifacts catalog's step is number 8, after ticket 119's, which has a place for what is
  typed and not saved. Those texts are in no search index.
- 2026-12-26: `toft runs find` is ticket 127's: its branch has the same rule under other names, and who
  comes second leaves one of the two. The editor's own find is not touched, as it replaces too.
- 2026-12-26, after the review: the new indexes have names of their own (`artifacts_words`,
  `documents_words`, `query_words`, `lookups_words`), so an old one with a damaged page can stay where it
  is and the level opens. A damaged page of the rows leaves the catalog without an index. When the file's
  list of empty pages is damaged no step can write, and the refusal says so and how to restore the level.
- 2026-12-26, after the review: a word without a letter or a digit asks for nothing. On the Search page
  what is called so stays before what says so, each with the typed marks first: the answers of the two
  searches don't say which hits have them.
- 2026-12-26, for later: an index whose data was overwritten but still reads answers nothing, in silence.
