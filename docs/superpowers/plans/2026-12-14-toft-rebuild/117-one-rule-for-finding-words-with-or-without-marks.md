# 117: One rule for finding words, with or without marks

**What to build:** "doi soat don hang" finds "Đối soát đơn hàng" everywhere: in every search,
every filter of a list and every highlight.

**Blocked by:** 63 Stages and starting a project from a design, 98 Use here: personal items in a
tenant

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Artifacts (module `artifacts`)", "Documents"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 3.

## Acceptance criteria

- [ ] One function in `toft.core.search` folds a text (no marks, `đ` as `d`, any case), and one
      in the console does the same; a test holds both to one table of cases, Vietnamese typed
      composed and decomposed included.
- [ ] Artifacts, documents, queries, tasks and every filter use it; words are found in any
      order.
- [ ] A hit that has the marks as they were typed comes before one that has not.
- [ ] The search indexes are built again once, each by a step of its catalog; a level with
      100,000 documents says how far it is, and a kill in the middle leaves a catalog that
      opens.
- [ ] What is lit up in a result is the word of the text, marks and all.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `core/search.py` `without_accents` keeps `đ` on purpose today; unicode61 finds
  nothing for "doi soat". `TasksPage.vue`, `LakesPage`, `GraphPage`, `scopes.ts` and `marks.ts`
  only lower the case.
- One way for each catalog: an older toft can't open it afterwards. The PR says so.
