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
- **Two undos ask something else:** "still right" and a design's ticks and baseline (docs) are in no artifact's row, and a change that was made, taken away and made again in one
  moment leaves the same. They look for a later change of the same. Which is later says a rising number of the docs catalog (`came`, its version 10), and no run's id: ids are the
  clock's, which may be put back, and of two processes in one millisecond any may be lower. Of changes that an older toft kept nothing says it, and they are undone as until now.
- The inbox, when it ends a call that was killed, compares the time of the mark and asks run history whether that call was the last. Which links
  are of that call say their ids, where their time said it: both are the clock's, so a clock that was put back can still have it take an older link for one of them.
- **22 of the 47 tests** were of no undo: they look at the order of an initiative's moves, or of a list, that were made at one time. Those let a second pass between the
  changes now (`clock.move(seconds=1)`). Two moves of one moment stand in the order of their ids (`toft_work.moved`), and a thing that was
  made, and then linked by another call, in one moment says both. A task alone doesn't: that it was added is then all that is said, as work's own calls link what they make.
- **The same comparison elsewhere, left for a mend of its own:**
  - the console's own undos in `console/backs.py` (155 was changing it at the time): `docs.delete` and `docs.library_delete`. Delete, restore and delete in one moment, and undoing the
    first takes back the second;
  - `tenant.archive`, whose `archived_at` is in whole seconds: archive, unarchive and archive within one, and undoing the first went 6 times of 10 on the computer's own clock;
  - a preset that is saved again (`runs/presets.py`, `saved_at`);
  - a profile that changed since its last test (`vault/overview.py`);
  - "the profile is as it was" before a write to production (`console/screens/production.py`);
  - the dataset doctor that forgets a table it saw missing (`dataset/catalog.py`, `remove`).
- **The graph's state** (`artifacts.graph`, `unless_state`) goes by the id of each artifact's last change alone, as no two changes share one. With 100,000 artifacts that takes 38 ms; the
  time took 50 to 57 ms, and the time and the id together 62 to 79 ms.
- Saves of a document, a draft, a daily log, a task, an entry, a setting and a query compare a number or the text, and have no such hole.
