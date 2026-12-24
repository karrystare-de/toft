# 62: The design space

**What to build:** The owner designs what they will build inside toft. A design is a document
of kind design, made from one of five templates, with its sections and live Mermaid diagrams.
Every version is kept, any two can be diffed, and the owner marks the version agreed on as the
baseline. Each template brings a review checklist, ticked on the design page. The console gets
the Design library (screen 16), New design (screen 17) and the Design page (screen 18).

**Blocked by:** 51 Documents, 111 The Knowledge home and the document page

**Status:** done

**Design:** "Design space", "Documents", "Artifacts (module `artifacts`)" (toft writes the
links it knows), "Personal, tenant and global", "Screens"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] New design (screen 17) offers the system, data pipeline, API, data model and decision
      record templates. The design is a document of kind design with the sections context,
      goals and non-goals, options with a trade-off table, the decision, interfaces and
      contracts, diagrams, risks and failure modes, and open questions.
- [x] Mermaid diagrams (context, component, sequence, data flow, ER, state) are text inside the
      design and drawn live on the Design page; a changed diagram diffs as text. There is no
      PlantUML and no freehand board.
- [x] Every version of a design is kept and any two can be diffed. The owner marks one version
      as the baseline; marking another moves it, and the Design page shows which one it is.
- [x] Each template has its own review checklist (security, failure handling, operability,
      ...), ticked on the Design page; each tick is a recorded change.
- [x] The Design library (screen 16) lists every design, filtered by stage, project and level,
      showing each design's baseline and its checklist progress.
- [x] Turning an idea into a design makes a design linked `derived_from` the idea, written by
      toft.
- [x] From a tenant session, personal's designs show read-only, and changing one is refused
      with `PERSONAL_READ_ONLY`.
- [x] Design operations take `--json` from the CLI, every expected error has a hint, and
      loading the three screens records no run.
- [x] Matches the approved mockups (the existing mockups for screens 16, 17 and 18).
- [x] The plugin's README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, from ticket 56: the approved Templates screen (14) edits one template a kind, and a
  design has five here. Settle it with ticket 61: whichever is built first says how the other is
  reached.
- 2026-12-24: settled here. A template is found by its name: `system`, `data pipeline`, `api`,
  `data model`, `decision record`, and every other kind's by the kind's own name. `docs.templates`
  lists all of them, with each one's sections and checklist, and `docs new --template NAME` starts
  from one. Ticket 61's screen can list these names and keep a level's own text under the same one.
- 2026-12-25, from ticket 64, which built initiatives: whichever of 62 and 64 is merged second
  connects the two. What to connect:
  - **The Design library's filter:** `work.initiative_names()` gives what it can offer, and
    `work.initiative_things(initiative, type="document")` the ids of the documents that belong to the
    one that is picked. The board of tasks has the same filter (`TasksPage.vue`).
  - **Its column:** `work.initiatives_of(things)`, asked once with the designs of the list, gives the
    initiatives of each. A list that is asked again and again asks it beside the rest.
  - **The field** on the Design page and on New design: `InitiativeField`
    (`console/src/screens/initiatives/load.ts`), which a task's and an artifact's page show; a new
    design is linked by `work.initiative_link(initiative, things)` once it is made.
  - All three reads are hidden and record no run.
- 2026-12-25, merged second: the two are connected here. The library's column and filter are put
  together by the console's server (`screens/designs.py`), since neither plugin knows the other:
  `docs.design_list(among=...)` lists only the designs it is given the ids of. **No initiative** is a
  filter too. On a design's page the field has `Alt+C`: `Alt+P` is taken there.
