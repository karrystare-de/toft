// What is typed on a page to look for something is no part of its address. A browser keeps every
// address it was at, and the words may be of a text, a title or a name that nothing outside toft
// holds. They are beside it, in the state of the page's step in the browser's history: back,
// forward and a reload find them there.
import { isNavigationFailure, type LocationQuery, NavigationFailureType, type RouteLocationNormalizedLoaded, type Router } from 'vue-router'
import { withQuery } from './levels'

/** What was typed, by the name of its filter. */
export type Typed = Record<string, string>
/** A page that looks for something typed, as `RouterLink` and the router take it. */
interface Looking { path: string; query: LocationQuery; state: { typed: Typed }; force: true }
/** Where a page is, with what was typed on it when something was. */
export type Place = string | Looking

const isLooking = (typed: Typed) => Object.values(typed).some(Boolean)

/** The page at `address`, which has no query, with these filters: `picked` from a list, and typed. */
export const filteredBy = (address: string, picked: Record<string, string>, typed: Typed): Place =>
  (isLooking(typed) ? { path: address, query: picked, state: { typed }, force: true } : withQuery(address, picked))

/** The page at `address`, which has no query, looking for `text`. */
export const lookingFor = (address: string, text: string): Place => filteredBy(address, {}, { text })

/** What is typed on the page now. */
export function typedOn(router: Router): Typed {
  const { typed } = router.options.history.state
  return typed && typeof typed === 'object' ? typed as Typed : {}
}

/** Where the page is, at `route`. */
export function placeOf({ path, query, fullPath }: RouteLocationNormalizedLoaded, router: Router): Place {
  const typed = typedOn(router)
  return isLooking(typed) ? { path, query, state: { typed }, force: true } : fullPath
}

/** Let a link to the address the page is at lead there without what was typed. The router goes
 * nowhere for the same address. */
export function followAnew(router: Router): void {
  const push = router.push
  router.push = async (to) => {
    const failure = await push(to)
    if (!isNavigationFailure(failure, NavigationFailureType.duplicated)) return failure
    if (!isLooking(typedOn(router))) return failure
    const { path, query } = router.resolve(to)
    return push({ path, query, force: true })
  }
}
