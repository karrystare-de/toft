# 29: Session resume and expiry

**What to build:** After a kernel restart, `toft.init()` in a notebook finds that notebook's
open session and finishes it: what the dead kernel held is closed, the tenant and environment
carry over to a new session, and the old session's temp scopes are cleared. `toft.init(token)`
finishes any open session the same way, and `toft.init("@last")` the tenant's most recent one.
A session left without a call for 12 hours expires and can't be resumed; the next
`toft.init()` or `toft doctor` finishes it. `toft sessions finish TOKEN` ends an open session
at once.

**Blocked by:** 07 Sessions, 11 Temp scopes, the sweep and Doctor

**Status:** claimed

**Design:** "Sessions", "Temp scopes", "Doctor", "Tests"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [x] In a notebook that had a session, `toft.init()` after a kernel restart opens a new
  session with the old one's tenant and environment and finishes the old one; `toft.current()`
  shows the new token and its expiry. With nothing to resume, `toft.init()` opens a fresh
  session.
- [x] Finishing a session marks it finished in the `sessions` catalog, leaves none of its runs
  shown as running, and sweeps its temp scopes; the new session works at once.
- [x] `toft.init(token)` finishes that open session (one opened from another notebook, say) and
  carries its tenant and environment over; `toft.init("@last")` takes the tenant's most recent
  session.
- [ ] A session never changes tenant through a resume: a token of another tenant than the
  notebook's folder is `TENANT_MISMATCH`, one of a tenant other than a set `TOFT_TENANT` is
  `TENANT_LOCKED`, and a tenant switch after the new session's first call stays `TENANT_LOCKED`.
- [x] A session with no call for 12 hours has expired: resuming it is refused with a hint to
  open a fresh session with `toft.init()`, and the next `toft.init()` finishes it.
- [x] `toft doctor` finishes every expired session and lists each one it finished.
- [x] `toft sessions finish TOKEN` (with `--json`) finishes an open session now, and
  `toft sessions list` (ticket 07) no longer shows it; an unknown or finished token is refused
  with a hint naming `toft sessions list`.
- [x] A CLI command's session has no token: it is never listed or resumed.
- [x] Tests cover a resume after a restart (same tenant and environment, old temp scopes
  cleared), an expired session finished by the next `toft.init()`, and `toft.init(token)` across
  notebooks.
- [x] The sessions README and help text describe resume, expiry and the session commands, and
  the plan's ticket status is updated.

## Comments

