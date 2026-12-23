# 97: The vault screen and copy without showing

**What to build:** The owner manages the level's profiles on the console's Vault screen
(screen 30), which never shows a secret. When a secret is needed elsewhere, `vault.copy` puts
it on the clipboard without showing it: kept out of clipboard history and cloud sync, cleared
after 30 seconds, and logged by profile name only. It is the screen's copy button and works
from the CLI too.

**Blocked by:** 19 The vault, 46 The console, with Runs and jobs, 93 Mockups: vault, promote,
tenants and settings, global

**Status:** ready-for-agent

**Design:** "Copy without showing", "Security", "Vault and connectors (module `vault`,
main)", "Settled when it was built (Task 17b)", "Screens", "Console QoL"

**Port from:** Nothing: new in toft. The vault it extends is debox `src/debox/vault/` at
1291f13, ported by ticket 19.

## Acceptance criteria

- [ ] `vault.copy(profile, field)` (S1, runs in main) puts the secret on the clipboard; the
      value is in no result, run, log or error, and the run records the profile's name and the
      field.
- [ ] The clipboard entry is marked to stay out of clipboard history and cloud sync (Windows'
      clipboard exclusion formats, and the closest each other OS offers), and is cleared after
      30 seconds unless the clipboard changed meanwhile; tests use a fake clipboard and clock.
- [ ] A profile without a secret is refused with the hint `toft vault edit NAME --secret -`,
      an unknown profile gets close names, an archived tenant gives `TENANT_ARCHIVED`, and a
      machine with no usable clipboard is refused with a hint, printing nothing else.
- [ ] Screen 30 lists the level's profiles with their name, platform, environment tag,
      classification, settings and whether a secret is set, never a value.
- [ ] Its add and edit forms take a secret write-only: typed hidden, never echoed or read
      back. Archive asks to confirm, and Test dispatches `vault.test` and shows `ok` or the
      probe's code and hint.
- [ ] The copy button dispatches `vault.copy`, and the secret never reaches the browser: a
      test drives every vault request of the console's server with a planted secret and finds
      it in no response.
- [ ] Changes are recorded dispatches with a notice; loading the screen records no run.
- [ ] Matches the approved mockup (ticket 93).
- [ ] The vault README, the help text and this ticket's status are updated (`Status: done`, criteria ticked).

## Comments

- 2026-12-23, approved with the mockups (ticket 93): testing a production profile asks first, then
  runs in a session of its own opened in production; the console stays where it is. Archiving
  deletes the secret, so it has no Undo; archived profiles are listed. The secret's field shows
  nothing, with "typed, hidden" beside it: the run form's own (ticket 47) shows dots, so change it
  there, for both. The list needs each profile's last test and its settings, and a profile's page
  what names it: no operation gives them yet.
