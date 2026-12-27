# 132: The dark look

**What to build:** The console is dark when the computer is, or when the owner says so.

**Blocked by:** 112 Mockups: what the screen review adds, 131 Colours by name, one form for
times, dots for runs only

**Status:** done

**Design:** "What the screen review settled", "Console QoL"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 62, second
step.

## Acceptance criteria

- [x] It follows the computer as it changes, and a switch (light, dark, as the computer) is kept
      for all levels; a page never flashes white first.
- [x] Every screen, the editor, diagrams, the graph, diffs, pills, the grid and JupyterLab
      inside the console are dark; pictures and PDFs stay as they are; printing is light.
- [x] Text and signs keep their contrast in both looks, held by a test over the named colours;
      forced colours still work.
- [x] Matches the approved mockup (ticket 112).
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `style.css` fixes `color-scheme: light`. JupyterLab has a theme setting of its own
  (ticket 48).
- 2026-12-25, from the approved mockup (ticket 112, board `Dark`): the switch stands at the foot
  of the menu, and Ctrl+K has it too. The dark colours are in ticket 131's table. The tab's icon keeps
  the light colour, as the browser's tabs do not follow toft. The look has to be known before the page
  is drawn, else it flashes white.
- 2026-12-27, from ticket 131: every colour is in `console/src/colours.css`, so this ticket gives each
  a second one there. The table lacks a dark colour for `--teal-soft`, `--teal-ink`, `--log-found`, `--wash`,
  `--drawing`, `--halo` and the graph's `--kind-…`; the levels' `--tone-…` have theirs.
  `tests/contrast.test.ts` measures the light ones; `LOOKS` there takes the dark ones too. A canvas and the tab's icon take
  a value by `src/colours.ts` (`valueOf`, `lightOf`), so the graph has to be drawn again when the look
  changes. `lightOf` reads the first of two colours, so `vite.config.ts` has the built page keep
  `light-dark(…)` as it is written. A dot on a picked chip has a ring of `--on-ink`, and `opacity` stands only
  where `tests/contrast.test.ts` lists why.
- 2026-12-28, built. The design has the calls ("What the screen review settled"). What the board and
  ticket 131's table do not have was chosen here: `--teal-soft`, `--teal-ink`, `--drawing`, `--halo`, the
  graph's `--kind-…`, a new name `--same` (the picked word where it stands again in a text), and the white that
  a picture stands on. `--found` is `#4b390c` in place of the table's `#5f4a12`, on which grey text had 3.5 to 1.
  `--on-fill`, `--on-notice`, `--on-log`, `--log-note`, `--log-found`, `--notice-bad`, `--pdf` and `--wash` are the
  same in both looks.
- 2026-12-28, for the tickets that go on:
  - *A new colour* needs both values at its name, or its line in `ALIKE` of `tests/contrast.test.ts`.
  - *Ticket 133* rebuilds the menu: the switch is one line in `SideNav.vue`, `<LookSwitch />`, and shows
    only while the menu is not folded. Ctrl+K has it always.
  - *A new JupyterLab* has to be looked at in the frame again, in both looks: that it follows, and that only a
    pick is written, rests on how it reads and writes its settings, and on its command `apputils:change-theme`
    (`lab.js`). `tests/lab.test.ts` has a JupyterLab that does it as 4.7 does.
- 2026-12-28, after the two reviews. A diagram with colours of its own stays light, and paper is light in every
  editor. A pick in JupyterLab is written whole at the first try: its `adaptive-theme` is left alone. No page
  brings Personal's catalog up to date (`as_it_stands` in `toft.session`).
