// What is typed on a page to look for something is no part of its address. A browser keeps every
// address it was at, and the words may be of a text, a title or a name that nothing outside toft
// holds. They are beside it, in the state of the page's step in the browser's history: back,
// forward and a reload find them there.
import { isNavigationFailure, type LocationQuery, NavigationFailureType, type RouteLocationNormalizedLoaded, type Router } from 'vue-router'
import { keepsAt } from './keeps'
import { withQuery } from './levels'

/** What was typed, by the name of its filter. */
export type Typed = Record<string, string>
/** What a step of the browser's history says of its page, beside the address. */
export interface Step {
  typed?: Typed
  /** The filters in the address that its reader did not pick here: a link brought them. */
  came?: string[]
  /** The filters it was opened with as it was left (`asleft.ts`), but for those that its reader changed
   * since: they may hide what nobody thinks of. */
  left?: string[]
  /** What the page's text was found by, by its name (`sought.ts`). */
  found?: string
  /** The tab it is in (`tabs.ts`). */
  tab?: string
}
/** A page with what the step to it is to say, as `RouterLink` and the router take it. */
interface Looking { path: string; query: LocationQuery; state: { typed?: Typed; came?: string[]; left?: string[]; found?: string }; force: true }
/** Where a page is, with what was typed on it when something was. */
export type Place = string | Looking

const isLooking = (typed: Typed) => Object.values(typed).some(Boolean)

/** The page at `address`, which has no query, at its default: not as it was left (`asleft.ts`). */
export const asItIs = (address: string): Place => ({ path: address, query: {}, state: { typed: {}, came: [] }, force: true })

/** The page at `address`, which has no query, with these filters: `picked` from a list, and typed. */
export function filteredBy(address: string, picked: Record<string, string>, typed: Typed): Place {
  if (isLooking(typed)) return { path: address, query: picked, state: { typed }, force: true }
  return Object.values(picked).some(Boolean) ? withQuery(address, picked) : asItIs(address)
}

/** The page at `address`, which has no query, looking for `text`. */
export const lookingFor = (address: string, text: string): Place => filteredBy(address, {}, { text })

/** What the step the page is at says of it. */
export const stepOf = (router: Router): Step => router.options.history.state as Step | null ?? {}
/** What is typed on the page now. */
export function typedOn(router: Router): Typed {
  const { typed } = stepOf(router)
  return typed && typeof typed === 'object' ? typed : {}
}
/** How the filters came that are on the page now: of an address that says nothing of it, a link did. */
export function cameTo(router: Router): { came: string[]; left: string[] } {
  const { came, left = [] } = stepOf(router)
  return { came: came ?? Object.keys(router.currentRoute.value.query), left }
}

/** Where the page is, at `route`: another tab, or this one once it is gone back to, shows the same. */
export function placeOf({ path, query, fullPath }: RouteLocationNormalizedLoaded, router: Router): Place {
  const [typed, { found }] = [typedOn(router), stepOf(router)]
  if (found) return { path, query, state: { found }, force: true }
  if (keepsAt(path)) return { path, query, state: { typed, ...cameTo(router) }, force: true }
  return isLooking(typed) ? { path, query, state: { typed }, force: true } : fullPath
}

/** Let a link to the address the page is at lead there without what was typed. The router goes
 * nowhere for the same address. One to another place in its text is the same step, in the same tab: Back leads
 * out of it. */
export function followAnew(router: Router): void {
  const push = router.push
  router.push = async (to) => {
    const isWithin = typeof to === 'object' && !!to.state?.found && to.state.tab === undefined && router.resolve(to).path === router.currentRoute.value.path
    const failure = await push(isWithin ? { ...to, replace: true } : to)
    if (!isNavigationFailure(failure, NavigationFailureType.duplicated)) return failure
    if (!isLooking(typedOn(router))) return failure
    const { path, query } = router.resolve(to)
    return push({ path, query, force: true })
  }
}
