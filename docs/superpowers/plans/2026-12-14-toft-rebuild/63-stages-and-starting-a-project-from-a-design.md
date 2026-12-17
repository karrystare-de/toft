# 63: Stages and starting a project from a design

**What to build:** Ideas, designs and projects move through one set of stages, and a move
never blocks: going ahead with open questions or an unfinished checklist only warns, with a
"Move anyway" button. From a design, "Start a project" makes a project of the right kind,
linked to the design by `implements`, moves the design to `building`, turns its open questions
into tasks of the project and writes the project's context package. `storage.context` writes
that package on request, so a project's coding agents get a read-only copy of what is linked
to it.

**Blocked by:** 39 Project lifecycle operations, 57 Tasks, 62 The design space

**Status:** ready-for-agent

**Design:** "Design space" (start a project from this design), "Artifacts (module
`artifacts`)" (stage), "The project template" (the context package), "Storage as the
Makefile", "Owner writes, classification and cross-catalog steps", ADR 0003

**Port from:** Nothing: new in toft. The project itself is made by `storage.create --kind
project`, ported in tickets 37 and 39.

## Acceptance criteria

- [ ] `artifacts.set_stage` moves an idea, a design or a project to any of `captured`,
      `researching`, `designed`, `building`, `validated`, `reusable`, `in_use` and
      `archived`, skipping or going back; a type without stages is refused with a hint.
      Moving to `archived` archives the artifact.
- [ ] Moving a design ahead with open questions or an unfinished review checklist succeeds and
      returns warnings that name them; the console shows them first with a "Move anyway"
      button. No stage move is ever refused for them.
- [ ] "Start a project" on the Design page proposes a project name made from the design's
      title in kebab case (lowercase, hyphens), which the owner can change, and lists the
      design's open questions as tasks, all ticked; the owner can untick any.
- [ ] Confirming it makes a project of the right kind with the connected template, links it
      to the design by `implements`, moves the design to `building`, makes the ticked tasks
      linked to the project, and writes the project's context package.
- [ ] `dry_run=True` lists the project, link, stage move and tasks it would make, and makes
      nothing.
- [ ] A name that is taken or invalid is refused before anything is made, with a hint. When
      making the project fails, the design's stage and links are unchanged and no task is
      made.
- [ ] `storage.context SCOPE` (S1) writes read-only copies of the project's linked designs,
      documents and decisions, and its open tasks with their descriptions, into the project's
      git-ignored `.toft/docs/`, got from `docs` and `work` through child dispatch. Running it
      again refreshes them, and toft never reads them back.
- [ ] `storage.context` refuses a scope that is not a project, a runtime included, with
      `NOT_A_PROJECT`, and writes no secret into the project's files.
- [ ] Every operation here takes `--json`, and every expected error has a hint.
- [ ] Matches the approved mockup (the existing mockup for screen 18).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).
