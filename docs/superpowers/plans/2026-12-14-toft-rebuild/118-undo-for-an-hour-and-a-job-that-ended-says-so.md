# 118: Undo for an hour, and a job that ended says so

**What to build:** Undo takes back the last change also after its notice went, and a job that
ended or failed says so on any page.

**Blocked by:** None (can start at once)

**Status:** ready-for-agent

**Design:** "Console QoL", "What the screen review settled", "Runs (module `runs`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 4, 35.

## Acceptance criteria

- [ ] Ctrl+Z outside a field, and Alt+Z, take back the newest change of this console that can
      still be undone, and say which; again takes the one before, ten at most.
- [ ] A change that something later has changed is refused with why, and the next press goes on
      to the one before it.
- [ ] A run that can be undone has Undo on its page for the hour.
- [ ] A notice stays while the mouse or the focus is on it.
- [ ] A call that was started here is followed to its end from any page, across a reload: a
      notice when it ended, one that stays when it failed, with a way to its run.
- [ ] The tab's title says how many run ("2 running") and that one failed, until it was seen. A
      running job says how long it usually takes once it ran three times.
- [ ] Following jobs records no run and asks no more than one question a second, also with ten
      jobs.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/src/notices.ts` shows 6 seconds, one notice at a time;
  `screens/runs/again.ts` says "started as run" and stops; only backups are followed to their
  end; `poll.ts` rests while the tab is hidden.
- The key itself moves into the table of ticket 113 when that one lands.
