# 190: Spell help in documents alone

**What to build:** Every field of the console says that the browser's spell help is off, but for the editor where a document is written. Edge, as it comes, sends something to
Microsoft while one types in any other.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "The browser's spell help" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the fields are toft's own.

## Acceptance criteria

- [ ] `spellcheck="false"` is on every `input`, `textarea` and editable element of the console, and on the box for SQL. A test reads every `.vue` and `.ts` file and names one without it.
- [ ] The editor has it on for documents, designs, the daily log and, once 177 is there, the Notepad. Every other text that the editor is used for has it off.
- [ ] JupyterLab's own fields are named in the README as what toft does not decide.
- [ ] In Edge with its default settings nothing is asked for outside toft's address while one types in a capture, a task, a query and the search (tried with every way out closed and written down).
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
