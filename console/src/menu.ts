// The menu as it is left, kept on the server as the screens are (`asleft.ts`): the groups that its
// reader opened, by level, and whether it is folded, for every level at once. It is asked for
// once a level, with the first page of it, so nothing in the menu moves once it shows.
//
// It stands beside the page, or in a window under 1,000 px over it, as a drawer that closes as each page
// opens (`shell/MenuDrawer.vue`). A drawer is no fold: how the menu was left holds once the window is wide
// again. `style.css` has the same width where a rule goes by the window's.
import { computed, shallowRef } from 'vue'
import type { Router } from 'vue-router'
import { keep, keptOf, knowLeft } from './asleft'
import { awaitPages } from './pages'

const PERSONAL = 'personal'
/** What every level shares is Personal's to keep, and so is Global's menu: it is no level. */
const of = (level: string | null): [level: string, screen: string] => (level === null ? [PERSONAL, 'global-menu'] : [level, 'menu'])
const EVERYWHERE = [PERSONAL, 'everywhere'] as const

export const folded = computed(() => keptOf(...EVERYWHERE)?.folded === 'yes')
export const fold = (is: boolean): void => keep(...EVERYWHERE, { folded: is ? 'yes' : '' })

const small = window.matchMedia('(max-width: 999.98px)')
const isSmall = shallowRef(small.matches)
small.addEventListener('change', () => {
  isSmall.value = small.matches
  drawer.value = false
})
/** Whether the window has no room for the menu, or for a second page, beside the page. */
export const narrow = computed(() => isSmall.value)
/** Whether the menu is open over the page. */
export const drawer = shallowRef(false)
/** What the one button and the one key of the menu do, in a window of any width. */
export function turnMenu(): void {
  if (narrow.value) drawer.value = !drawer.value
  else fold(!folded.value)
}

/** Whether this part of the menu is open as its reader left it, else as it is by default: the groups are closed,
 * or the menu would be longer than the window is high. */
export const isLeftOpen = (level: string | null, part: string, byDefault = false): boolean =>
  ({ open: true, shut: false })[keptOf(...of(level))?.[part] ?? ''] ?? byDefault
export const leave = (level: string | null, part: string, open: boolean, byDefault = false): void =>
  keep(...of(level), { [part]: open === byDefault ? '' : open ? 'open' : 'shut' })

/** Have `router` wait with a page for the menu of its level, and for a moment for what is pinned and recent there as
 * the level opens. To be called before `followLeft`: it is asked for together with how the screen was left. */
export function followMenu(router: Router): () => void {
  let asked: Promise<void> | undefined
  router.beforeEach(({ path, params }, from) => {
    const level = path.startsWith('/global') ? null : params.level
    asked = typeof level === 'string' || level === null ? knowLeft(...of(level)) : undefined
    if (asked && typeof level === 'string' && level !== from.params.level) asked = asked.then(() => awaitPages(level))
  })
  return () => { router.beforeEach(() => asked) }
}
