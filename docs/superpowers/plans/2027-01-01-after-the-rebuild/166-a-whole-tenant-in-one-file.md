# 166: A whole tenant in one file

**What to build:** A tenant, all of it, as one file that another toft attaches as a tenant, under its name or another.

**Blocked by:** 161 A parcel: the file, its password, and documents

**Status:** ready-for-agent

**Design:** "Export, detach, attach" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Export is a copy made while the tenant is in use, as a backup is: what a backup of that moment has, the parcel has.
- [ ] Attach makes the tenant beside the others and shows it when it is whole; a kill at any step leaves none of it visible, and the next start clears it.
- [ ] Under another name everything that holds the old one is right: run history's tenant, VS Code's buttons, notebook settings. A test reads every catalog and file of the tenant for the old name.
- [ ] What is bound to the old computer goes (ports, sessions, approvals, trash, temp), and one list says what is left to do: logins that are missing, environments, paths that are not here.
- [ ] Without a password the logins stay out and are named before and after. With one they come back into the keyring.
- [ ] personal is attached as personal only where personal is empty; else it says to take its things in one by one.
- [ ] An older toft's tenant is brought up to date as a backup's is; a newer one's is refused before a file is copied.
- [ ] A password has at least 12 characters, and is asked for twice.
- [ ] The list of what is left to do is kept with the level: each line goes when it is done or put away, and the list when it is empty. The attached tenant gets its old number if it is free, else the next one.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
