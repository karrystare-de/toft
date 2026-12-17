# 81: Pipeline: document model and op registry

**What to build:** A saved pipeline is a JSON document of steps, each with an id, an op, its
inputs and its args. This ticket builds that document (canonical JSON, its sha256, validation
and topological order) and `OPS`, the table of known ops every step kind adds itself to, so
later tickets add steps by registering them there.

**Blocked by:** 80 Pipeline: plugin and expression DSL

**Status:** ready-for-agent

**Design:** "The pipeline document", "Step catalogue", "Approaches considered (what a saved
pipeline is)", "Classification, sources and limits"

**Port from:** debox plan Task 37 (debox has no pipeline plugin at 1291f13).

## Acceptance criteria

- [ ] A document is `schema_version` 1 with `name`, `description`, `vars` and `steps`, each
      step holding `id`, `op`, `inputs` and `args`; it may name the runtime it runs in. Step
      ids are generated (`s1`, `s2`, ...) unless the owner names them.
- [ ] Its canonical JSON (sorted keys, no spaces between items, text kept as UTF-8) round-trips:
      reading back what was written gives an equal document with the same sha256.
- [ ] Validation refuses, with `INVALID_PIPELINE` (INVALID_INPUT) and a hint naming the step:
      a cycle, an input that doesn't exist, a duplicate id or one that doesn't match
      `[a-z][a-z0-9_]{0,40}`, an unknown op, args an op doesn't take, and an expression that
      doesn't compile against the columns known when it is built.
- [ ] A document of another `schema_version` is refused, and the message names the version
      this toft reads.
- [ ] A step's args may not hold `allow_classification`, `password`, `dsn` or `connection`
      (`INVALID_PIPELINE`), so a saved document never loosens a classification guard or holds
      a credential.
- [ ] Steps come back in a stable topological order.
- [ ] Each op declares its name, kind (`source`, `sql`, `python`, `check`, `write` or
      `slice`), how many inputs it takes and its args, and is added to `OPS` by registering
      it; tests register a fake op to show the document accepts it.
- [ ] The plugin's README (below the notes markers) describes the document, and this ticket's
      status is updated (`Status: done`, criteria ticked).
