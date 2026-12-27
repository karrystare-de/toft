# 131: Colours by name, one form for times, dots for runs only

**What to build:** Every colour has a name in one place, every time is written one way, and a
coloured dot says how a run went and nothing else.

**Blocked by:** 48 Notebooks in the console, 50 The Projects and Runtimes screens, 63 Stages and
starting a project from a design, 97 The vault screen and copy without showing, 98 Use here:
personal items in a tenant

**Status:** done

**Design:** "Console QoL", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 62 (first
step), 65, 67.

## Acceptance criteria

- [x] No line of the front end holds a raw colour outside the one file that names them; a test
      refuses a new one. The pages look as before, but for the dots and for
      near-equal colours that became one name; the PR lists each of those, before and after.
- [x] One function writes times as the mockups do ("today 09:58", "yesterday", "24 Dec"), with
      the whole moment on hover; seconds stand on a run's page only.
- [x] Dots stand for the state of runs. Personal's rows have a word and a lock, "asks twice" has
      words, levels keep their own sign.
- [x] Text and signs keep a contrast of 4.5 to 1 and 3 to 1.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: 176 lines of `style.css` held a raw colour on 2026-12-25, and `editor/sql.ts` has
  its own. `time.ts` has `startedAt` and `ago`; the document page cuts a date by hand.
- 2026-12-25, from the approved mockup (ticket 112, board `Dark`): these are its names, with
  the colours of both looks; ticket 132 takes the dark ones. Near-equal colours of today are one name
  in it, so "pixel for pixel" was taken out of the criterion above.

- 2026-12-27, as built: the names are in `console/src/colours.css`, with the light column of the table
  below, and thirty more: the levels' own (`--tone-…`, ticket 134), the graph's kinds (`--kind-…`,
  `--halo`), and `--teal-soft`, `--teal-ink`, `--log-found`, `--wash` and `--drawing`, which the table had
  not. In five places the page takes another name than the board: the key of a "Go to" line that is on is
  `--on-ink`, its panel and the notice have `--shade`, the line under the mouse there is `--tint`, and a
  picture stands on `--inset`. White text stands on `--fill`, `--fill-bad`, `--ink` and `--notice`, never on
  `--accent` or `--bad`, which get light in the dark look.
- 2026-12-27: a day before today keeps its time of day (`yesterday 17:52`, `24 Dec 06:30`), as the
  function of the boards `Dark`, `Keys` and `Narrow` writes it. Days without an hour (when a task is due) and
  planned hours keep their own words.
- 2026-12-27, after the reviews: a moment of another year keeps its time of day too, until it is half a year
  away. What goes on says how long beside it (`soFar`), an open session what it has left (`leftUntil`).
  `tests/signs.test.ts` holds each state to its sign, its colour and its word.

