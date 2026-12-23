// What the Search page looks for is no part of its address. A browser keeps every address it was
// at, and the words may be of a text that nothing outside toft holds. They are beside it, in the
// state of the page's step in the browser's history: back, forward and a reload find them there.
import type { LocationQueryRaw, RouteLocationNormalizedLoaded, Router } from 'vue-router'

/** A page that looks for a text, as `RouterLink` and the router take it. */
interface Looking { path: string; query?: LocationQueryRaw; state: { text: string }; force: true }
/** Where a page is, with what it looks for when it looks for something. */
export type Place = string | Looking

/** The page at `address`, which has no query, looking for `text`. */
export const lookingFor = (address: string, text: string): Place =>
  (text ? { path: address, state: { text }, force: true } : address)

/** What the page looks for now. */
export function lookedForIn(router: Router): string {
  const { text } = router.options.history.state
  return typeof text === 'string' ? text : ''
}

/** Where the page is, at `route`. */
export function placeOf({ path, query, fullPath }: RouteLocationNormalizedLoaded, router: Router): Place {
  const text = lookedForIn(router)
  return text ? { path, query, state: { text }, force: true } : fullPath
}
