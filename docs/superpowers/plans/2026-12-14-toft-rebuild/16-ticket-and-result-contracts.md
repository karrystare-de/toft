# 16: Ticket and result contracts

**What to build:** The versioned messages main and a runtime exchange for one job: the `Ticket`
main hands over, the `RuntimeResult` it gets back, the effect record, and a cursor's next-batch
request and batch message. Each one turns into bytes and back, so later tickets can send them
over a pipe and test them without a process. A ticket can hold secrets, so nothing that prints
one shows its params or answers.

**Blocked by:** 03 Contracts and catalogs

**Status:** ready-for-agent

**Design:** "`toft.contracts`", "Planning a call: features and the ticket", "Results, effects
and run history", "Cursors (`fetch_many`)", "Single use, spelled out"

**Port from:** debox plan Task 3; debox `src/debox/contracts/ticket.py` and
`tests/unit/contracts/test_ticket.py` at 1291f13.

## Acceptance criteria

- [ ] `toft.contracts` exports `Call`, `Answer`, `DeferredGrant`, `Ticket`, `Effect`,
  `RuntimeResult`, `BatchRequest` and `BatchMessage`, all frozen; each comes back unchanged
  from its bytes (a ticket with answers, children and deferred grants with `path_under` and
  allocated ids; a result with effects and child runs).
- [ ] `Ticket` (schema version 1) holds `ticket_id`, the toft version, the plugin versions,
  the tenant name, the environment, `runtime`, the run id, the operation, its params,
  `caller`, `features`, the module configs, `answers`, `children`, `deferred`, `temp`,
  `value_in` and `planned_at`, and no path to a tenant's catalogs.
- [ ] `planned_at` keeps main's own UTC offset through a round trip; a time with no offset is
  refused.
- [ ] A reader ignores unknown fields and refuses another schema version with `TICKET_VERSION`
  or `RESULT_VERSION`, each with a hint naming a real `toft` command. Malformed nested data (a
  wrong type in answers, deferred grants or child runs, a payload that is not a JSON object) is
  `INVALID_CONTRACT`.
- [ ] `repr()` and `str()` of a ticket show only its `ticket_id` and operation: a secret marker
  in its params or in an answer never appears.
- [ ] `Call.key()` is the same for the same params given in any order.
- [ ] `BatchRequest` carries a size or `close` and nothing else: extra fields in its bytes are
  dropped when it is read, so a request can never grant anything. `BatchMessage` carries
  `rows`, `value_file` and `done`; `Effect` carries `module`, `operation`, `params` and
  `value_file`.
- [ ] The schema versions are exported as constants, and readers of both contracts share one
  version rule.
- [ ] The contracts README describes the runtime contracts and the plan's ticket status is
  updated (there is no new help text).
