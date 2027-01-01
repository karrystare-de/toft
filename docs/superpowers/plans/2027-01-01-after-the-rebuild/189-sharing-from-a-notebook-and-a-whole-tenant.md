# 189: Sharing from a notebook, and a whole tenant

**What to build:** The last two senders: a cell of the main notebook, and the tenant itself.

**Blocked by:** 186 The Share sheet, 187 Known computers and Arrivals, the pages

**Status:** ready-for-agent

**Design:** "Share, from the sender's side", "Operations" (`docs/superpowers/specs/2027-01-01-sharing-between-computers-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `toft.share("sales.orders", to="Anna's laptop")` takes a table, a file, a saved thing, or the notebook itself. A result that is no thing says how to make it one.
- [ ] With a PIN the cell updates one line and clears it at the end, so the notebook that is saved has no PIN.
- [ ] From a project it is refused, as every call of toft is there.
- [ ] A tenant goes to a computer of mine as it is and is attached there; to anyone else it goes as things. Each has its question, with size and what stays.
- [ ] 30 GB: the progress is right, memory stays flat, Stop ends it at both sides, and a broken line leaves nothing half done.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
