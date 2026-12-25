// The moment before a box that asks takes a yes: the second of two quick presses was made before
// anybody read what it says. Both boxes have it (`ConfirmBox`, `FormBox`), and `KeyButton` keeps to it,
// for its key and for a click.
import { inject, type InjectionKey, provide, watch } from 'vue'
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
