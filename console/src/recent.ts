// What was open for two seconds goes first in Recent: the level keeps the last hundred (`artifacts.visit`). That
// is no run, and nobody is told when it could not be kept. Who walks through a list, or turns a filter, leaves
// no trail: each other address begins its two seconds anew, and a page in the background has none. One that comes
// back to the front counts again, once for each return: a tab that is open for days was open on each of them.
//
// A page is kept by its address after the level. Of its query only the filters are in it that are picked from a
// list (`KEEPS`, `hides`): what is typed, a tab and a day are its reader's alone. The server holds it to the same
// (`toft/artifacts/addresses.py`), and refuses an address with anything else in it.
import { computed, type ComputedRef, onBeforeUnmount, type Ref, shallowReactive, watch } from 'vue'
import type { RouteLocationNormalizedLoaded, Router } from 'vue-router'
import { inLevel, post } from './api'
import { type Keeps, KEEPS, lapsed, saidOf } from './keeps'
import { levelNamed, notActive } from './levels'
import { lookAgain } from './pages'

const OPEN = 2000 // ms
const LONGEST = 200 // characters of a title
/** The screens that go on to the document or the design that was changed last: that one is told of. */
export const GOES_ON: readonly string[] = ['documents', 'design']
/** Those that are not kept: what goes on to another, and the list of all that is. */
const NOT_KEPT: readonly string[] = [...GOES_ON, 'recent']
/** Of a screen, the filters that only a link sets and that name a thing, as what is picked does. */
const BY_LINK: Record<string, Record<string, string>> = { runs: { artifact: 'Artifact' } }

export interface Page {
  level: string
  /** Its address after the level, as `artifacts.pages` gives it: `runs?status=failed`. */
  page: string
  /** What it is called; null for the page of a thing that has not said so yet, and may be of none. The ids in
   * it the server reads as the names that their things have. */
  title: string | null
}

/** The page at `to`, as it is pinned and kept, or null for one that is not: Global's, one that goes on to
 * another, and a screen that is still to come. `title`: what it said that it is called. */
export function pageAt(to: RouteLocationNormalizedLoaded, title: string | null): Page | null {
  const [, screen] = /^\/l\/:level\/([^:]+?)(?:\/:[^/]+)?$/.exec(to.matched.at(-1)?.path ?? '') ?? []
  const level = to.params.level
  if (screen === undefined || typeof level !== 'string' || to.meta.isLater) return null
  const named = Object.entries(to.params).find(([name]) => name !== 'level')?.[1]
  const at = screen.split('/').map(encodeURIComponent).join('/')
  if (named !== undefined) {
    // what a level's list keeps says nothing of another level
    return screen === 'tenants' && named !== level ? null : { level, page: `${at}/${encodeURIComponent(String(named))}`, title }
  }
  if (NOT_KEPT.includes(screen)) return null
  const filters = filtersAt(screen, to.query)
  const query = filters.map(([name, value]) => `${name}=${encodeURIComponent(value)}`).join('&')
  const words = filters.map(([name, value]) => wordsOf(screen, name, value, level)).join(' · ')
  // the server knows this form, as it gives a list another title when it keeps it without a filter (`without`)
  return { level, page: query ? `${at}?${query}` : at, title: [String(to.meta.title), words].filter(Boolean).join(': ').slice(0, LONGEST) }
}

/** The filters in the query of a screen that are kept, in the order of its table, without what it has no more. */
function filtersAt(screen: string, query: RouteLocationNormalizedLoaded['query']): [name: string, value: string][] {
  const keeps = Object.hasOwn(KEEPS, screen) ? KEEPS[screen] : undefined
  return [...Object.keys(keeps?.hides ?? {}), ...Object.keys(BY_LINK[screen] ?? {})].flatMap((name): [string, string][] => {
    const value = query[name]
    if (typeof value !== 'string') return []
    const old = keeps ? lapsed(keeps, name, value) : []
    const rest = old.length ? value.split(',').filter((one) => !old.includes(one)).join(',') : value
    return rest ? [[name, rest]] : []
  })
}
function wordsOf(screen: string, filter: string, value: string, level: string): string {
  const byLink = BY_LINK[screen]?.[filter]
  const said = byLink ? { name: byLink, value } : saidOf(KEEPS[screen] as Keeps, filter, value, level, (id) => id)
  return `${said.name} ${said.value}`
}

const openNow = shallowReactive(new Set<ComputedRef<Page | null>>())
/** The addresses of what is open now in `level`: the page, the one beside it, and what shows over one of them. */
export const openPages = (level: string): string[] => [...openNow].flatMap(({ value: one }) => (one?.level === level ? [one.page] : []))

/** Tell of the pages of `router` that are open for two seconds. `title`: what the one that is open is called. */
export const useRecent = (router: Router, title: Ref<string | null>): void => useRecentWhile(() => pageAt(router.currentRoute.value, title.value))
/** The same of what shows over a page and has one of its own, as an entry in the Schedule. */
export function useRecentWhile(page: () => Page | null): void {
  let timer: number | undefined
  let isTold = false
  /** Its tab was behind another, or its window was not the one that is worked in. */
  let wasAway = document.hidden
  const here = computed(page)
  openNow.add(here)
  const address = computed(() => here.value && `${here.value.level} ${here.value.page}`)
  /** Whether it says what it is called, in a level that can keep it. */
  const counts = computed(() => !!here.value?.title && !!levelNamed(here.value.level) && !notActive(here.value.level))

  function tell(): void {
    if (!here.value) return
    isTold = true
    const { level, page, title: called } = here.value
    void post(inLevel(level, 'pages', 'visit'), { page, title: called }).then(() => lookAgain(level)).catch(() => undefined)
  }
  function begin(): void {
    clearTimeout(timer)
    timer = undefined
    if (!isTold && counts.value && !document.hidden) timer = window.setTimeout(tell, OPEN)
  }
  function comeBack(): void {
    if (!wasAway) return
    wasAway = isTold = false
    begin()
  }
  function turn(): void {
    if (!document.hidden) return comeBack()
    wasAway = true
    begin()
  }
  // the focus can go to a frame of the page too, and its reader is not away then
  const blur = (): void => { wasAway ||= !document.hasFocus() }
  watch(address, () => { isTold = false; begin() }, { immediate: true, flush: 'post' })
  watch(counts, begin, { flush: 'post' })
  document.addEventListener('visibilitychange', turn)
  window.addEventListener('blur', blur)
  window.addEventListener('focus', comeBack)
  onBeforeUnmount(() => {
    openNow.delete(here)
    clearTimeout(timer)
    document.removeEventListener('visibilitychange', turn)
    window.removeEventListener('blur', blur)
    window.removeEventListener('focus', comeBack)
  })
}
