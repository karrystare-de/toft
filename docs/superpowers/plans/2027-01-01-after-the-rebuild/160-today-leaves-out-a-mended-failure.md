# 160: Today leaves out a mended failure

**What to build:** Today's list of failures leaves out a run whose same call went well after it, and says how many those were.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "Today leaves out a mended failure" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] "The same call" is what `runs.failures` has as that now; a good run of another call mends nothing.
- [ ] The line under the title says "2 failed and ran well since" and opens them. It is not there when there are none.
- [ ] A dry run that went well mends nothing; a run that is still going doesn't either.
- [ ] The counts at Global and the dot in the menu use the same rule.
- [ ] `toft day today` and its `--json` say the same as the page.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
