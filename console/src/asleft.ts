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
//
// The server can't keep all of it: another process may have its catalog, and an archived level keeps
// nothing. What it did not say it has is `unkept`: this page goes by that before the server's word, as
// long as it is open, and sends it with the next thing that is picked. Nobody is told, but by what asks
// for it (`onKept`), and nothing is sent again by the clock.
import { onBeforeUnmount, shallowReactive, shallowRef, type ShallowRef } from 'vue'
import { type RouteLocationNormalized, type Router, START_LOCATION } from 'vue-router'
import { type Failure, failureOf, get, inLevel, post, sayLast } from './api'
import { type Keeps, keepsAt, lapsed } from './keeps'
import { useLastWord } from './lastword'
import { notActive } from './levels'
import { cameTo, type Step, typedOn } from './looking'
import { knowPages, type Pages, pagesOf } from './pages'

type Values = Record<string, string>
/** A filter that was kept and names what is not there any more; its name is not known of a thing that
 * went without one. */
export interface Gone { filter: string; value: string; name: string | null; why: 'gone' | 'archived' | 'lapsed' }
/** `everywhere`: with the menu, what every level shares; `pages`: with a level's, its Pinned and Recent. */
interface Left { kept: Values; names?: Values; gone?: Gone[]; everywhere?: Values; pages?: Pages }

/** How long the server has to say how a screen was left, in ms: longer the first time, when the other
 * way is a page without its filters, and a console that has just started takes 0.3 s. */
const waitsFor = (address: string): number => (known.has(address) ? 300 : 1500)
const PAUSE = 300 // ms after a pick, for the next one to go with it

// -- what is kept ---------------------------------------------------------------------------------

const known = shallowReactive(new Map<string, Values>()) // by the address, as this page has it
/** What the things are called that filters hold the ids of: in no address and no step, so a page that
 * is reloaded asks for them again. */
export const names = shallowReactive(new Map<string, string>())
/** What was picked here and the server has not said it has, by the address and the name; `sent`: it is on
 * its way. */
const unkept = new Map<string, { level: string; picks: Map<string, { value: string; sent: boolean }> }>()
const turned = new Map<string, number>() // how often something was picked, by the address
const toSend = shallowRef(false) // something was picked that was not sent yet
type Hears = (names: readonly string[], failure: Failure | null) => void
const heard = new Map<string, Set<Hears>>() // who hears what came of a pick, by the address
let timer: number | undefined
let sent: Promise<unknown> = Promise.resolve() // the last one that went, over when it is answered

const addressOf = (level: string, screen: string): string => inLevel(level, 'screens', screen)
const EVERYWHERE = addressOf('personal', 'everywhere')
export const keptOf = (level: string, screen: string): Values | undefined => known.get(addressOf(level, screen))
const without = (some: Values): Values => Object.fromEntries(Object.entries(some).filter(([, value]) => value))
/** Whether the server has said that it has what was picked last of `name` on a screen. */
export const isKept = (level: string, screen: string, name: string): boolean => !unkept.get(addressOf(level, screen))?.picks.has(name)
const timesAt = (address: string): number => turned.get(address) ?? 0

/** Keep what `changed` on a screen, by its name; '' is the default. Quick picks go in one request, in
 * their order. */
export function keep(level: string, screen: string, changed: Values): void {
  const address = addressOf(level, screen)
  const { picks } = unkept.get(address) ?? { picks: new Map() }
  unkept.set(address, { level, picks })
  for (const [name, value] of Object.entries(changed)) picks.set(name, { value, sent: false })
  turned.set(address, timesAt(address) + 1)
  known.set(address, without({ ...known.get(address), ...changed }))
  if (notActive(level)) return
  toSend.value = true
  clearTimeout(timer)
  timer = window.setTimeout(send, PAUSE)
}
/** What is to be sent once something was picked, a request for each address: what could not be kept
 * before goes with it. `over` is told what went wrong, or null: the server has it. */
