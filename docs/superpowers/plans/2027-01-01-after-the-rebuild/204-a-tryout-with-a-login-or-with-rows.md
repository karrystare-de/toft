# 204: A tryout with a login, or with rows to work on

**What to build:** A profile of the vault can be given to one tryout, and the rows of a saved query or of a lake table can be put into its `inputs/`.

**Blocked by:** 201 Tryouts in the terminal, 202 The Tryouts page

**Status:** ready-for-agent

**Design:** "What else holds" (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`)

**Mockup:** https://claude.ai/artifact/SjZcnG6VfwBKUHa5vCd58t (private, the owner's), once 199 says that it is approved

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] A login is approved for one tryout, by the rules of `storage.approve_secrets`, and reaches the file as the variables that a project gets, only in a run that toft starts. Another tryout, and a copy of this one, have none.
- [ ] One of production asks at each run, on the page and in the terminal. The page says that the code can change data and that toft doesn't look into it.
- [ ] When the file changes after the yes, toft does not ask again, and the page says so. A profile that was changed, archived or moved to another environment is asked about again.
- [ ] The login stands in no log, no history, no error, no document that was made of the tryout, and not in the file. A test prints it in each way that the tests of a task's secrets have.
- [ ] Rows come in as a Parquet file, with the types they had, through the operation that fetches them today. The page says how many there are and that they are a copy.
- [ ] More than 1 GB is asked about first. Rows of a stricter class than the level's files may hold are refused, as elsewhere.
- [ ] The README, the help text and the designs where this makes them false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
