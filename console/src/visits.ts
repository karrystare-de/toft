// What a page held when its reader left it: the browser's back and forward give it at once, so
// the page is as long as it was and the router's saved place in it holds. So does the tab it
// was in. A page opened by a link or typed anew starts empty.
import { inject, type InjectionKey, type ShallowRef, shallowRef, watch } from 'vue'
import type { Router } from 'vue-router'

export type Visit = Map<string, unknown>
const KEPT = 20 // visits: one from before them asks the server, as a new page does

const visits = new Map<number, Visit>() // by their place in the browser's history
/** The visit the page is at. */
export const present = shallowRef<Visit>(new Map())
/** The visit of the page beside it, for what is in there (`shell/SidePane.vue`). */
export const VISIT: InjectionKey<ShallowRef<Visit>> = Symbol('the visit a page is at')

/** Know which visit the page is at. To be called before the router's first page. `resumed` is
 * the visit of a tab that is opened again. */
export function followVisits(router: Router, resumed: () => Visit | undefined): void {
  let back = false // or forward: to a visit that was made before
  router.options.history.listen(() => { back = true })
  router.afterEach(() => {
    const place = Number(window.history.state?.position ?? 0)
    if (!back) for (const later of [...visits.keys()]) if (later >= place) visits.delete(later)
    back = false
    const visit = visits.get(place) ?? resumed() ?? new Map()
    visits.delete(place)
    visits.set(place, visit) // the last one again
    for (const first of [...visits.keys()].slice(0, -KEPT)) visits.delete(first)
    present.value = visit
  })
}

/** Keep what `value` holds for the reader who comes back to this visit. `name` is the value's
 * own on its page. It is kept in the page's memory only: a secret is never given to it.
 * `always`: it is the same whatever the page's address says (its filters), so that the page has it
 * at another address too. */
export function useKept<T>(name: string, value: ShallowRef<T>, always = false): void {
  const at = inject(VISIT, present)
  let visit = at.value
  const back = () => {
    visit = at.value
    if (visit.has(name)) value.value = visit.get(name) as T
    else if (always) visit.set(name, value.value)
  }
  back()
  watch(at, back) // the same page with another address, such as other filters
  watch(value, (now) => visit.set(name, now), { flush: 'sync' })
}
