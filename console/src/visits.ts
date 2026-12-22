// What a page held when its reader left it: the browser's back and forward give it at once, so
// the page is as long as it was and the router's saved place in it holds. A page opened by a
// link or typed anew starts empty.
import { type ShallowRef, shallowRef, watch } from 'vue'
import type { Router } from 'vue-router'

type Visit = Map<string, unknown>
const KEPT = 20 // visits: one from before them asks the server, as a new page does

const visits = new Map<number, Visit>() // by their place in the browser's history
const present = shallowRef<Visit>(new Map())

/** Know which visit the page is at. To be called before the router's first page. */
export function followVisits(router: Router): void {
  let back = false // or forward: to a visit that was made before
  router.options.history.listen(() => { back = true })
  router.afterEach(() => {
    const place = Number(window.history.state?.position ?? 0)
    if (!back) for (const later of [...visits.keys()]) if (later >= place) visits.delete(later)
    back = false
    const visit = visits.get(place) ?? new Map()
    visits.delete(place)
    visits.set(place, visit) // the last one again
    for (const first of [...visits.keys()].slice(0, -KEPT)) visits.delete(first)
    present.value = visit
  })
}

/** Keep what `value` holds for the reader who comes back to this visit. `name` is the value's
 * own on its page. */
export function useKept<T>(name: string, value: ShallowRef<T>): void {
  let visit = present.value
  const back = () => {
    visit = present.value
    if (visit.has(name)) value.value = visit.get(name) as T
  }
  back()
  watch(present, back) // the same page with another address, such as other filters
  watch(value, (now) => visit.set(name, now), { flush: 'sync' })
}
