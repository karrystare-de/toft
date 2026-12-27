// Screens open as they were left: what is picked on one is kept on the server, by its level and its
// address (`artifacts.keep_screen`), and an address with nothing in it opens the screen with that.
// What a screen keeps is in one table (`keeps.ts`). Nothing typed is among it, and nothing is kept in
// the browser but the address itself.
//
// An address says how its page opens. One with a filter in it wins, whole; so does a step of the
// browser's history (back, forward, a reload), a tab that is gone back to, and a link that looks for
// something typed. What such a link brought is not its reader's: it is `came` with, and is kept only
// once it is picked on the page itself.
//
// The server is asked as the page is gone to, so its list is asked for once, with the filters: a page
// that remembers what is kept would be wrong after another tab picked, and could not know what is gone.
// It has a moment to answer (`waitsFor`); after that the page opens with what this one knows, and stays
// so. Tried the other way too, with what this one knows first and the server's word after it: with
// 100,000 runs that shows the address 35 ms sooner and the list no sooner, and asks for it twice each
// time another tab picked.
import { shallowReactive, shallowRef, type ShallowRef } from 'vue'
import { type RouteLocationNormalized, type Router, START_LOCATION } from 'vue-router'
import { get, inLevel, post, sayLast } from './api'
import { type Keeps, keepsAt, lapsed } from './keeps'
import { useLastWord } from './lastword'
import { notActive } from './levels'
import { cameTo, type Step } from './looking'

type Values = Record<string, string>
/** A filter that was kept and names what is not there any more; its name is not known of a thing that
 * went without one. */
export interface Gone { filter: string; value: string; name: string | null; why: 'gone' | 'archived' | 'lapsed' }
/** `everywhere`: with the menu, what every level shares. */
interface Left { kept: Values; names?: Values; gone?: Gone[]; everywhere?: Values }

/** How long the server has to say how a screen was left, in ms: longer the first time, when the other
 * way is a page without its filters, and a console that has just started takes 0.3 s. */
const waitsFor = (address: string): number => (known.has(address) ? 300 : 1500)
const PAUSE = 300 // ms after a pick, for the next one to go with it

// -- what is kept ---------------------------------------------------------------------------------

const known = shallowReactive(new Map<string, Values>()) // by the address, as this page has it
/** What the things are called that filters hold the ids of: in no address and no step, so a page that
 * is reloaded asks for them again. */
export const names = shallowReactive(new Map<string, string>())
const waiting = new Map<string, Values>() // picked, and not sent yet
const toSend = shallowRef(false)
let timer: number | undefined
let sent: Promise<unknown> = Promise.resolve() // the last one that went, over when it is answered

const addressOf = (level: string, screen: string): string => inLevel(level, 'screens', screen)
export const keptOf = (level: string, screen: string): Values | undefined => known.get(addressOf(level, screen))
const without = (some: Values): Values => Object.fromEntries(Object.entries(some).filter(([, value]) => value))

/** Keep what `changed` on a screen, by its name; '' is the default. Quick picks go in one request, in
 * their order. A level that can't be changed keeps nothing, and that is no error; nor is a console that
 * is away: the page is right as it is, and only the next one is not. */
export function keep(level: string, screen: string, changed: Values): void {
  const address = addressOf(level, screen)
  known.set(address, without({ ...known.get(address), ...changed }))
  if (notActive(level)) return
  waiting.set(address, { ...waiting.get(address), ...changed })
  toSend.value = true
  clearTimeout(timer)
  timer = window.setTimeout(send, PAUSE)
}
function take(): [string, Values][] {
  clearTimeout(timer)
  const all = [...waiting]
  waiting.clear()
  toSend.value = false
  return all
}
/** Send what is not sent yet: done when the server has all of it. */
function send(): Promise<unknown> {
  for (const [address, changed] of take()) {
    sent = sent.then(() => post(address, { changed })).catch(() => undefined)
  }
  return sent
}
/** For the whole page: what was picked last goes out with it. */
export function useKeeping(): void {
  useLastWord(() => toSend.value, () => { for (const [address, changed] of take()) sayLast(address, { changed }) })
}
/** For a test: a page that starts anew knows nothing. */
export function forgetLeft(): void {
  take()
  known.clear()
  names.clear()
  sent = Promise.resolve()
}

/** How a screen was left, once what was just picked is kept; what this page knows when the server is
 * late or can't say. */
export async function leftOf(level: string, screen: string): Promise<Left> {
  const address = addressOf(level, screen)
  let late: number | undefined
  const said = await Promise.race([
    send().then(() => get<Left>(address)).catch(() => null),
    new Promise<null>((over) => { late = window.setTimeout(() => over(null), waitsFor(address)) }),
  ])
  clearTimeout(late)
  if (said) known.set(address, said.kept)
  if (said?.everywhere) known.set(addressOf('personal', 'everywhere'), said.everywhere)
  for (const [filter, name] of Object.entries(said?.names ?? {})) names.set(said?.kept[filter] ?? '', name)
  return said ?? { kept: known.get(address) ?? {} }
}
/** Ask how it was left, unless this page knows; when the server can't say, it is as it is by default. */
export async function knowLeft(level: string, screen: string): Promise<void> {
  const address = addressOf(level, screen)
  if (known.has(address)) return
  await leftOf(level, screen)
  if (!known.has(address)) known.set(address, {})
}

