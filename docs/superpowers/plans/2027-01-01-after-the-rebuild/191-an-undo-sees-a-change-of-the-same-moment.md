# 191: An undo sees a change of the same moment

**What to build:** An undo refuses when something was worked on since. It takes an equal time in milliseconds for "not worked on", and the computer's clock moves in steps of
about 16 ms: a change in the same step as the one that is undone would be taken away with it.

**Blocked by:** 144 One clock

**Status:** done

**Design:** "The inside", 1 (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Port from:** nothing: found in the review of ticket 144.

## Acceptance criteria

- [x] With a clock that stands still (`toft.testing.StillClock`) the inbox, schedule and work suites pass: 47 of their tests failed so on 1 January 2027.
- [x] A change made in the same millisecond as the one that is undone is seen, and the undo refused as it is for a later one. Tried for each undo of the three plugins, docs' and artifacts'.
- [x] An older toft's catalog opens, and its undo windows still hold.
- [x] `TickingClock` goes, if nothing needs it any more.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

- **What was compared:**

  | | What an older catalog needs | Who must remember it | A page open since before | What a person sees |
  |---|---|---|---|---|
  | A. A time that always rises: 1 ms more when the clock stands | nothing | one place | goes on | a time that is not true |
  | B. A count of changes | a column; what undo kept holds times, so both forms must be read | one place, but an undo puts the number back, and the next change gets it again | `seen` is refused | nothing |
  | C. The time, and what the change set beside it | nothing | every handler, each its own list | goes on | nothing |
  | D. The time and the id of the change | a column; what undo kept holds as it is | one place (`ArtifactCatalog`, in `add` and `change`) | goes on | nothing |

  **D** was taken. An id is never given twice, so an undo can put the former one back. A time is still shown as it was. What an older toft kept for an undo is the time
  alone, and an artifact that an older toft changed last has just that as its mark: its hour holds without a word of code for it.
- The two together are the artifact's **mark**. The journals of artifacts, docs, inbox, schedule and work keep marks where they kept times, in the same shape.
- **`seen` of a change to many** had the same hole and is mended with it: `artifacts.tag_many`, `untag_many`, `archive_many` and `docs.set_kind_many`. It takes the time too, for
  a page that was open before and for a script of then; those see what they saw until now. The console sends marks.
- **Two undos asked something else** and looked for a later run now: "still right" and a design's ticks and baseline (docs), which are in no artifact's row. So does
  the inbox, when it ends a call that was killed.
- **22 of the 47 tests** were of no undo: they look at the order of an initiative's moves, or of a list, that were made at one time. Those let a second pass between the
  changes now (`clock.move(seconds=1)`). The order of two things of one millisecond stays by their ids.
- **The same comparison elsewhere, left as it is:** a preset that is saved again (`runs/presets.py`, `saved_at`), a profile that changed since its last test
  (`vault/overview.py`), "the profile is as it was" before a write to production (`console/screens/production.py`), and the dataset doctor that forgets a table it saw missing
  (`dataset/catalog.py`, `remove`). Each is in a catalog of its own.
- Saves of a document, a draft, a daily log, a task, an entry, a setting and a query compare a number or the text, and have no such hole.
