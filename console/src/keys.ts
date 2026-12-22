// The keyboard: one listener, and what each key is for now. What was put on last has the key
// (a dialog over a page), and gives it back when it goes.
import { onBeforeUnmount, watch } from 'vue'

type Run = () => void
interface Bound {
  keys: string
  run: Run
  button?: () => Element | null | undefined
}

const bound: Bound[] = []
const NAMES: Record<string, string> = {
  ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓', Escape: 'Esc',
}

/** `Alt+ArrowLeft` as the keyboard shows it: `Alt`, `←`. */
export const shownKeys = (keys: string): string[] => keys.split('+').map((k) => NAMES[k] ?? k)

/** `Alt+ArrowLeft` as `aria-keyshortcuts` takes it. */
export const ariaKeys = (keys: string): string => keys.replace('Ctrl', 'Control')

/** Run `run` on `keys` (`Alt+C`, `Escape`, `F`) until the function this gives is called.
 * `button` is what the key presses, when it is one: Enter on it is its own. */
export function onKey(keys: string, run: Run, button?: Bound['button']): () => void {
  if (!bound.length) window.addEventListener('keydown', pressed)
  const one = { keys, run, button }
  bound.push(one)
  return () => {
    const at = bound.indexOf(one)
    if (at >= 0) bound.splice(at, 1)
    if (!bound.length) window.removeEventListener('keydown', pressed)
  }
}

/** `onKey` for as long as a component is on the page, while `enabled` says so. */
export function useKey(
  keys: () => string | undefined, run: Run, enabled: () => boolean = () => true,
  button?: Bound['button'],
): void {
  let off: (() => void) | undefined
  watch(
    () => (enabled() ? keys() : undefined),
    (now) => {
      off?.()
      off = now ? onKey(now, run, button) : undefined
    },
    { immediate: true },
  )
  onBeforeUnmount(() => off?.())
}

function pressed(event: KeyboardEvent): void {
  if (event.isComposing) return
  const found = bound.findLast((one) => matches(event, one.keys))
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
