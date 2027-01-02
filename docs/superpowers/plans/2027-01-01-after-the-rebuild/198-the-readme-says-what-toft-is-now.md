# 198: The README says what toft is now

**What to build:** The main `README.md` tells a newcomer what toft can do today and where it is going. It says how to install toft as of 2 January 2027, but what toft does as of December: nothing of January's work is in it, and it
links the first design alone.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "What is added, in four parts" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: words alone.

**Files:** `README.md`; this plan (who looks at the README again). The READMEs of the parts have their own words already (`src/toft/console/README.md`, `plugins/toolkit/README.md`) and stay as they are.

**Why:** On 2 January 2027 the owner had toft judged by a reader who had the README and the first design. They took search for thinner than it is, and knew nothing of the Notepad, the Queries catalog, the quick panel or parcels. Whoever begins
with the README reads the same.

**Risk:** low. `tests/unit/test_readme.py` runs what the README shows, and keeps it under 250 lines. It has 249, so what comes in takes the place of something: shorten first, and leave the limit as it is.

## Acceptance criteria

- [ ] What is on `main` from January and a person meets is named, each in a few words with a link to where it is explained: Pinned and Recent, a kit as a zip, a saved query over the lakes, a query's rows as a version of a lake table.
- [ ] It says what Search finds: names, descriptions and tags, the text of documents, the SQL of saved queries, the descriptions of tasks, the columns of lake tables. Each is tried before it is written.
- [ ] "Change toft" links January's two designs and this plan, and one or two sentences say what is being built. Nothing that isn't on `main` is told as if it were there.
- [ ] "What toft does not do" is true as it stands. "No other users" is changed by the ticket that opens the share door (182), not here.
- [ ] The README stays under 250 lines, with the limit untouched, and what it shows still runs.
- [ ] The plan names, for parts 2, 3 and 4, the ticket that looks at the main README again, so that it doesn't fall behind a second time.
- [ ] This ticket's status is set (`Status: done`, criteria ticked).

## Comments
