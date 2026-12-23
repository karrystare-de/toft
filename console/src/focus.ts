// Where the focus goes when what had it is taken from the page: never nowhere, as a keyboard and a
// screen reader go on from it.
import { nextTick } from 'vue'
import { type Router, START_LOCATION } from 'vue-router'
import type { Visit } from './visits'

const lost = (): boolean => !document.activeElement?.isConnected || document.activeElement === document.body
/** Give the focus to `to`, when nothing has it, without scrolling to it. */
export function focusIfLost(to: HTMLElement | null | undefined): void {
  if (lost()) to?.focus({ preventScroll: true })
}

const LEFT_BY = 'the link it was left by'
interface LeftBy { address: string | null; at: number } // the which-th of those to that address
/** After each move of `router` that took away what had the focus: a page that is gone back to has
 * it on the link it was left by, any other one at its start. `box` holds its pages. */
export function followFocus(router: Router, box: () => HTMLElement | null, visit: () => Visit): () => void {
  const linksTo = (address: string | null) =>
    [...box()?.querySelectorAll<HTMLElement>('a[href]') ?? []].filter((link) => link.getAttribute('href') === address)
  const offs = [
    router.beforeEach(() => {
      const link = document.activeElement?.closest<HTMLElement>('a[href]')
      if (!link || !box()?.contains(link)) return
      const address = link.getAttribute('href')
      visit().set(LEFT_BY, { address, at: linksTo(address).indexOf(link) } satisfies LeftBy)
    }),
    router.afterEach(async (_to, from, failure) => {
      if (failure || from === START_LOCATION) return
      await nextTick()
      if (!lost() && document.activeElement !== box()) return
      const by = visit().get(LEFT_BY) as LeftBy | undefined
      const link = by && (linksTo(by.address)[by.at] ?? linksTo(by.address)[0])
      const to = link ?? box()
      to?.focus({ preventScroll: true })
    }),
  ]
  return () => { for (const off of offs) off() }
}
