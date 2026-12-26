// Whether the rows of a page are what its filters ask for. What was just typed waits a moment before it
// is asked for, and then for its answer: until that is there the rows are of what was asked before, and
// may leave out what the reader looks for. Each part of a page that waits for something says so here, and
// `rows.ts` leads nobody into rows that are behind.
import { inject, type InjectionKey, onBeforeUnmount, provide, shallowReactive } from 'vue'

export interface Asked {
  /** Whether the rows are still of what was asked before. */
  behind?: () => boolean
  /** Ask for it at once. */
  now?: () => void
  /** Why it got no answer the last time: another one each time. */
  failure?: () => unknown
  /** What the rows are to show. Once that is another, a row that is gone was left out, and is no further
   * down. */
  question?: () => string
  /** Ask for the rows after those that show. False: there are none, or they can't be had. */
  further?: () => boolean
  /** Whether the row `id` is what the list shows the inside of now, as a folder is. */
  entered?: (id: string) => boolean
}
const ASKED: InjectionKey<Set<Asked>> = Symbol('what the rows of a page wait for')

/** What the parts of the page in a pane say, for as long as each is there. */
export function provideAsked(): ReadonlySet<Asked> {
  const all = shallowReactive(new Set<Asked>())
  provide(ASKED, all)
  return all
}
/** Say what the rows of this page wait for. */
export function useAsked(one: Asked): void {
  const all = inject(ASKED, null)
  all?.add(one)
  onBeforeUnmount(() => { all?.delete(one) })
}
