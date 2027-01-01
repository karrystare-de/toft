# 190: Spell help in documents alone

**What to build:** Every field of the console says that the browser's spell help is off, but for the editor where a document is written. Edge, as it comes, sends something to
Microsoft while one types in any other.

**Blocked by:** nothing

**Status:** done

**Design:** "The browser's spell help" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: the fields are toft's own.

## Acceptance criteria

- [x] `spellcheck="false"` is on every `input`, `textarea` and editable element of the console, and on the box for SQL. A test reads every `.vue` and `.ts` file and names one without it.
- [x] The editor has it on for documents, designs, the daily log and, once 177 is there, the Notepad. Every other text that the editor is used for has it off.
- [x] JupyterLab's own fields are named in the README as what toft does not decide.
- [x] In Edge with its default settings nothing is asked for outside toft's address while one types in a capture, a task, a query and the search (tried with every way out closed and written down).
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- **The attribute stands once, on `<html>` in `console/index.html`, and not on each field.** Every field inherits it, one in an editor's shadow tree
  too (CodeMirror's own find), so the next one can't forget it. Tried in Edge 159 with plain pages: `input` (text and search), `textarea` and an
  editable element, in the page and in a shadow tree. Off at the root held for all of them, as it did on an `input` and a `textarea` itself. So the
  test reads `index.html` and every `.vue` and `.ts` file, and names a place that says anything else. The fields that said it before still do.
- The editor asks for it by `spells`, which `EditorBox.vue` alone gives: documents, designs and the daily log. Templates and a project's README
  are off now. 177 gives `spells: true` for the Notepad, and adds its file to the line in `console/tests/fields.test.ts`.
- **What Edge asked for** (a new profile, its own settings, every way out closed and written down; eleven fields, three runs before and after, two with no
  typing). Before: `editor.svc.cloud.microsoft` while one typed in Find a task, Search queries, a template and a document; a plain `textarea` also
  `turing-writingassistance.edge.microsoft.com`, once a letter. A capture, a new task, SQL and the search were off already. After: a document
  alone. What Edge does by itself goes on with nobody typing: its updates, its account.
- **One thing is left, and is no spell help:** at each step of a page's history Edge opens a connection to its search engine (`www.bing.com`), with no
  request in it. Find a task and the search make such a step as one types. It comes the same when a script makes the step and nobody types.
