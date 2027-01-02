# 160: Today leaves out a mended failure

**What to build:** Today's list of failures leaves out a run whose same call went well after it, and says how many those were.

**Blocked by:** nothing

**Status:** done

**Design:** "Today leaves out a mended failure" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] "The same call" is what `runs.failures` has as that now; a good run of another call mends nothing.
- [x] The line under the title says "2 failed and ran well since" and opens them. It is not there when there are none.
- [x] A dry run that went well mends nothing; a run that is still going doesn't either.
- [x] The counts at Global and the dot in the menu use the same rule. *(The counts do. The menu has no dot for failures yet: see Comments.)*
- [x] `toft day today` and its `--json` say the same as the page.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

**What the rule is**, where the criteria leave it open:

- **Midnight plays no part.** Whatever later run of the same call went well mends the failure, also on
  the next day. Only where a call's file has the day in its name are two days two calls, as `runs.failures` had it: a good
  file of today is not the one that yesterday lacks. Both counts are of the same days: the last three, or back to the visit before a longer time away.
- **One that went well and then failed again** is a failure. The one before the good run is counted as mended.
- **Cancelled, interrupted, partly done or still running** later runs mend nothing.
- **A dry run that failed is mended by the same call going well, dry or real; a real one by a real one alone**
  *(decided at the review, 2027-01-02)*: a dry run tells what would be done and does nothing, so Re-run of a failed one
  does what it was for. The row says "dry run" when it was one.
- **What was seen is seen first**: it is in neither number, and comes back to the one it belongs to with the Undo.
  "Seen" can be said to a mended one as well.
- **A mended one holds no time away open**, as nobody says "Seen" to what is not shown. The look that ends the time
  away keeps what it began with *(found at the review)*: the page asks with the `back_to` of its first answer as long as
  it is open, so its rows never go from under the hand, and "All seen" leaves the mended ones there. The next page has the
  three days again.

**Who asks `runs.failures`, and whether they go by the rule:**

| Who | Leaves them out |
|---|---|
| Today's page, `toft today`, its `--json`, Global's counts (all `day.show`) | yes |
| `day.seen` ("left"), `day.visit` (is the time away over), `day.unseen` (the question and Tab) | yes |
| `day.seen`, is this id a failure | no: a mended one may be marked too |
| `day.needs_runs`, what `runs.gc` keeps | no: it keeps both runs, or the failure would be back |
| `day.week` and the review's text | lists them, as it looks back, and says "ran well since" of each by the same rule |

**There is no dot for failures in the menu.** The menu has numbers for running jobs and for what the Doctor found,
and neither asks `runs.failures`. What the menu is to say of failures later (tickets 156 and 157) asks `day.show`
or `runs.failures` with `mended=False`, and has the rule with it.
