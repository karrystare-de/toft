// The pages that are open: each in a tab, and one of them beside the page. They are kept in the
// page's memory only, never in the browser's storage: a tab's name may be an artifact's. A tab is of
// one level and shows in it alone, so that a level is gone back to where it was left; the page beside
// closes when its level is left.
import { computed, ref, shallowRef } from 'vue'
import type { RouteLocationNormalized, Router } from 'vue-router'
import { type Place, placeOf, stepOf } from './looking'
import { present, type Visit } from './visits'

export interface Tab {
  readonly id: string
  /** The level its page is in; null in Global, and undefined where no level is named, as at `/`. */
  readonly level: string | null | undefined
  readonly place: Place
  readonly name: string
}
/** How a tab was left: what its page held, and how far down it was. */
interface Left { visit: Visit; top: number }

const tabs = shallowRef<Tab[]>([])
const open = ref('') // the id of the tab the page is in
const left = new Map<string, Left>()
const last = new Map<Tab['level'], string>() // the tab each level was last seen in, by its id
let returning: Left | undefined // to a tab, and not by the browser's history
let pages: Router | undefined // that of the tabs, not of the page beside

export const current = computed(() => tabs.value.find((tab) => tab.id === open.value) ?? null)
/** The tabs of the level the page is in, in the order they were opened. */
export const shownTabs = computed(() => tabs.value.filter((tab) => tab.level === current.value?.level))
/** The place the page beside opened with, in the level it is of. */
export const beside = shallowRef<{ level: string | null; place: Place } | null>(null)

export const levelOf = (to: RouteLocationNormalized): string | null =>
  typeof to.params.level === 'string' ? to.params.level : null
const lastOf = (level: Tab['level']) => tabs.value.find((tab) => tab.id === last.get(level))
/** The tab for a page of `level` that names none: the one the reader is in, unless it is of another
 * level. */
function tabFor(level: Tab['level']): string {
  const now = current.value
  return (now && (now.level === level || now.level === undefined) ? now : lastOf(level))?.id ?? crypto.randomUUID()
}

/** Know which tab the page is in: each step of the browser's history is in one, so back and
 * forward go to it, also to one that was closed. To be called before `followVisits`. */
export function followTabs(router: Router): void {
  pages = router
  router.beforeEach(() => {
    if (open.value) left.set(open.value, { visit: present.value, top: window.scrollY })
  })
  router.afterEach((to, _from, failure) => {
    if (failure) return
    const { state } = window.history
    const level = levelOf(to) ?? (to.path.startsWith('/global') ? null : undefined)
    const id: string = state?.tab ?? tabFor(level)
    if (state?.tab !== id) window.history.replaceState({ ...state, tab: id }, '')
    last.set(level, id)
    const now = { id, level, place: placeOf(to, router), name: String(to.meta.title ?? '') }
    if (beside.value?.level !== now.level) beside.value = null
    const had = tabs.value.some((tab) => tab.id === id)
    tabs.value = had ? tabs.value.map((tab) => (tab.id === id ? now : tab)) : [...tabs.value, now]
    open.value = id
  })
}

/** What the page that `router` is at was found by is put out: wherever it goes from there, to its other side, a
 * tab or back to this one, it is a page as any other. */
export function forgetFound(router: Router): void {
  const { history, history: { state } } = router.options
  if (!stepOf(router).found) return
  history.replace(history.location, Object.assign(state, { found: undefined }))
  if (router === pages) tabs.value = tabs.value.map((tab) => (tab.id === open.value ? { ...tab, place: placeOf(router.currentRoute.value, router) } : tab))
}

/** What the page holds when a tab is gone back to. */
export const resumed = (): Visit | undefined => returning?.visit

/** How far down the page starts: where its tab was left, once. */
export function startsAt(): number {
  const top = returning?.top ?? 0
  returning = undefined
  return top
}

/** The page's name, for its tab. */
export function nameTab(name: string): void {
  if (current.value && current.value.name !== name) {
    tabs.value = tabs.value.map((tab) => (tab.id === open.value ? { ...tab, name } : tab))
  }
}

export function forgetTabs(): void {
  tabs.value = []
  left.clear()
  last.clear()
  open.value = ''
  beside.value = null
}

function goIn(router: Router, id: string, place: Place): Promise<unknown> {
  const { path, query } = router.resolve(place)
  const beside = typeof place === 'string' ? {} : place.state
  return router.push({ path, query, force: true, state: { ...beside, tab: id } })
}

/** Open `place` in a tab of its own, and go to it; done when it is there. */
export const openTab = (router: Router, place: Place): Promise<unknown> => goIn(router, crypto.randomUUID(), place)

export function goToTab(router: Router, tab: Tab | undefined): void {
  if (!tab || tab.id === open.value) return
  returning = left.get(tab.id)
  void goIn(router, tab.id, tab.place)
}

/** Go to where the reader was in `level`; to `first` when they were nowhere in it. */
export function goToLevel(router: Router, level: string | null, first: string): void {
  const tab = lastOf(level)
  if (tab) goToTab(router, tab)
  else void router.push(first)
}

/** The tab `step` after this one, around the end. */
export function nextTab(router: Router, step: number): void {
  const all = shownTabs.value
  const at = all.findIndex((tab) => tab.id === open.value)
  goToTab(router, all[(at + step + all.length) % all.length])
}

/** Close a tab; for the page's own, the one next to it opens. A level keeps its last. */
export function closeTab(router: Router, tab: Tab | null): void {
  const all = shownTabs.value
  if (!tab || all.length < 2) return
  const at = all.indexOf(tab)
  if (tab.id === open.value) goToTab(router, all[at + 1] ?? all[at - 1])
  tabs.value = tabs.value.filter((one) => one.id !== tab.id)
}
