# 131: Colours by name, one form for times, dots for runs only

**What to build:** Every colour has a name in one place, every time is written one way, and a
coloured dot says how a run went and nothing else.

**Blocked by:** 48 Notebooks in the console, 50 The Projects and Runtimes screens, 63 Stages and
starting a project from a design, 97 The vault screen and copy without showing, 98 Use here:
personal items in a tenant

**Status:** ready-for-agent

**Design:** "Console QoL", "What the screen review settled"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 62 (first
step), 65, 67.

## Acceptance criteria

- [ ] No line of the front end holds a raw colour outside the one file that names them; a test
      refuses a new one. The pages look as before, pixel for pixel but for the dots.
- [ ] One function writes times as the mockups do ("today 09:58", "yesterday", "24 Dec"), with
      the whole moment on hover; seconds stand on a run's page only.
- [ ] Dots stand for the state of runs. Personal's rows have a word and a lock, "asks twice" has
      words, levels keep their own sign.
- [ ] Text and signs keep a contrast of 4.5 to 1 and 3 to 1.
- [ ] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: 176 lines of `style.css` held a raw colour on 2026-12-25, and `editor/sql.ts` has
  its own. `time.ts` has `startedAt` and `ago`; the document page cuts a date by hand.
