// The moment before a box that asks takes a yes: the second of two quick presses was made before
// anybody read what it says. Both boxes have it (`ConfirmBox`, `FormBox`), and `KeyButton` keeps to it,
// for its key and for a click.
//
// And the moment after quick capture or Ctrl+K closed (`useSecond`): what was under it has the focus again,
// or the button that Ctrl+K went to, and the second of two quick presses was meant for the box.
//
// And the second click of a double one after a change of a row (`changes`): the next row stands there by
// then, and nobody meant that one.
import { inject, type InjectionKey, onBeforeUnmount, provide, watch } from 'vue'
import type { Act } from './acts'

export const MOMENT = 500 // ms
const ANSWERS: readonly (Act | undefined)[] = ['confirm', 'doIt', 'yes']

interface Asking {
  /** What it asks: another one is read anew. */
  asked: () => unknown
  /** Whether the reader filled something in, and so has read it. */
  typed: () => boolean
}
const BOX: InjectionKey<Asking> = Symbol('the box that asks')

/** What is in this component is asked: no button there says yes to it for a moment. */
export const useMoment = (asked: () => unknown, typed: () => boolean = () => false): void => provide(BOX, { asked, typed })

/** Whether the button of `act` may be pressed yet. The moment counts from when it could be (`can`):
 * what a dry run says, say, is there only then. */
export function useRead(act: () => Act | undefined, can: () => boolean): () => boolean {
  const box = inject(BOX, null)
  if (!box) return () => true
  let since = performance.now()
  watch([act, can, box.asked], () => { since = performance.now() }, { flush: 'sync' })
  return () => !ANSWERS.includes(act()) || (act() !== 'yes' && box.typed()) || performance.now() - since >= MOMENT
}

// -- after a box that closes by the key that sends what is in it
let closedAt = -Infinity
let waits = false // for that key to be let go
let isInto = false // it opened the box that is there now, and is no line in the text of that one

/** This box closes by Enter or Ctrl+Enter, over anything: a form that is half filled in, a question, a query.
 * `isBy`: whether it closed by that, and not by Esc, after which an Enter is a new one. `isInto`: it was
 * itself opened by an Enter in another one, whose second press is no line of what is typed here. */
export function useSecond({ isBy = () => true, isInto: into = false }: { isBy?: () => boolean; isInto?: boolean } = {}): void {
  isInto = waits = into && waits
  onBeforeUnmount(() => {
    isInto = false
    if (isBy()) [closedAt, waits] = [performance.now(), true]
  })
}
const isSoon = () => performance.now() - closedAt < MOMENT
/** Whether `event` is that second press: an Enter that comes too soon after, or is held since before. In
 * a text Enter alone sends nothing, and breaks its line: it is none there, but in the text that the first opened. */
export function isSecond(event: KeyboardEvent): boolean {
  if (!waits || event.key !== 'Enter') return false
  const [at] = event.composedPath()
  if (!isInto && !event.ctrlKey && at instanceof HTMLElement && (at.isContentEditable || at.matches('textarea'))) return false
  waits = event.repeat || isSoon()
  return waits
}
const NEAR = 5 // px
let click = { x: 0, y: 0, at: -Infinity, changes: false } // the last one
/** What was clicked last, if it was a click, changes one thing of several. */
export const changes = (): void => { click.changes = true }
/** The same of a click: the second one of a double click. Asked once of each click. */
export function isSecondClick({ detail, clientX: x, clientY: y }: MouseEvent): boolean {
  if (!detail) return false // of a key
  const at = performance.now()
  const isAgain = click.changes && at - click.at < MOMENT && Math.abs(x - click.x) < NEAR && Math.abs(y - click.y) < NEAR
  click = { x, y, at, changes: isAgain }
  return isAgain || (detail > 1 && isSoon())
}
/** For a test: a page that starts anew has closed none. */
export const forgetSecond = (): void => {
  [closedAt, waits, isInto] = [-Infinity, false, false]
  click = { x: 0, y: 0, at: -Infinity, changes: false }
}