// -- what is picked --------------------------------------------------------------------------------

/** What to keep of a pick that `changed` something on a page, whose filters are `all` now: what hides
 * something is kept as it now is, but for what a link brought (`came`), and an order or a view when it
 * is what changed. */
function picked({ hides, looks = [] }: Keeps, changed: Values, all: Values, came: readonly string[]): Values {
  const filters = Object.keys(hides)
  return {
    ...(filters.some((name) => name in changed) ? Object.fromEntries(filters.map((name) => [name, came.includes(name) ? '' : all[name] ?? ''])) : {}),
    ...Object.fromEntries(looks.filter((name) => name in changed).map((name) => [name, all[name] ?? ''])),
  }
}
/** The page picks: what its next step in the history says of it, and what of it is kept. `changed`: what
 * is picked now, and `all` that is. */
export function pickedOn(router: Router, changed: Values, all: Values): Pick<Step, 'came' | 'left'> {
  const { path } = router.currentRoute.value
  const at = keepsAt(path)
  if (!at) return {}
  const [came, left] = Object.values(cameTo(router)).map((some) => some.filter((name) => !(name in changed)))
  const now = picked(at.keeps, changed, all, came ?? [])
  if (Object.keys(now).length) keep(at.level, at.screen, now)
  return { came, left }
}
/** What "Clear filters" takes back on the page at `path`, of `names`: an order and a view stay. */
export function clearedOn(path: string, names: readonly string[]): string[] {
  const { looks = [], places = [] } = keepsAt(path)?.keeps ?? {}
  return names.filter((name) => !looks.includes(name) && !places.includes(name))
}

// -- how a page opens ------------------------------------------------------------------------------

const gone = new WeakMap<Router, ShallowRef<Gone[]>>()
/** What was left out as the page of `router` was opened: said until its reader goes on. */
export function goneOn(router: Router): ShallowRef<Gone[]> {
  const its = gone.get(router) ?? shallowRef([])
  gone.set(router, its)
  return its
}

const leaving = new WeakMap<Router, RouteLocationNormalized>() // where a router is on its way to
/** Whether another page is on its way, which may take a moment: what a timer of this one still picks
 * would call it off. */
export const isLeaving = (router: Router): boolean =>
  (leaving.get(router)?.path ?? router.currentRoute.value.path) !== router.currentRoute.value.path

const BACK: Step = {} // of the browser's own steps: they are as they were
/** Have `router` open a screen as it was left. To be called before anything else wraps its `push`. */
export function followLeft(router: Router): void {
  let going: Step | null = null // to the place that is gone to, by its state; none as the page loads
  const { push, replace } = router
  const told = (to: Parameters<typeof push>[0]) => { going = { ...(typeof to === 'object' ? to.state as Step | undefined : undefined) } }
  router.push = (to) => { told(to); return push(to) }
  router.replace = (to) => { told(to); return replace(to) }
  router.options.history.listen(() => { going = BACK })

  /** Whether `to` opens as it was left. */
  function opensAsLeft(to: RouteLocationNormalized, from: RouteLocationNormalized): boolean {
    if (Object.keys(to.query).length || !keepsAt(to.path)) return false
    const by: Step | null = going ?? (from === START_LOCATION ? window.history.state as Step | null : BACK)
    if (by === BACK || (!going && by?.tab)) return false // a step back, or a reload
    return !by?.came && !Object.values(by?.typed ?? {}).some(Boolean)
  }
  let left: Gone[] = []
  router.beforeEach((to) => { leaving.set(router, to) })
  router.beforeEach(async (to, from) => {
    if (!to.redirectedFrom) left = []
    const [mine, at] = [going, keepsAt(to.path)]
    if (!at || !opensAsLeft(to, from)) return true
    const said = await leftOf(at.level, at.screen)
    if (mine !== going) return true // the reader went on meanwhile
    const { hides, looks = [] } = at.keeps
    const old = Object.keys(hides).filter((name) => lapsed(at.keeps, name, said.kept[name] ?? ''))
    left = [...said.gone ?? [], ...old.map((filter): Gone => ({ filter, value: said.kept[filter] ?? '', name: null, why: 'lapsed' }))]
    const query = without(Object.fromEntries([...Object.keys(hides), ...looks].map((name) => [name, old.includes(name) ? '' : said.kept[name] ?? ''])))
    if (left.length) keep(at.level, at.screen, Object.fromEntries(left.map(({ filter }) => [filter, query[filter] ?? ''])))
    return Object.keys(query).length ? { path: to.path, query, state: { came: [], left: Object.keys(query) } } : true
  })
  const over = (to: RouteLocationNormalized) => { if (leaving.get(router) === to) leaving.delete(router) }
  router.onError((_error, to) => over(to))
  router.afterEach((to, _from, failure) => {
    over(to)
    if (failure) return
    goneOn(router).value = left
    left = []
  })
}
