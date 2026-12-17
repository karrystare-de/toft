# 49: The Storage and Doctor screen

**What to build:** Screen 33 lets the owner browse the level's scopes and their files, see how
much storage each scope and each kind of scope uses, and read Doctor's findings in one place,
each with the command that fixes it: the same findings `toft doctor` prints. Backups join this
screen in ticket 79.

**Blocked by:** 11 Temp scopes, the sweep and Doctor, 46 The console, with Runs and jobs

**Status:** ready-for-agent

**Design:** "Storage", "Scopes and the storage catalog", "Temp scopes", "Doctor", "Screens",
"Console QoL"

**Port from:** Nothing: new in toft. (debox gathers every module's doctor for `debox doctor`
in `src/debox/cli/doctor.py` at 1291f13; the screen shows the same set.)

## Acceptance criteria

- [ ] The scope list (`storage.list`) shows each scope's name, kind, status, classification,
  owner module and size (`storage.show --size`), with filters on kind and status. Module
  scopes, lakes and temp scopes show read-only.
- [ ] A scope's page shows its details and lets the owner browse its folders and files (name,
  size, modified), read through storage with recording off. Nothing on the screen reaches a
  path outside the scope or another tenant's folder (`PATH_OUTSIDE_SCOPE`).
- [ ] Storage usage shows the bytes each scope, each kind of scope and the whole level use,
  in human sizes.
- [ ] The Doctor tab runs every doctor `toft doctor` runs (each `<module>.doctor` the session
  has, with no params, in main and offline) and lists each finding with its code, its message
  and the command that fixes it. A doctor with nothing to report shows as clean. The findings
  match `toft doctor --json` for the same level.
- [ ] Temp scopes that could not be removed show with the fix for their problem (`TEMP_BUSY`,
  `TEMP_ACCESS_DENIED`, `TEMP_BAD_NAME`, `TEMP_DISCARD_FAILED`), and a lake with
  `LAKE_TOML_DRIFT` shows `toft storage mark SCOPE --alias ALIAS`.
- [ ] Each fix command can be copied with one click, and Doctor runs again with one button.
- [ ] Inside a tenant, personal's scopes show read-only. No screen shows a secret.
- [ ] Empty states say what to do next (no scopes yet: `toft storage create NAME`).
- [ ] Matches the approved mockup (ticket 45).
- [ ] The README, the help text and the ticket's status are updated (`Status: done`, criteria
  ticked).
