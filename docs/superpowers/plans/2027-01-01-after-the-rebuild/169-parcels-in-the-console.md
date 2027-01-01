# 169: Parcels in the console

**What to build:** **Export…** and **Detach…** on a tenant, **Attach…** on the Tenants page at Global, and what was detached with Bring back.

**Blocked by:** 152 The mockups of January approved, 167 Detach, and bring back, 168 A parcel for someone else

**Status:** ready-for-agent

**Design:** "Export, detach, attach" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Parcels of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] Each form is the mockup's, by mouse and keyboard, and says sizes and time as they become known.
- [ ] Attach takes a file by picking and by dropping it; before anything is done the page shows what it holds and what would happen.
- [ ] A wrong password says so and nothing else, and can be typed again without picking the file again.
- [ ] Progress with Stop, which leaves things as they were. Another page can be used meanwhile; the header shows it as a running job.
- [ ] The list of what is left to do after an attach stays until each is done or put away.
- [ ] No name of a tenant that is being attached shows in another tenant's pages.
- [ ] New tenant, Archive and Bring back are on the same page, each what its operation does in a terminal.
- [ ] For a file that is dropped the page says that it is copied first, and offers the path instead for a large one.
- [ ] "Too new" is said before the password is asked for, all else after it, as only version and size can be read without it.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
