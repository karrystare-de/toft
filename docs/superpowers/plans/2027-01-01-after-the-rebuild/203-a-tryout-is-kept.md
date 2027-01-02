# 203: A tryout is kept: as a project, or written up

**What to build:** Two ways out: a project of kind `experiment` with the file, its packages and its inputs, and a document with the code, the packages, what it printed and what was learned.

**Blocked by:** 201 Tryouts in the terminal, 202 The Tryouts page

**Status:** ready-for-agent

**Design:** "Kept, or thrown away" (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`)

**Mockup:** https://claude.ai/artifact/SjZcnG6VfwBKUHa5vCd58t (private, the owner's), approved

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] *Make it a project* goes through `storage.create`. The project runs the file by its `run` task and gets the same output as the tryout did. The packages are its dependencies, with the versions that were asked for.
- [ ] A name that is taken is refused before anything is made. When a step fails, no half project is left, and the tryout is as it was.
- [ ] *Write it up* goes through the docs plugin. What looks like a login is hidden in the code and in the output first, by the code that hides it elsewhere. Output of more than 200 lines is cut in the middle, and the document says so.
- [ ] *Write it up* asks for the title and for what was learned. The code and the output can each be left out.
- [ ] The tryout stays in the list and links to what it became, and the project or document links to the tryout. When either goes, the other says so and works.
- [ ] A login is never carried along: the new project asks for its own.
- [ ] Each is one run with one Undo. Both work in the terminal and on the page, as the approved boards show them.
- [ ] The README, the help text and the designs where this makes them false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
