# 154: Get as zip, on Tools

**What to build:** **Get as zip** on a kit's page and in its row's menu on Tools: one click gives what was picked last, a small menu the other sizes and systems.
The browser saves the zip, to run the tool elsewhere.

**Blocked by:** 152 The mockups of January approved, 153 A tool's zip is kept for seven days

**Status:** done

**Design:** "A tool as a zip" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Tools of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] It works by mouse and by the key in the mockup, for a kit and for a utility.
- [x] Size and system that were picked last stand there the next time, also after a restart of the browser.
- [x] Until the zip is made the page shows what is being downloaded, with Stop; an error says what to do (no network: the size that needs none).
- [x] The kit's page lists the zips that toft still has, with size and the day they go; one click gives one again.
- [x] The download goes through the console's guard as the library's files do, with the file's own name.
- [x] It is the board's: the sizes in sight on the kit's page, *with uv* for Windows picked the first time, *the tool alone* said to be the same for both systems.
- [x] After it is saved the page says what to type on the other computer, and Alt+Y copies it. Making goes on when one leaves the page; then a notice says that it is there.
- [x] The list of tools has a menu on its lines, and under it the zips that toft still has, each with its last day and Delete.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

**Built as the board has it, and otherwise where:**

- The tool alone is unpacked with `uv run --no-project python -m zipfile -e FILE .`: Windows has no `unzip`, and uv has to be there for that size
  anyway. The line that starts a kit ends with `--help`, so that it does something for who has filled in nothing yet.
- Stop says **Stop it**: `Stop` is the word of JupyterLab's button, on another key.
- Delete asks first and has no Undo: nothing has the file back, but making it again.
- The browser is sent for the file only after the console has proved that it is the owner's (`beSure`), as for a file of the library.
- A file is saved by itself only in the tab that asked for it. After a reload, or in another tab, a notice names the kit, and its **Save it** saves
  the zip with that one click. On the kit's own page there is no notice: the page has **Save it again**.
- One with a download is made at a time in a level, as one call at a time builds from the cache. The tool alone needs nothing of that, and goes
  beside another, this tab's own too. While a terminal makes one, Alt+B says so, and that it is stopped there.
- A browser names a second file of the same name `… (1).zip`, and no page can tell: a sentence under the lines says so.

**Mended after the two reviews:** the word of a zip that a toft of before makes has no `run_id`, and the list failed on it; a file that is deleted
between the look and the open was a bug in toft, in the library too; every README of a kit says `.\run.cmd`, as PowerShell finds it only so.

**Tests:** `console/tests/zips.test.ts` (the page), `tests/unit/console/test_zips_screen.py` (what it asks), `console/tests/asksItself.test.ts` (the proof).
