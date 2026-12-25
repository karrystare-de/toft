# 130: Doctor warns of old backups, and the trash can be looked into

**What to build:** Doctor says when a level has no backup of the last seven days, and the trash
is a list from which things are restored.

**Blocked by:** 112 Mockups: what the screen review adds

**Status:** ready-for-agent

**Design:** "What the screen review settled", "Backup", "Storage", "Doctor"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 6, 8.

## Acceptance criteria

- [ ] `BACKUP_OLD` for a level with no whole backup in seven days (a config field), or none at
      all, with the command that makes one; an archived tenant is asked for once after its
      archiving only.
- [ ] `BACKUP_SAME_DISK` when the folder is on the same physical disk as `TOFT_HOME`, on
      Windows, Linux and macOS; where it can't be told, nothing is said.
- [ ] The trash lists its entries by name, kind, size and age, a page at a time, with Restore on
      each; the question before it is emptied names them.
- [ ] A name that was taken meanwhile is refused with a way to restore under another.
- [ ] `toft storage trash` lists the same with `--json`. Looking records no run. Matches the
      approved mockup (ticket 112).
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `plugins/backup/src/toft_backup/doctor.py` has `newest` in the report only.
  `UsagePage.vue` counts the entries; `console/screens/storage.py` has the list already.
- 2026-12-25, from the approved mockup (ticket 112, board `Trash`): a fifth tab of screen 33,
  and the Trash card of Usage leads there. "Days left" counts to the day that plain `storage gc` would
  take the entry; the page says that toft empties nothing by itself. Emptying asks how much: what is
  past its 7 days (picked first) or everything, and names the first six. A taken name is answered
  under its row with a free one filled in. Where the scope is in the trash too, it offers to restore
  that first. `storage.trash_list` gives no days left, and `RESTORE_CONFLICT` does not say what is
  there now; a lake table comes back with `dataset.restore`.
