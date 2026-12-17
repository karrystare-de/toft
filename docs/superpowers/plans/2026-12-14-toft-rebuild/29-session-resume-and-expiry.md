# 29: Session resume and expiry

**What to build:** After a kernel restart, `toft.init()` in a notebook finds that notebook's
open session and finishes it: what the dead kernel held is closed, the tenant and environment
carry over to a new session, and the old session's temp scopes are cleared. `toft.init(token)`
finishes any open session the same way, and `toft.init("@last")` the tenant's most recent one.
A session left without a call for 12 hours expires and can't be resumed; the next
`toft.init()` or `toft doctor` finishes it. `toft sessions finish TOKEN` ends an open session
at once.

**Blocked by:** 07 Sessions, 11 Temp scopes, the sweep and Doctor

**Status:** ready-for-agent

**Design:** "Sessions", "Temp scopes", "Doctor", "Tests"

**Port from:** Nothing: new in toft.

## Acceptance criteria

- [ ] In a notebook that had a session, `toft.init()` after a kernel restart opens a new
  session with the old one's tenant and environment and finishes the old one; `toft.current()`
  shows the new token and its expiry. With nothing to resume, `toft.init()` opens a fresh
  session.
- [ ] Finishing a session marks it finished in the `sessions` catalog, leaves none of its runs
  shown as running, and sweeps its temp scopes; the new session works at once.
- [ ] `toft.init(token)` finishes that open session (one opened from another notebook, say) and
  carries its tenant and environment over; `toft.init("@last")` takes the tenant's most recent
  session.
- [ ] A session never changes tenant through a resume: a token of another tenant than the
  notebook's folder is `TENANT_MISMATCH`, one of a tenant other than a set `TOFT_TENANT` is
  `TENANT_LOCKED`, and a tenant switch after the new session's first call stays `TENANT_LOCKED`.
- [ ] A session with no call for 12 hours has expired: resuming it is refused with a hint to
  open a fresh session with `toft.init()`, and the next `toft.init()` finishes it.
- [ ] `toft doctor` finishes every expired session and lists each one it finished.
- [ ] `toft sessions finish TOKEN` (with `--json`) finishes an open session now, and
  `toft sessions list` (ticket 07) no longer shows it; an unknown or finished token is refused
  with a hint naming `toft sessions list`.
- [ ] A CLI command's session has no token: it is never listed or resumed.
- [ ] Tests cover a resume after a restart (same tenant and environment, old temp scopes
  cleared), an expired session finished by the next `toft.init()`, and `toft.init(token)` across
  notebooks.
- [ ] The sessions README and help text describe resume, expiry and the session commands, and
  the plan's ticket status is updated.
