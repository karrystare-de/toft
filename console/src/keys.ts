// The keyboard: one listener, and what each key is for now. A page has its keys before the shell
// (`usePageKeys`: of two side by side, the one with the focus), and a dialog before both
// (`useOwnKeys`), until it goes. In one view a key is for one thing: for two is an error, which
// the page shows.
import { type ComponentInternalInstance, getCurrentInstance, inject, type InjectionKey, nextTick, onBeforeUnmount, provide, watch } from 'vue'
import { broken } from './opened'

type Run = () => void
interface Bound {
  keys: string
  run: Run
  /** Whether the key does it now. One that shows its key and can't be pressed has it all the same. */
  enabled?: () => boolean
  /** What the key presses, when it is a button: Enter on it is its own. */
  button?: () => Element | null | undefined
  /** What it does, for one that no button shows. */
  does?: string
  /** The view it is in: the shell's when none is given. */
  view?: View
}
interface View {
  /** Of two views with a key, the one further above has it. */
  above: number
  /** Whether its keys do anything now. */
  here?: () => boolean
  /** A page's, which leaves the shell and the notice their keys. */
  page?: boolean
  /** Before all others, whatever is open. */
  anywhere?: boolean
}
const VIEW: InjectionKey<View> = Symbol('the view whose keys these are')
const SHELL: View = { above: 0 }
const own = new WeakMap<ComponentInternalInstance, View>() // `inject` gives a component its parent's
const modals: View[] = [] // those that are open, the last one on top
let dialogs = 1 // the last one that opened is above the others

const bound: Bound[] = []
const NAMES: Record<string, string> = {
  ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓', Escape: 'Esc', PageUp: 'PgUp',
  PageDown: 'PgDn', Delete: 'Del',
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
  const of = (one: Bound) => one.view ?? SHELL
  const twice = bound.find((one, at) => bound.some((other, place) => {
    if (other.keys !== one.keys) return false
    if (of(other) === of(one)) return place < at
    return !!of(one).anywhere || (!!of(one).page && of(other) === SHELL)
  }))
  if (!twice) return
  broken.value = new Error(`${twice.keys} is for two things in one view`)
  console.error(broken.value)
}

/** This component's keys, and those of what is in it, are a view of their own, before the page's.
 * In a page, they work while the page's do, and `here` says so too. `modal` is for a dialog that
 * keeps the page from being used: no key of what is under it does anything either. */
export function useOwnKeys(modal = false, here: () => boolean = () => true): void {
  dialogs += 1
  const under = modal ? undefined : inject(VIEW, SHELL).here
  const view = { above: dialogs, here: () => here() && (under?.() ?? true) }
  provide(VIEW, view)
  const me = getCurrentInstance()
  if (me) own.set(me, view)
  if (!modal) return
  modals.push(view)
  onBeforeUnmount(() => { modals.splice(modals.indexOf(view), 1) })
}

/** This component's keys, and those of what is in it, work whatever is open over the page: the
 * notice's, which is on top of that. Nothing else has any of them. */
export function useKeysAnywhere(): void {
  const view = { above: Infinity, anywhere: true }
  provide(VIEW, view)
  const me = getCurrentInstance()
  if (me) own.set(me, view)
}

/** What is in this component has its keys while `here` says so, before the shell. A page takes
 * none of the shell's. */
export const usePageKeys = (here: () => boolean, page: boolean): void =>
  provide(VIEW, { above: 1, here, page })

/** What is in this component has its keys only while `here` says so too: a part of a page that is
 * kept and does not show now, such as the tab beside the one that does. */
export function useKeysWhile(here: () => boolean): void {
  const view = inject(VIEW, SHELL)
  provide(VIEW, { ...view, here: () => here() && (view.here?.() ?? true) })
}

/** `onKey` for as long as a component is on the page; it does something while `enabled` says so. */
export function useKey(
  keys: () => string | undefined, run: Run, enabled: () => boolean = () => true,
  button?: Bound['button'], does?: string,
): void {
  const me = getCurrentInstance()
  const view = (me && own.get(me)) ?? inject(VIEW, SHELL)
  let off: (() => void) | undefined
  watch(
    keys,
    (now) => {
      off?.()
      off = now ? onKey(now, run, { enabled, button, does, view }) : undefined
    },
    { immediate: true },
  )
  onBeforeUnmount(() => off?.())
}

/** A key that what has the focus takes for itself, as the SQL box does. It is one of the view's all
 * the same: nothing else there has it, and what it `does` is known. */
export const useTakenKey = (keys: () => string | undefined, does: string): void =>
  useKey(keys, () => undefined, () => false, undefined, does)

function pressed(event: KeyboardEvent): void {
  if (event.isComposing || event.defaultPrevented) return // what has the focus took it
  const above = (one: Bound) => (one.view ?? SHELL).above
  const under = modals.at(-1)?.above ?? 0
  const able = bound.filter((one) =>
    matches(event, one.keys) && above(one) >= under && (one.enabled?.() ?? true) && (one.view?.here?.() ?? true))
  const [first, ...others] = able
  if (!first) return
  const found = others.reduce((top, one) => (above(one) >= above(top) ? one : top), first)
  const plain = !event.altKey && !event.ctrlKey && !event.metaKey && !/^F\d+$/.test(event.key)
  if (plain && event.key !== 'Escape' && isTakenBy(event.composedPath()[0], event.key, found)) return
  event.preventDefault()
  if (event.repeat) return
  byKey = found.button?.() ?? null
  window.setTimeout(() => { byKey = null }) // what it opens is there by then
  found.run()
}
let byKey: Element | null = null // the button that a key presses now

/** What opens a dialog now, which has the focus back as that goes: what has it, or the button whose
 * key was pressed while nothing had it. */
export function openedBy(): HTMLElement | null {
  const at = document.activeElement
  const by = at && at !== document.body ? at : byKey
  return by instanceof HTMLElement ? by : null
}

/** Whether the focus is in a field that takes text, which has an undo of its own. */
export function isTyping(): boolean {
  let at = document.activeElement
  while (at?.shadowRoot?.activeElement) at = at.shadowRoot.activeElement // an editor's
  return at instanceof HTMLElement && (at.isContentEditable || at.matches(TEXT))
}
const TEXT = `textarea, input${['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color', 'file'].map((type) => `:not([type=${type}])`).join('')}`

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
 * Enter to another button or link. A field may be in a tree of its own, as the editor is. */
function isTakenBy(target: EventTarget | undefined, key: string, found: Bound): boolean {
  if (!(target instanceof HTMLElement)) return false
  if (key === 'Enter') return target !== found.button?.() && !!target.closest('button, a, summary')
  return target.isContentEditable || !!target.closest('input:not([type=radio], [type=checkbox]), textarea, select')
}