function take(): { address: string; changed: Values; over: (failure: Failure | null) => void }[] {
  clearTimeout(timer)
  if (!toSend.value) return []
  toSend.value = false
  return [...unkept].flatMap(([address, { level, picks }]) => {
    const now = notActive(level) ? [] : [...picks].filter(([, pick]) => !pick.sent)
    for (const [, pick] of now) pick.sent = true
    const over = (failure: Failure | null) => {
      for (const [name, pick] of now) {
        pick.sent = false
        if (!failure && picks.get(name) === pick) picks.delete(name) // else another was picked meanwhile
      }
      for (const hear of heard.get(address) ?? []) hear(now.map(([name]) => name), failure)
    }
    return now.length ? [{ address, changed: Object.fromEntries(now.map(([name, { value }]) => [name, value])), over }] : []
  })
}
/** Send what is not sent yet: done when the server has answered to all of it. */
function send(): Promise<unknown> {
  for (const { address, changed, over } of take()) {
    sent = sent.then(() => post(address, { changed })).then(() => over(null), (error: unknown) => over(failureOf(error)))
  }
  return sent
}
/** Have `hear` told the names of what was picked on a screen, each time the server has it, as another tab may
 * show it too, or did not take it, with why. What this gives ends it. */
export function onKept(level: string, screen: string, hear: Hears): () => void {
  const address = addressOf(level, screen)
  const all = heard.get(address) ?? new Set()
  heard.set(address, all.add(hear))
  return () => { all.delete(hear) }
}
/** For the whole page: what was picked last goes out with it. */
export function useKeeping(): void {
  useLastWord(() => toSend.value, () => {
    for (const { address, changed, over } of take()) {
      sayLast(address, { changed })
      over(null) // nobody hears whether it does
    }
  })
}
/** For a test: a page that starts anew knows nothing. */
export function forgetLeft(): void {
  take()
  for (const all of [known, names, unkept, turned]) all.clear()
  sent = Promise.resolve()
}

/** Go by the server's word of how the screen at `address` was left, but for what was picked here and it
 * does not have. `times`: how often something had been picked there when it was asked; since then its
 * word is an old one. */
function hear(address: string, kept: Values, times: number): void {
  if (timesAt(address) !== times) return
  const mine = [...unkept.get(address)?.picks ?? []].map(([name, { value }]) => [name, value])
  known.set(address, without({ ...kept, ...Object.fromEntries(mine) }))
}
/** Ask how a screen was left, once what was just picked is sent: null when the server can't say, else
 * what has this page go by the answer. */
function ask(address: string): Promise<(() => Left) | null> {
  const [times, folds] = [timesAt(address), timesAt(EVERYWHERE)]
  return send().then(() => get<Left>(address)).then((said) => () => {
    hear(address, said.kept, times)
    if (said.everywhere) hear(EVERYWHERE, said.everywhere, folds)
    for (const [filter, name] of Object.entries(said.names ?? {})) names.set(said.kept[filter] ?? '', name)
    const picks = unkept.get(address)?.picks
    return { ...said, kept: known.get(address) ?? {}, gone: said.gone?.filter(({ filter }) => !picks?.has(filter)) }
  }, () => null)
}
/** What `asked` comes to; null once the server is late (`waitsFor`). */
async function inTime<T>(asked: Promise<T>, address: string): Promise<T | null> {
  let late: number | undefined
  const over = new Promise<null>((done) => { late = window.setTimeout(() => done(null), waitsFor(address)) })
  return Promise.race([asked, over]).finally(() => clearTimeout(late))
}

/** How a screen was left; what this page knows of it when the server is late or can't say. */
export async function leftOf(level: string, screen: string): Promise<Left> {
  const address = addressOf(level, screen)
  return (await inTime(ask(address), address))?.() ?? { kept: known.get(address) ?? {} }
}
/** Ask how it was left, unless this page knows. It is as it is by default when the server can't say, and
 * while it is late: its answer then counts all the same, unless something was picked meanwhile. */
export async function knowLeft(level: string, screen: string): Promise<void> {
  const address = addressOf(level, screen)
  if (known.has(address)) return
  const asked = ask(address)
  /** The lists that came with it, unless who shows them was told of newer ones. */
  const hearPages = (said?: Left) => { if (said?.pages && !pagesOf(level)) knowPages(level, said.pages) }
  hearPages((await inTime(asked, address))?.())
  if (known.has(address)) return
  known.set(address, {})
  void asked.then((late) => { if (!turned.has(address)) hearPages(late?.()) })
}

