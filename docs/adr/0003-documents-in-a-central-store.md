---
status: accepted
---

# Documents live in a central store, not in project folders

Designs, decision records, meeting notes, runbooks and how-tos live in toft's central
document store and are linked to the work they are about. Adding a file copies it into the
store (it moves only when asked), and from then on the store's copy is the document. A project
keeps only the files its own tools need: README, AGENTS.md or CLAUDE.md, CHANGELOG, LICENSE.

We chose this so that code tools never pick up documents by accident, documents never get lost
in a nested folder, and there is one place to search them across every project.

The cost is the usual docs-as-code habit: a design no longer sits next to its code or changes
in the same commit, and a project's git history does not hold its design history. A coding
agent inside a project cannot reach the store, so on request toft places read-only copies of
the project's linked documents in a git-ignored `.toft/docs/` folder and refreshes them when
asked. It never reads them back: an edit to a copy is lost.
