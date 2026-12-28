// Where the focus goes when what had it is taken from the page: never nowhere, as a keyboard and a
// screen reader go on from it.
import { nextTick, onBeforeUnmount, onUnmounted, watch, type WatchSource } from 'vue'
import { type Router, START_LOCATION } from 'vue-router'
import type { Visit } from './visits'

const lost = (): boolean => !document.activeElement?.isConnected || document.activeElement === document.body
export type Focusable = Pick<HTMLElement, 'focus'>
/** Give the focus to `to`, when nothing has it, without scrolling to it. */
export function focusIfLost(to: Focusable | null | undefined): void {
  if (lost()) to?.focus({ preventScroll: true })
}

const TAKES = 'a[href], button, input, select, textarea, [tabindex="0"]'
/** Give the focus to what comes after `what` in its page, as Tab would, when that is taken away with it. */
export function followGone(what: () => HTMLElement | null): void {
  let after: HTMLElement[] = []
  onBeforeUnmount(() => {
    const it = what()
    const all = it?.contains(document.activeElement) ? it.closest('.page, main')?.querySelectorAll<HTMLElement>(TAKES) ?? [] : []
    after = [...all].filter((one) => !it?.contains(one) && it && it.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING)
  })
  onUnmounted(async () => {
    await nextTick()
    for (const one of after) {
      if (!lost()) return
      if (one.isConnected) focusIfLost(one)
    }
  })
}

/** For a button that goes by its press, as **Try again** does and the last **Show more**: the focus goes to
 * what came in its place, the first thing after what stood before it, or to that. When nothing stood before
 * it, a box has it in its first field, and a page at its start. Call what this returns as it is pressed. */
export function followPressed(button: () => HTMLElement | null): () => void {
  let [before, box]: (HTMLElement | null | undefined)[] = []
  const inBox = () => [...box?.querySelectorAll<HTMLElement>(TAKES) ?? []]
  const follows = (one: HTMLElement, what: HTMLElement) => !!(what.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING)
  onBeforeUnmount(() => { if (button() !== document.activeElement) box = null })
  onUnmounted(async () => {
    for (let i = 0; i < 2; i += 1) await nextTick() // who shows it may know better
    if (!box?.isConnected) return
    const start = before?.isConnected ? before : null
    const field = box.matches('dialog') ? box.querySelector<HTMLElement>('input, textarea, select') : null
    focusIfLost(start ? inBox().find((one) => follows(one, start) && !start.contains(one)) ?? start : field ?? box)
  })
  return () => {
    const it = button()
    box = it?.closest<HTMLElement>('dialog, main')
    before = inBox().findLast((one) => it && follows(it, one))
  }
}

/** Give the focus to `to`, part of a page that was just opened, when the reader is still at the page's
 * start. A page the browser loaded has no start yet: it puts the focus where it was. */
export function focusFrom(to: HTMLElement | null | undefined): void {
  const at = document.activeElement
  if (at && at !== document.body && at !== to && at.contains(to ?? null)) to?.focus({ preventScroll: true })
}

/** When what shows because of `what` is made anew without the thing that `had` the focus, whoever
 * changed it, the focus goes to what `to` names. */
export function followLost(what: WatchSource, to: (had: Element) => Focusable | null | undefined): void {
  watch(what, async () => {
    const had = document.activeElement
    await nextTick()
    if (had && !had.isConnected) focusIfLost(to(had))
  })
}

let given: WeakRef<Element> | null = null // it keeps no page that was left
/** Give the focus to `to` in a list whose row is gone (`rows.ts`): a page that is gone back to knows
 * better, where it was left by a link. */
export function give(to: HTMLElement): void {
  given = new WeakRef(to)
  to.focus({ preventScroll: true })
}
/** Whether the focus that goes to `to` went over the page, to a dialog or the menu: what stood open in the
 * page stays so, as it gets the focus back. */
export const wentOver = (to: Element): boolean => !!to.closest('dialog, [role=dialog]')
/** What opened something over the page (`before`) has the focus again as that closes, and nothing scrolls for it.
 * Else what `beside` gives it to has it. When nothing had it, or both are gone, the page has it: a moment later,
 * as it is for whoever took them away to know better. */
export function giveBack(before: Element | null, beside?: () => void): void {
  if (before instanceof HTMLElement && before.isConnected) before.focus({ preventScroll: true })
  else beside?.()
  void nextTick().then(nextTick).then(() => {
    const page = document.querySelector<HTMLElement>('main')
    if (page && lost()) give(page)
  })
}
/** Whether the reader is not where the focus is: nothing has it, or a list gave it on. */
export const isNobodys = (): boolean => lost() || document.activeElement === given?.deref()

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
      if (!link || !box()?.contains(link)) return void visit().delete(LEFT_BY) // of the time before
      const address = link.getAttribute('href')
      visit().set(LEFT_BY, { address, at: linksTo(address).indexOf(link) } satisfies LeftBy)
    }),
    router.afterEach(async (_to, from, failure) => {
      if (failure || from === START_LOCATION) return
      await nextTick()
      const by = visit().get(LEFT_BY) as LeftBy | undefined
      const link = by && (linksTo(by.address)[by.at] ?? linksTo(by.address)[0])
      if (!lost() && document.activeElement !== box() && !(link && document.activeElement === given?.deref())) return
      const to = link ?? box()
      to?.focus({ preventScroll: true })
    }),
  ]
  return () => { for (const off of offs) off() }
}
