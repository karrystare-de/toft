# 173: A limit for lake queries in main

**What to build:** Today a lake query in main takes what memory there is. It gets the limit that pipelines have.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "Running" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `memory_limit` and `threads` are fields of the dataset plugin's config, 2 GiB and 4 *(owner)*, and hold for `dataset.fetch*`, Scratch over the lakes and a table's page.
- [ ] A sort of 20 million rows ends right, with the process under 3 GiB, and its overflow lies in the call's temp scope and is gone after it.
- [ ] When even that is not enough the error says which setting to raise and by how much.
- [ ] A query that fits is not slower by more than 5% than before (measured, in the pull request).
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
