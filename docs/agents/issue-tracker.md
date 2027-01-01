# Issue tracker: markdown files in the repository

Tickets live as markdown files in the repository, next to the plan they belong to, and are
reviewed and merged like any other change.

## Conventions

- One effort per plan. The design is `docs/superpowers/specs/YYYY-MM-DD-<topic>-design.md`.
- The plan is the index: `docs/superpowers/plans/YYYY-MM-DD-<topic>.md`, one table row per
  ticket with its blockers, linking to the ticket's file.
- Tickets are one file each at `docs/superpowers/plans/YYYY-MM-DD-<topic>/NN-<slug>.md`,
  numbered from `01` in dependency order (blockers first), never a single combined file. A later plan goes on
  from the last number of the one before, so that "ticket 79" is one ticket. A ticket split later keeps its number for the
  part others wait for; the rest takes the next free numbers, listed after it in the plan.
- Each ticket has a `**Blocked by:**` line (ticket numbers and titles) and a `**Status:**`
  line holding a role from `triage-labels.md`, or `claimed` while someone works on it, or
  `done` once it has merged.
- Comments and conversation history append to the bottom of the file under a `## Comments`
  heading.

## When a skill says "publish to the issue tracker"

Create the ticket files under the plan's folder (creating it if needed), add their rows to the
plan, and open a pull request with them.

## When a skill says "fetch the relevant ticket"

Read the file at the referenced path. The owner normally passes the path or the ticket number.

## Working the plan

- **Frontier:** the tickets whose `Status` is `ready-for-agent` or `ready-for-human` and whose
  every blocker is `done`. Lowest number first.
- **Claim:** set `Status: claimed` in the ticket's branch before any other work.
- **Close:** the pull request that lands the ticket sets `Status: done` and ticks every
  acceptance criterion it met.