// -- what is picked --------------------------------------------------------------------------------

/** What to keep of a pick that `changed` something on a page, whose filters are `all` now: what hides
 * something is kept as it now is, but for what a link brought (`came`), and an order or a view when it
 * is what changed. */
function picked({ hides, looks = {} }: Keeps, changed: Values, all: Values, came: readonly string[]): Values {
  const filters = Object.keys(hides)
  return {
    ...(filters.some((name) => name in changed) ? Object.fromEntries(filters.map((name) => [name, came.includes(name) ? '' : all[name] ?? ''])) : {}),
    ...Object.fromEntries(Object.keys(looks).filter((name) => name in changed).map((name) => [name, all[name] ?? ''])),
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
  const { looks = {}, places = [] } = keepsAt(path)?.keeps ?? {}
  return names.filter((name) => !(name in looks) && !places.includes(name))
}

const typedIn = new WeakMap<Router, Set<() => void>>()
/** For a page with a field to look for something: `drop` empties it as the line over the page shows all.
 * What is in it may not be asked for yet, or be in the page's memory alone. */
export function useAllShown(router: Router, drop: () => void): void {
  const its = typedIn.get(router) ?? new Set()
  typedIn.set(router, its.add(drop))
  onBeforeUnmount(() => { its.delete(drop) })
}
/** Show all there is on the page of `router`: an order and a view stay. */
export function showAll(router: Router): void {
  const { path, query: now } = router.currentRoute.value
  const isOfTyped = keepsAt(path)?.keeps.ofTyped
  const typed = isOfTyped ? typedOn(router) : {}
  if (!isOfTyped) for (const drop of typedIn.get(router) ?? []) drop()
  const all = Object.fromEntries(Object.entries(now).map(([name, value]) => [name, String(value)]))
  const cleared = clearedOn(path, Object.keys(all))
  const query = Object.fromEntries(Object.entries(all).filter(([name]) => !cleared.includes(name)))
  const step = pickedOn(router, Object.fromEntries(cleared.map((name) => [name, ''])), query)
  void router.push({ path, query, state: { typed, ...step }, force: true })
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

/** A link of a page to itself with other filters, as a module of Tools: those that stay are what they
 * were, brought by a link, opened as they were left or picked, and the page says so still. */
function goesOn(router: Router, to: Parameters<Router['push']>[0]): Parameters<Router['push']>[0] {
  if (typeof to === 'object' && to.state) return to
  const now = router.currentRoute.value
  const { path, query } = router.resolve(to)
  if (path !== now.path || !Object.keys(query).length || !keepsAt(path)) return to
  const { came, left } = cameTo(router)
  const stays = (name: string) => query[name] === now.query[name]
  const its = { came: Object.keys(query).filter((name) => !stays(name) || came.includes(name)), left: left.filter((name) => name in query && stays(name)) }
  return { ...(typeof to === 'object' ? to : {}), path, query, state: its }
}

const BACK: Step = {} // of the browser's own steps: they are as they were
/** Have `router` open a screen as it was left. To be called before anything else wraps its `push`. */
export function followLeft(router: Router): void {
  let going: Step | null = null // to the place that is gone to, by its state; none as the page loads
  const { push, replace } = router
  type To = Parameters<typeof push>[0]
  function told(to: To): To {
    const its = goesOn(router, to)
    going = { ...(typeof its === 'object' ? its.state as Step | undefined : undefined) }
    return its
  }
  router.push = (to) => push(told(to))
  router.replace = (to) => replace(told(to))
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
    const all = [...Object.keys(at.keeps.hides), ...Object.keys(at.keeps.looks ?? {})]
    const old = all.flatMap((filter) => lapsed(at.keeps, filter, said.kept[filter] ?? '').map((value): Gone => ({ filter, value, name: null, why: 'lapsed' })))
    left = [...said.gone ?? [], ...old]
    const still = (name: string) => (said.kept[name] ?? '').split(',').filter((value) => !old.some((one) => one.filter === name && one.value === value)).join(',')
    const query = without(Object.fromEntries(all.map((name) => [name, still(name)])))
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
