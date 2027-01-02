# 201: Tryouts in the terminal

**What to build:** The plugin `toft-tryout`: small Python files without a name, kept as they are typed. Make one, write it, list them, show one, run it, throw it away and bring it back.

**Blocked by:** 200 Storage runs one file

**Status:** ready-for-agent

**Design:** "What a tryout is" and "A run" (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] The plugin is built as `plugins/README.md` says: a light part, a catalog of its own, the scope it owns. Each tryout is a folder with `try.py`, `inputs/` and `outputs/`.
- [ ] A tryout is called by its first comment, else by its first line of code, as it is now. Two may be called the same. One that is empty is not kept once it is left.
- [ ] What is typed is kept by the rule for two writers that documents have: a kill between two letters loses at most what came after the last one that was kept, and a file that VS Code saved meanwhile is neither lost nor written over.
- [ ] A package is added to the file's own block and taken out of it, with a version or without, and the rest of the file stays as it was to the last byte. A block that was typed by hand is understood, and a broken one is named and left alone.
- [ ] One runs at a time in each level. A second is refused, with the name of the one that runs. A run ends by itself after 10 minutes, which the plugin's config can change.
- [ ] To the trash and back, for 30 days, with its files. One that runs is not thrown away: the error says how to stop it. What was typed is deleted by nothing else, however old: a test sets the clock a year on.
- [ ] What a run wrote to `outputs/` goes 30 days after that run. What the owner put into `inputs/` stays.
- [ ] No word of a tryout is in run history, a log of toft's or an error, and none is in the search of Knowledge, the graph, the inbox or any list of artifacts. A search of its own finds words in all of them.
- [ ] Personal and each tenant have their own; a tenant reads Personal's and runs none of them, and sees nothing of another tenant's. An archived one shows them and runs none. Global has none.
- [ ] A backup has them, without what uv can make again, and a restore brings them back. A whole tenant's parcel has them when it stays the owner's own, and never when it goes to someone else.
- [ ] `GLOSSARY.md` has **Tryout**, and says what it is not: a project, a notebook, the Scratch page.
- [ ] The README, the help text and the designs where this makes them false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