- 2026-12-17, when it was built: the calls made.
  - **`@last`.** The artifacts module fills `@last` (`ModuleSpec.shortcuts`, for `artifact`,
    `scope` and `project` fields), and one module fills each word (`SHORTCUT_EXISTS`). So
    sessions fills no shortcut: `toft.init("@last")` is the special token value the session's
    own resume step (`sessions.resume`, whose `token` field is not `complete`-marked) reads.
    `toft sessions finish @last` is `NOT_AVAILABLE` ("@last names no session"): the ticket
    asks only for `finish TOKEN`, Tab completes the open tokens (`names["session"]`), and
    letting one word be filled per field type by different modules is a change to the core
    shortcut rule (`Dispatcher.register`, `shortcuts_of`, `filling`, completion) for an option
    nobody asked for. Pick it up when a ticket needs it.
  - **`toft.init(token=None, *, tenant=None, environment=None, **configs)`.** The token comes
    first, as the ticket writes `toft.init(token)`; tenant and environment are keyword-only
    now. No caller passed them by position.
  - **Only a gone session is finished**, by every route: resume, `toft sessions finish` ("at
    once" read as "now", not "even if it runs") and the doctor. `storage.temp_finish` tells,
    by taking the session's lock (ticket 11's sweep step, `temp_sweep._while_gone`, reused):
    `SESSION_LIVE` while a process holds it, and it discards every temp scope of the session
    with no time limit. A session never finishes itself (`SESSION_CURRENT`).
  - **Runs of a finished session.** No new stored status (ticket 09's CHECK has no
    `interrupted`): `runs.session_finished` sets `finished_at` and a failed result contract
    (error `INTERRUPTED`, the CLI's code for a run stopped part way) on its `running` rows,
    and `status_of` shows such a row as `interrupted`.
  - **Expiry** matters only to resuming and finishing: a live session's next call renews it.
    It fails closed: an `expires_at` that is unreadable, has no zone, or lies further ahead
    than a call could set it (clock skew, an edited row) counts as expired.
  - **The tenant comes from the token**, read through each tenant's `sessions.list` on
    read-only Dispatchers (no catalog is made). A named tenant that is another is
    `TENANT_MISMATCH`; another than a set `TOFT_TENANT`, or than the tenant the process is
    fixed to, is `TENANT_LOCKED`. A refused resume opens nothing and fixes no tenant.
  - **Which session `toft.init()` resumes:** the notebook's most recent open session that is
    gone and not expired; one still live (the same notebook in two kernels) is passed over,
    and a script resumes nothing by itself. Every `toft.init()` also finishes each expired
    gone session; what fails there is logged at debug and left to the doctor.
  - **`sessions.doctor` writes by default:** the ticket and the design say the doctor
    finishes expired sessions, though the doctor contract says doctors read unless a param
    asks; kept on review, and the contract (`src/toft/dispatch/README.md`, the design's
    "Doctor") names it as the one exception. `--dry-run` only lists. A finished session is a note (`SESSION_FINISHED`), not a
    finding; one it could not finish is a finding (`SESSION_NOT_FINISHED`) with the fix
    `toft sessions finish TOKEN`. S0, so it runs in an archived tenant too.
- Left for ticket 15 (notebooks), not merged when this was built: "a token of another tenant
  than the notebook's folder is `TENANT_MISMATCH`". Ticket 15's branch checks the tenant
  asked for against the notebook's folder in `Choice.resolve(belongs_to=...)`; this ticket's
  `Session._owner_choice` puts the token's tenant into the `Choice` before that, so with both
  merged the guard holds. Whoever merges second, with ticket 15's own notes for this one:
  - keeps that order: `_owner_choice` first, then `self._open(choice.resolve(self._home,
    belongs_to=...), ...)` passes `belongs_to`;
  - lets a resumed environment win over `TOFT_ENVIRONMENT` (only an environment named in
    `toft.init()` wins over it now);
  - folds ticket 15's `tenant_mismatch` into this ticket's `toft.session.tenant_mismatch(what,
    belongs_to, wanted, hint)` (renamed from `token_mismatch` on review), so one builder
    raises `TENANT_MISMATCH`;
  - never hints "Leave the tenant out" when tenant beta's token is resumed from tenant acme's
    notebooks folder: no tenant is named there, and leaving it out can't help;
  - adds the test (a dead session of beta, `toft.init(token)` in a notebook kept in acme's
    notebooks folder), ticks the last criterion and sets Status to done.
- 2026-12-18, on review: the calls made.
  - **Only one finisher wins.** `storage.temp_finish` claims a gone session's lock and keeps
    it until the sessions module's `storage.temp_release`, so the record is re-read and
    ended while it is held; an end that changes no row is `SESSION_NOT_OPEN`.
  - **A live session is never finished.** A recorded session takes its lock
    (`storage.temp_hold`) before `sessions.open` records it, and every Dispatcher it builds
    later takes it before the old one lets go. `tests/unit/session/test_resume_race.py`
    starts three kernels at once in one notebook for 12 rounds.
  - **The first argument is a token.** `toft.init("acme")` is `NOT_A_TOKEN` with the hint
    `toft.init(tenant="acme")`; anything else that is no token is `NOT_A_TOKEN` too, never
    repeated. A tenant whose sessions can't be read is named (`SESSIONS_UNREADABLE`) rather
    than skipped.
  - **An expiry that can't be trusted** is refused as `SESSION_EXPIRED` with its own message,
    never "12 hours without a call".
