# 202: The Tryouts page

**What to build:** A tab of Projects, after G: D T. The list on the left, the file on the right, and under it what it printed.

**Blocked by:** 199 The mockup of Tryouts approved, 201 Tryouts in the terminal

**Status:** ready-for-agent

**Design:** "The page" (`docs/superpowers/specs/2027-01-02-python-tryouts-design.md`)

**Mockup:** https://claude.ai/artifact/SjZcnG6VfwBKUHa5vCd58t (private, the owner's), once 199 says that it is approved

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] It looks as the approved boards, in light and dark and at 1,024 px, and is used by keyboard alone. The keys stand in `console/src/acts.ts` and in the design's tables.
- [ ] From any page to a line of Python that ran: G D T, type, Ctrl+Enter. No name is asked for, and no form.
- [ ] The editor is the one that SQL and documents have, with Python's colours. It has no completion, no second file and no debugger.
- [ ] The line of packages and the block in the file are one thing: what changes in one shows in the other. The block is folded until it is opened.
- [ ] When an import fails, the page shows the package's name in a field and adds it only by a press. Where the package is called otherwise than the import (`yaml`, `PIL`, `sklearn`, `cv2`), it proposes the right one; where toft doesn't know, it says so.
- [ ] What is printed comes as it is printed. 100,000 lines don't make the page slow. Stop ends the run, and the page says of a run that is over how it ended.
- [ ] A reload, another tab and a console that was started again find the text, the run that goes on and what it printed.
- [ ] *Open in VS Code* opens the folder. What is saved there shows on the page; when both changed, the page shows both and asks, as a document does.
- [ ] ADR 0009 says that the console edits one small file of Python, why, and where that ends. The non-goal in the first design and ADR 0005 point to it.
- [ ] Ctrl+K finds a tryout by its name, and a pin (Alt+.) holds one.
- [ ] The README, the help text and the designs where this makes them false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
