# 118: Undo for an hour, and a job that ended says so

**What to build:** Undo takes back the last change also after its notice went, and a job that
ended or failed says so on any page.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "Console QoL", "What the screen review settled", "Runs (module `runs`)"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 4, 35.

## Acceptance criteria

- [x] Ctrl+Z outside a field, and Alt+Z, take back the newest change of this console that can
      still be undone, and say which; again takes the one before, ten at most.
- [x] A change that something later has changed is refused with why, and the next press goes on
      to the one before it.
- [x] A run that can be undone has Undo on its page for the hour.
- [x] A notice stays while the mouse or the focus is on it.
- [x] A call that was started here is followed to its end from any page, across a reload: a
      notice when it ended, one that stays when it failed, with a way to its run.
- [x] The tab's title says how many run ("2 running") and that one failed, until it was seen. A
      running job says how long it usually takes once it ran three times.
- [x] Following jobs records no run and asks no more than one question a second, also with ten
      jobs.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `console/src/notices.ts` shows 6 seconds, one notice at a time;
  `screens/runs/again.ts` says "started as run" and stops; only backups are followed to their
  end; `poll.ts` rests while the tab is hidden.
- The key itself moves into the table of ticket 113 when that one lands.
- 2026-12-25, as built: every call that a page started is followed, not only jobs. A change is
  taken back by the module that made it; archiving a vault profile has no Undo, as its secret is
  deleted.
- 2026-12-25, after both reviews: a press is about the newest change, and takes back that very
  thing as it was left, or nothing (design, "Undo reaches back"). The page gives a run's id and
  nothing else. For what no module keeps (documents, the library, queries, saved views, notes,
  contracts, presets, copies of personal's, archiving a tenant, a backup) the console remembers it, in memory and for the
  hour (`console/backs.py`), so a console that is started again can only name those. To have them
  outlive that, or undone in a terminal, each module would need an `undo` of its own: a ticket of its
  own, if it is wanted.