| Name | Light | Dark | For |
|---|---|---|---|
| `--ground` | `#f7f7f5` | `#17181b` | the page |
| `--side` | `#eeeeea` | `#101114` | the menu, the ground of the level switcher |
| `--paper` | `#ffffff` | `#1f2125` | cards, tables, the header, fields (--white today) |
| `--soft` | `#fafaf8` | `#26282d` | heads of tables, a form in a page |
| `--inset` | `#efefec` | `#2f3238` | tags, quiet pills, a column of the board |
| `--hover` | `#f1f1ed` | `#2c2f35` | a button under the mouse |
| `--hover-side` | `#e3e3dd` | `#282b30` | a line of the menu under the mouse |
| `--tint` | `#f3f5fb` | `#272b36` | a row under the mouse, the line of the cursor |
| `--picked` | `#e3e9fb` | `#2a3a68` | what is picked |
| `--line` | `#e2e2dc` | `#34373e` | the edge of a card or table |
| `--line-soft` | `#edede8` | `#2b2e34` | between two rows |
| `--line-strong` | `#d6d6cf` | `#4d515b` | the edge of a button or field |
| `--line-hover` | `#9c9c95` | `#7d828e` | the same under the mouse |
| `--sign` | `#85878d` | `#8b909c` | lines of a diagram, a grey dot |
| `--ink` | `#1d1f22` | `#e9eaed` | text |
| `--ink-2` | `#3a3c41` | `#c8cbd2` | text in tables |
| `--muted` | `#5e6066` | `#a3a7b1` | text beside the text |
| `--on-ink` | `#ffffff` | `#17181b` | text on a ground of --ink: a chip that is on |
| `--on-ink-2` | `#d6d7da` | `#4a4c52` | its number |
| `--accent` | `#2c5bd8` | `#8fb0ff` | links, the focus, what runs |
| `--accent-strong` | `#1e44a8` | `#b5caff` | text on --picked (--accent-dark today) |
| `--accent-line` | `#c9d5f5` | `#3b4f82` | the edge of what runs |
| `--accent-paper` | `#fafbff` | `#1f2430` | its ground |
| `--fill` | `#2c5bd8` | `#3d68dc` | the main button |
| `--fill-bad` | `#b42318` | `#c23a2e` | the button that deletes |
| `--fill-bad-on` | `#912018` | `#a62f24` | the same under the mouse |
| `--on-fill` | `#ffffff` | `#ffffff` | text on both |
| `--run-soft` | `#e8eefc` | `#25345e` | pill: running |
| `--run-ink` | `#234cb8` | `#a9c1ff` | its text, SQL words |
| `--good` | `#1b8a4c` | `#3db873` | dot: succeeded |
| `--good-soft` | `#e5f4ea` | `#1c3b29` | pill: succeeded |
| `--good-ink` | `#1b6e3d` | `#8ad9a8` | its text, SQL texts |
| `--good-line` | `#cfe6d8` | `#2f5a41` | the edge of a good card |
| `--good-paper` | `#f4fbf6` | `#1c2621` | its ground |
| `--bad` | `#b42318` | `#f58d82` | dot: failed; errors, what deletes |
| `--bad-soft` | `#fdecec` | `#4a2422` | pill: failed |
| `--bad-line` | `#f3c9c4` | `#74382f` | the edge of an error |
| `--bad-paper` | `#fff6f5` | `#2a1f1f` | its ground |
| `--warn` | `#bf7a0f` | `#e0a63f` | dot: partial |
| `--warn-soft` | `#fcf1e1` | `#43321a` | pill: partial, waiting |
| `--warn-ink` | `#8a4b00` | `#f2c07d` | its text, SQL numbers |
| `--warn-line` | `#ebd3ae` | `#63502c` | the edge of a warning |
| `--warn-paper` | `#fcf6ea` | `#28231a` | its ground |
| `--dry` | `#6b4fc0` | `#a48cf0` | dot: dry run |
| `--personal` | `#6b4fc0` | `#bfa6ff` | Personal’s sign and line |
| `--dry-soft` | `#f3f0fa` | `#332b52` | pill: dry run; a note on Personal |
| `--dry-ink` | `#5338b0` | `#c6b6ff` | its text, bind names in SQL |
| `--dry-line` | `#d9d0f2` | `#4c4278` | the edge of a dry run |
| `--dry-paper` | `#fbfafe` | `#22202c` | its ground |
| `--added` | `#e9f6ee` | `#1a3325` | a line that came, in a comparison |
| `--added-ink` | `#145a31` | `#97deb2` | its text |
| `--removed` | `#fcedec` | `#3d2120` | a line that went |
| `--removed-ink` | `#8f1d14` | `#ffaea5` | its text |
| `--found` | `#ffe9a8` | `#5f4a12` | words that were looked for |
| `--found-now` | `#ffc95c` | `#86600f` | the one at the cursor |
| `--found-bad` | `#fbd9d5` | `#6a2c26` | a word that Promote found |
| `--bar-good` | `#8ccba3` | `#2f8f58` | a bar: a run that succeeded |
| `--bar-bad` | `#d9534a` | `#d9604f` | a bar: one that failed |
| `--bar-run` | `#9db8ff` | `#5b80e0` | a bar: one that runs |
| `--notice` | `#1d1f22` | `#3b3f49` | a notice, a tip |
| `--on-notice` | `#ffffff` | `#ffffff` | its text |
| `--on-notice-2` | `#c9cbd1` | `#c9cbd1` | its hint |
| `--notice-link` | `#9db8ff` | `#b5caff` | its button |
| `--notice-bad` | `#f97066` | `#f97066` | the edge of one that failed |
| `--log` | `#17181b` | `#0f1012` | the ground of a log |
| `--on-log` | `#d9dadd` | `#d9dadd` | its text |
| `--log-note` | `#f0b56a` | `#f0b56a` | what toft says in it |
| `--pdf` | `#55575c` | `#55575c` | round a PDF, which stays as it is |
| `--veil` | `rgb(20 21 24 / .32)` | `rgb(0 0 0 / .6)` | over the page, under a dialog |
| `--veil-drop` | `rgb(247 247 245 / .86)` | `rgb(23 24 27 / .88)` | over the page, as a file is dropped |
| `--shade` | `rgb(0 0 0 / .25)` | `rgb(0 0 0 / .65)` | the shadow of a dialog |
| `--shade-soft` | `rgb(0 0 0 / .12)` | `rgb(0 0 0 / .5)` | of a menu |
| `--shade-accent` | `rgb(44 91 216 / .22)` | `rgb(143 176 255 / .3)` | of a card that is held |
