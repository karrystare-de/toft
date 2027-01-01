# 153: A tool's zip is kept for seven days

**What to build:** A kit becomes a zip without a place to put it: toft keeps it, gives the same one again while nothing changed, and cleans it up. In a
terminal `toft toolkit zip NAME` says where it is.

**Blocked by:** nothing

**Status:** ready-for-agent

**Design:** "A tool as a zip" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [ ] `toolkit.zip(name=…, size=…, system=…)` makes what `toolkit.bundle` makes (`slim`, `box`, `package`) in a place of toft's own, in no scope of the owner's.
- [ ] The same kit at the same version, size and system gives the file that is there, and says since when.
- [ ] After 7 days it goes with its `.sha256`, by the cleaning up that runs are cleaned up by. Zips that were bundled into a scope stay.
- [ ] One that is being read or downloaded is not deleted under it. What a killed process left half made goes at the next cleaning.
- [ ] No value of a settings file is in it, as in every bundle (the bundle's own test runs on it too).
- [ ] While it downloads it says what and how much; Ctrl-C and Cancel leave nothing half done.
- [ ] Before one asks it says how large each size gets and what has to be downloaded for it; what toft has already is not counted.
- [ ] Stop leaves the parts that came in whole, so the next zip doesn't fetch them again; each is compared with its sum before it is used.
- [ ] The zips that are there can be listed with their last day, and one can be deleted early.
- [ ] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments
