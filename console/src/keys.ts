// The keyboard: one listener, and what each key is for now. A dialog over the page has its keys
// first (`useOwnKeys`), and gives them back when it goes. In one view a key is for one thing: for
// two is an error, which the page shows.
import { inject, nextTick, onBeforeUnmount, provide, watch } from 'vue'
import { broken } from './opened'

type Run = () => void
interface Bound {
  keys: string
  run: Run
  /** Whether the key does it now. One that shows its key and can't be pressed has it all the same. */
  enabled?: () => boolean
  /** What the key presses, when it is a button: Enter on it is its own. */
  button?: () => Element | null | undefined
  /** The view it is in: a dialog's own, or none for the page and the shell. */
  view?: symbol
}
const VIEW = Symbol('the view whose keys these are')

const bound: Bound[] = []
const NAMES: Record<string, string> = {
  ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓', Escape: 'Esc',
}

/** `Alt+ArrowLeft` as the keyboard shows it: `Alt`, `←`. */
export const shownKeys = (keys: string): string[] => keys.split('+').map((k) => NAMES[k] ?? k)

/** `Alt+ArrowLeft` as `aria-keyshortcuts` takes it. */
export const ariaKeys = (keys: string): string => keys.replace('Ctrl', 'Control')

/** Run `run` on `keys` (`Alt+C`, `Escape`, `F`) until the function this gives is called. */
export function onKey(keys: string, run: Run, more: Omit<Bound, 'keys' | 'run'> = {}): () => void {
  if (!bound.length) window.addEventListener('keydown', pressed)
  const one = { keys, run, ...more }
  bound.push(one)
  void nextTick(refuseTwice) // once the page is as it will be: a key may pass from one to another
  return () => {
    const at = bound.indexOf(one)
    if (at >= 0) bound.splice(at, 1)
    if (!bound.length) window.removeEventListener('keydown', pressed)
  }
}

function refuseTwice(): void {
  const twice = bound.find((one, at) =>
    bound.findIndex((other) => other.keys === one.keys && other.view === one.view) < at)
  if (!twice) return
  broken.value = new Error(`${twice.keys} is for two things in one view`)
  console.error(broken.value)
}

/** This component's keys, and those of what is in it, are a view of their own, before the page's. */
export const useOwnKeys = (): void => provide(VIEW, Symbol('a view'))

/** `onKey` for as long as a component is on the page; it does something while `enabled` says so. */
export function useKey(
  keys: () => string | undefined, run: Run, enabled: () => boolean = () => true,
  button?: Bound['button'],
): void {
  const view = inject<symbol | undefined>(VIEW, undefined)
  let off: (() => void) | undefined
  watch(
    keys,
    (now) => {
      off?.()
      off = now ? onKey(now, run, { enabled, button, view }) : undefined
    },
    { immediate: true },
  )
  onBeforeUnmount(() => off?.())
}

function pressed(event: KeyboardEvent): void {
  if (event.isComposing) return
  const found = bound.findLast((one) => matches(event, one.keys) && (one.enabled?.() ?? true))
  if (!found) return
  const plain = !event.altKey && !event.ctrlKey && !event.metaKey
  if (plain && event.key !== 'Escape' && isTakenBy(event.target, event.key, found)) return
  event.preventDefault()
  if (!event.repeat) found.run()
}

function matches(event: KeyboardEvent, keys: string): boolean {
  const parts = keys.split('+')
  const key = parts.pop() ?? ''
  const wants = (name: string) => parts.includes(name)
  if (event.altKey !== wants('Alt') || event.metaKey) return false
  if (event.ctrlKey !== wants('Ctrl') || (event.shiftKey && !wants('Shift'))) return false
  if (wants('Shift') && !event.shiftKey) return false
  // by its place too: with Alt, a Mac types another letter
  if (/^[A-Z]$/.test(key)) return event.code === `Key${key}` || event.key.toUpperCase() === key
  if (/^\d$/.test(key)) return event.code === `Digit${key}` || event.key === key
  return event.key === key || event.code === key
}

/** Whether a plain key belongs to what has the focus: a letter to the field it is typed in,
 * Enter to another button or link. */
function isTakenBy(target: EventTarget | null, key: string, found: Bound): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (key === 'Enter') return target !== found.button?.() && !!target.closest('button, a, summary')
  return target.isContentEditable || !!target.closest('input:not([type=radio], [type=checkbox]), textarea, select')
}
