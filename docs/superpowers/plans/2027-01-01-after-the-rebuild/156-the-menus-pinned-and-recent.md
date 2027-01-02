# 156: The menus, Pinned and Recent

**What to build:** The menu as the owner asked for it: Global is reached by the name toft, Alt+0 and G 0; at Global five entries and the levels; above all groups
Pinned and Recent, with `pin` on every page that has a title.

**Blocked by:** 152 The mockups of January approved, 155 Pages seen and pinned

**Status:** done

**Design:** "The menus and the Global dashboard", "Pinned and recent" (`docs/superpowers/specs/2027-01-01-after-the-rebuild-design.md`)

**Mockup:** board Pinned of https://claude.ai/artifact/QqP13S1zJPrGwi8TG26Ush, approved by the owner

**Port from:** nothing: new in toft.

## Acceptance criteria

- [x] No level's menu names Global, and the name **toft** leads there; its tip says so. Every screen of Global is still reached by its address and by G.
- [x] At Global the menu has Overview, Schedule, Tenants, Running, Doctor and backups, then each level with dot, name and number. Until 176 is built Running is not there.
- [x] Pinned and Recent work by mouse and keyboard: open, move a pin, take it off, give it a name, "All of them", "Forget recent".
- [x] **Alt+.** pins and takes off on every page with a title. Alt+P is free of it, and the list of keys and the design's table say so.
- [x] The Knowledge home and Ctrl+K show the same two lists.
- [x] With 12 pins and 8 recent the whole menu is reached at 768 px height, and at 1,024 px width nothing is cut off.
- [x] The menu draws without waiting for the lists, and nothing jumps when they come.
- [x] Global has no Pinned and no Recent. In a level the groups under the two lists are closed but for the one of the open page; one that was opened stays open.
- [x] After G, 1 to 9 open the first nine pins. Alt+1 to 9 stay the levels'.
- [x] What is open now is not in Recent, so nothing moves under the mouse as one clicks.
- [x] The README, the help text and the design where this makes it false are updated, and this ticket's status (`Status: done`,
      criteria ticked).

## Comments

**The tests** (all in `console/tests/`, but for the last):

1. `menus.test.ts`, "no menu names Global…", "the name and Alt+0 lead to where Global was left…", "every screen that Global has is still reached by G…";
   each address of Global is opened by `pressed.test.ts` and `inside.test.ts`.
2. `menus.test.ts`, "has its own pages and no groups…". Running comes with 176.
3. `quicks.test.ts`, "by keyboard", "by mouse" and "on every page of a level"; `opened.test.ts` for "All of them" and "Forget recent".
4. `pin.test.ts`, each page with a title; "leaves Alt+P to what has it"; `everykey.test.ts` holds the design's table to the keys.
5. `knowledgeviews.test.ts` and `palette.test.ts`.
6. Layout, which no test in CI can see: measured in headless Edge at 1,440 and 1,024 by 768, light and dark, with 12 pins and 8 recent, with
   few, with none, in an archived level and at Global. The numbers are in the pull request (#299).
7. `quicks.test.ts`, "are there with the menu…" and "that come after the menu was drawn open nothing under the mouse"; `tests/unit/console/test_asleft.py` for
   the answer that brings both. That no entry moves was measured in Edge too.
8. `quicks.test.ts`, "are each level’s own, and Global has none"; `menus.test.ts`, "the groups are closed…", "a group that one opened stays open…".
9. `going.test.ts`, "G and a number".
10. `quicks.test.ts`, "have nothing that is open now…" and "nothing moves under the mouse".
11. `console/README.md`, `src/toft/console/README.md`, `src/toft/artifacts/README.md`, and the sections "Pinned and Recent", "G and a letter" and "Ctrl+K" of
    `docs/superpowers/specs/2026-12-13-toft-design.md`.

**Not tried:** Alt+. in a real window with a Vietnamese input method switched on. Headless Edge was sent the key as such a method sends it (`Process`, by its
place), also in the middle of a word.
