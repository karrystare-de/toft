# 134: Tenants told apart at a glance

**What to build:** Each tenant has a colour and a number of its own, so a note or a run does not
go to the wrong employer.

**Blocked by:** None (can start at once)

**Status:** done

**Design:** "What the screen review settled", "Personal, tenant and global", "The global view"

**Port from:** Nothing: new in toft. From the screen review of 2026-12-25, points 61, 66.

## Acceptance criteria

- [x] Each tenant gets a colour of a fixed set as it is made, no two alike until the set is used
      up; the owner can change it on the Tenants screen and with `toft tenant`.
- [x] It is on the tenant's dot, its name in the switcher, a line under the header and the tab's
      icon, which is the tenant's letter, white on the colour; the tenant's name always stands
      beside it. Personal and Global keep theirs.
- [x] A colour that another tenant has, an archived one too, is swapped with it in one step, and
      the notice has Undo.
- [x] Matches the approved mockup (ticket 112).
- [x] A tenant keeps the number it got, so Alt+2 is the same one next year; a new one takes the
      next free number.
- [x] Archived tenants stand under "More" and are still found with Ctrl+K.
- [x] The colours keep their contrast, and differ for eyes that see red and green alike.
- [x] The README, the help text and this ticket's status are updated (`Status: done`, criteria
      ticked).

## Comments

- 2026-12-25: `LevelDot.vue` knows Personal or not; `TopBar.vue` gives a key by place, and
  `core/tenant.py` sorts by name. Ticket 96 shows the same colours on screen 34.
- 2026-12-25, from the approved mockup (ticket 112, board `Colours`): the sign is a small square
  with the tenant's number, as round dots stand for runs only. Personal is 1 and Global 0, for good.
  After nine there is no key, and Ctrl+K finds the level. toft gives the colours in this order, and
  from the ninth tenant on they repeat. No field holds a tenant's number or colour yet.

| Colour | Light | Dark | White on it | As a name, light | As a name, dark |
|---|---|---|---|---|---|
| blue | `#175cf7` | `#5097ff` | 5.37 | 4.61 | 5.53 |
| brown | `#7a4200` | `#ba904c` | 8.05 | 6.92 | 5.51 |
| teal | `#0d4f47` | `#79d5e3` | 9.43 | 8.10 | 9.55 |
| pink | `#b0108f` | `#fd71c2` | 6.33 | 5.44 | 6.38 |
| olive | `#786900` | `#e6d83c` | 5.49 | 4.72 | 10.94 |
| wine | `#520716` | `#f5a9ad` | 14.99 | 12.88 | 8.56 |
| navy | `#161b48` | `#cceafc` | 16.34 | 14.05 | 12.85 |
| slate | `#54586a` | `#8b9c9d` | 7.04 | 6.05 | 5.63 |
- 2026-12-26, built: both are columns of the tenant list (its schema 3), given to today's tenants in
  the order they stood in, so no key moved. `tenant.set_colour` is an operation of its own, as the
  settings are texts that show in their own tenant only. The lowest free number is next; no operation
  deletes a tenant, so today none becomes free. The ninth tenant gets the colour that the fewest
  active ones have. The list under "More" shows each one's key too, and the colours stand on a
  tenant's own page as well as in the table. Dark tones are in `style.css` as `light-dark()`: ticket
  132 has to set `color-scheme` there, and nothing here.
