// The keyboard, and what each key is for now. It listens twice, for all pages: before what has the focus
// takes a key (`heard`), and after it (`pressed`). A page has its keys before the shell (`usePageKeys`:
// of two side by side, the one with the focus), and a dialog before both (`useOwnKeys`), until it goes.
// In one view a key is for one thing: for two is an error, which the page shows. Which key an act has is
// in `acts.ts`; what works now, in words, is `keysNow`; and which letter is typed to nobody, and so is no
// page's, is in `letters.ts`.
import { type ComponentInternalInstance, computed, type ComputedRef, getCurrentInstance, inject, type InjectionKey, nextTick, onBeforeUnmount, onUnmounted, provide, shallowReactive, shallowRef, type ShallowRef, watch } from 'vue'
import { type Act, ACTS, HARMS, LEVELS } from './acts'
import { cameTo, clicked, INTO_TEXT, isTextAwaited, isTyped, mayCome, meant, takesLetters, toText, typing, unheard } from './letters'
import { isSecond, isSecondClick } from './moment'
import { broken } from './opened'

type Run = () => void
interface Bound {
  act: Act
  run: Run
  /** Whether the key does it now. One that shows its key and can't be pressed has it all the same. */
  enabled?: () => boolean
  /** What the key presses, when it is a button: Enter on it is its own, and it says what it does. */
  button?: () => Element | null | undefined
  /** Say why it can't be done now, where it can't: whether there is a reason to say. */
  refuse?: () => boolean
  /** What it does now, for one that no button shows; '' while that is done, as going where one is. */
  does?: () => string
  /** The view it is in: the shell's when none is given. */
  view?: View
  /** In the middle of a word that an input method makes, too: it takes nothing from what is typed. */
  inWord?: boolean
  /** An Esc that closes what the reader did not open, as a preview: `G` goes on meanwhile (`isBusy`). */
  aside?: boolean
}
/** Keys that a part of the page takes itself while it has the focus: rows, a picture, a text. */
export interface PartKeys {
  /** `In the rows`. */
  name: string
  /** What each does, and its key; several that go together with ` | ` between them. None: it has none now. */
  lines: () => readonly (readonly [does: string, keys: string])[]
  at: () => Element | null | undefined
  /** How to get there, for the sheet while the focus is elsewhere. */
  later: string
  /** The page's keys that work in there, when every other one is its own. */
  leaves?: readonly Act[]
  /** Those of the page that do the same in there, with what has the focus: no other may be for two things. */
  takes?: readonly Act[]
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
type Over = ReadonlyMap<object, Act>
const OVER: InjectionKey<ShallowRef<Over>> = Symbol('the acts that what stands over the page has the keys of')
const NONE_OVER: Over = new Map()
const own = new WeakMap<ComponentInternalInstance, View>() // `inject` gives a component its parent's
const modals: View[] = [] // those that are open, the last one on top
let dialogs = 1 // the last one that opened is above the others

const bound: Bound[] = []
const parts: (PartKeys & { view: View })[] = []
const keysOf = ({ act }: Bound): string => ACTS[act]
const viewOf = ({ view }: { view?: View }): View => view ?? SHELL
const NAMES: Record<string, string> = {
  ArrowLeft: '←', ArrowRight: '→', ArrowUp: '↑', ArrowDown: '↓', Escape: 'Esc', PageUp: 'PgUp',
  PageDown: 'PgDn', Delete: 'Del',
}

/** `Alt+ArrowLeft` as the keyboard shows it: `Alt`, `←`. */
export const shownKeys = (keys: string): string[] => keys.split(/(?<=.)\+/).map((k) => NAMES[k] ?? k)

/** `Alt+ArrowLeft` as `aria-keyshortcuts` takes it. */
export const ariaKeys = (keys: string): string => keys.replace('Ctrl', 'Control')

/** Run `run` on the key of `act` until the function this gives is called. */
export function onKey(act: Act, run: Run, more: Omit<Bound, 'act' | 'run'> = {}): () => void {
  if (!bound.length) {
    window.addEventListener('keydown', pressed)
    window.addEventListener('keydown', heard, true) // before what has the focus takes it
    for (const kind of ['compositionstart', 'beforeinput']) window.addEventListener(kind, changes, true)
    window.addEventListener('focusin', moved)
    window.addEventListener('pointerdown', pointed, true)
    window.addEventListener('click', clickedTwice, true)
  }
  const one = { act, run, ...more }
  bound.push(one)
  void nextTick(refuseTwice) // once the page is as it will be: a key may pass from one to another
  return () => {
    const at = bound.indexOf(one)
    if (at >= 0) bound.splice(at, 1)
    if (next?.by === one) endNext()
    if (bound.length) return
    window.removeEventListener('keydown', pressed)
    window.removeEventListener('keydown', heard, true)
    window.removeEventListener('focusin', moved)
    window.removeEventListener('pointerdown', pointed, true)
    window.removeEventListener('click', clickedTwice, true)
  }
}

function refuseTwice(): void {
  const clash = (one: View, other: View) => one !== other && (!!one.anywhere || (!!one.page && other === SHELL))
  const twice = bound.find((one, at) => bound.some((other, place) => keysOf(other) === keysOf(one)
    && (viewOf(other) === viewOf(one) ? place < at : clash(viewOf(one), viewOf(other)))))
  // Ctrl+Z takes back what is typed in a text, and the last change outside it: both are Undo
  const taken = parts.flatMap(({ lines, view, takes = [] }) => lines().flatMap(([, keys]) => keys.split(' | ')).filter((keys) => HOT.test(keys))
    .map((keys) => ({ keys, of: bound.find((one) => one.act !== 'undo' && !takes.includes(one.act) && keysOf(one) === keys && (viewOf(one) === view || clash(view, viewOf(one)) || clash(viewOf(one), view))) })))
    .find(({ of }) => of)
  const keys = twice ? keysOf(twice) : taken?.keys
  if (!keys) return
  broken.value = new Error(`${keys} is for two things in one view`)
  console.error(broken.value)
}
/** Not one that a part of the page and the page may both have, as arrows, Enter and a letter are. */
const HOT = /^(Shift\+)?(Ctrl|Alt)\+|^F\d+$/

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
  onUnmounted(() => { cameTo(focusedNow()) }) // no event says so when nothing has the focus then
  if (!modal) return
  modals.push(view)
  onBeforeUnmount(() => { modals.splice(modals.indexOf(view), 1) })
}

/** This component's keys, and those of what is in it, work whatever is open over the page: the
 * notice's, which is on top of that. Nothing else has any of them. */
export function useKeysAnywhere(): void {
  provide(VIEW, ANYWHERE)
  const me = getCurrentInstance()
  if (me) own.set(me, ANYWHERE)
}

/** What is in this component has its keys while `here` says so, before the shell. A page takes
 * none of the shell's. */
export function usePageKeys(here: () => boolean, page: boolean): void {
  const view = { above: 1, here, page }
  provide(VIEW, view)
  provide(OVER, shallowRef(NONE_OVER))
  const me = getCurrentInstance()
  if (me) own.set(me, view)
}

/** What stands over a page, as what it hides, has the key of `act` while it says so: a button of the page
 * that does the same has none then, and shows none. */
export function useOverPage(act: () => Act | null): void {
  const [over, me] = [inject(OVER, shallowRef(NONE_OVER)), {}]
  const say = (now: Act | null) => { over.value = new Map([...[...over.value].filter(([one]) => one !== me), ...(now ? [[me, now] as const] : [])]) }
  watch(act, say, { immediate: true })
  onBeforeUnmount(() => { say(null) })
  provide(OVER, shallowRef(NONE_OVER)) // its own button has it
}
/** The act that a button has the key of: none while something over its page has that. */
export function useActOf(act: () => Act | undefined): ComputedRef<Act | undefined> {
  const over = inject(OVER, null)
  return computed(() => ([...over?.value.values() ?? []].some((one) => one === act()) ? undefined : act()))
}

/** What is in this component has its keys only while `here` says so too: a part of a page that is
 * kept and does not show now, such as the tab beside the one that does. */
export function useKeysWhile(here: () => boolean): void {
  const view = inject(VIEW, SHELL)
  provide(VIEW, { ...view, here: () => here() && (view.here?.() ?? true) })
}

/** Where the keys are that work whatever is open over the page. */
const ANYWHERE: View = { above: Infinity, anywhere: true }
/** What a key presses, or what it does where no button shows it. */
type Told = { button: NonNullable<Bound['button']>; does?: never } | { does: () => string; button?: never }
function useView(): View {
  const me = getCurrentInstance()
  return (me && own.get(me)) ?? inject(VIEW, SHELL)
}

/** `onKey` for as long as a component is on the page; it does something while `enabled` says so. `spare`:
 * another part of the page may have the key too, while this one leaves it. `anywhere`: it works
 * whatever is open over the page. */
export function useKey(act: () => Act | undefined, run: Run, { enabled = () => true, button, refuse, does, inWord, aside, spare, anywhere }: Told & Pick<Bound, 'enabled' | 'refuse' | 'inWord' | 'aside'> & { spare?: boolean; anywhere?: boolean }): void {
  const its = anywhere ? ANYWHERE : useView()
  const view = spare ? { ...its } : its // a view of its own: in one, a key is for one thing
  let off: (() => void) | undefined
  watch(
    act,
    (now) => {
      off?.()
      off = now ? onKey(now, run, { enabled, button, refuse, does, view, inWord, aside }) : undefined
    },
    { immediate: true },
  )
  onBeforeUnmount(() => off?.())
}
type Filter = () => HTMLInputElement | null | undefined
const filters = shallowReactive(new Set<Filter>())
/** The key to a page's list filter (`box`), while there is one: a page with an empty list has none. The
 * arrows go from it to the rows (`rows.ts`). */
export function useFilterKey(box: Filter, when: () => boolean = () => true): void {
  useKey(() => (when() ? 'filter' : undefined), () => box()?.focus(), { does: () => (focusedNow() === box() ? '' : 'To the filter'), enabled: () => !!box() })
  filters.add(box)
  onBeforeUnmount(() => filters.delete(box))
}
/** The filter of the page in `pane`. */
export const filterIn = (pane: Element | null | undefined): HTMLInputElement | null =>
  [...filters].map((box) => box()).find((box) => !!box && !!pane?.contains(box)) ?? null

/** The keys that a part of the page takes itself. Nothing else in the view has one of those with
 * Ctrl or Alt, and the sheet of keys (F1) says them all. */
export function usePartKeys(part: PartKeys): void {
  const one = { ...part, view: useView() }
  parts.push(one)
  void nextTick(refuseTwice)
  onBeforeUnmount(() => { parts.splice(parts.indexOf(one), 1) })
}

// -- what works now
/** `keys`: several that do it with ` | ` between them, and what is said there when it isn't "or". */
export interface KeyLine { does: string; keys: string; joined?: string }
export interface KeyGroup { name: string; lines: KeyLine[]; later?: string }

const words = (one: Bound): string => {
  const button = one.button?.()
  if (!button) return one.does?.() ?? ''
  const label = button.getAttribute('aria-label')
  if (label) return label
  const text = button.cloneNode(true) as Element
  for (const other of text.querySelectorAll('.keys, .tip, .count, .level-square')) other.remove()
  return (text.textContent ?? '').replace(/\s+/g, ' ').trim()
}
const ORDER = Object.keys(ACTS)
/** In the order of `acts.ts`, so that a key stands in the same place for every page; with one line for
 * the keys of one thing, and one for the levels. */
function linesOf(some: Bound[]): KeyLine[] {
  const lines = new Map<string, KeyLine>()
  for (const one of [...some].sort((a, b) => ORDER.indexOf(a.act) - ORDER.indexOf(b.act))) {
    const isLevel = LEVELS.some((level) => level === one.act)
    const does = isLevel ? 'Change the level' : words(one)
    const had = lines.get(does)
    if (!had) lines.set(does, { does, keys: keysOf(one) })
    else if (isLevel) lines.set(does, { does, keys: `${had.keys.split(' | ')[0]} | ${one.act.slice('level'.length)}`, joined: 'to' })
    else lines.set(does, { does, keys: `${had.keys} | ${keysOf(one)}` })
  }
  return [...lines.values()]
}
/** Of several with one key, the one that has it. */
const onTopOf = (able: readonly Bound[]): Bound[] => able.filter((one, place) => !able.some((other, where) => keysOf(other) === keysOf(one)
  && (viewOf(other).above > viewOf(one).above || (viewOf(other).above === viewOf(one).above && where > place))))
const everywhere = (one: Bound): boolean => viewOf(one) === SHELL || !!viewOf(one).anywhere
/** Every key that does something now, in groups, as the sheet shows them: `named` is what is open over
 * the page, whose keys are the only ones then. */
export function keysNow(named?: string): KeyGroup[] {
  const at = focusedNow()
  const under = modals.at(-1)?.above ?? 0
  const isHere = (view: View) => view.above >= under && (view.here?.() ?? true)
  const isIn = ({ at: place }: PartKeys) => !!at && (!!place()?.contains(at) || !!place()?.shadowRoot?.contains(at))
  const shown = parts.filter((part) => isHere(part.view) && part.at()?.isConnected && part.lines().length)
  const inside = shown.find(isIn)
  const taken = new Set(inside?.lines().flatMap(([, keys]) => keys.split(' | ')))
  const able = bound.filter((one) => isHere(viewOf(one)) && (one.enabled?.() ?? true) && words(one)
    && (inside?.leaves?.includes(one.act) ?? true))
  const first = onTopOf(able)
  const isElse = (one: Bound) => taken.has(keysOf(one)) || isKept(one, at) // here the key is the part's, or the text's
  const waits = first.filter((one) => isElse(one) && !['Enter', 'Escape', '?'].includes(keysOf(one)))
  const works = first.filter((one) => !isElse(one))
  const isOpen = (one: Bound) => !everywhere(one) && viewOf(one).above > 1
  const groups: KeyGroup[] = [
    { name: named ?? 'What is open here', lines: linesOf(works.filter(isOpen)) },
    { name: 'This page', lines: linesOf(works.filter((one) => !everywhere(one) && !isOpen(one))) },
    ...shown.map((part) => (isIn(part)
      ? { name: part.name, lines: part.lines().map(([does, keys]) => ({ does, keys })) }
      : { name: part.name, lines: [], later: part.later })),
    { name: 'On every page', lines: linesOf(works.filter(everywhere)) },
  ]
  const [one] = groups.filter(({ lines }) => lines.length)
  if (one && waits.length) one.later = `Once you are out of here: ${linesOf(waits).map(({ does, keys }) => `${shownKeys(keys).join('+')}, ${does}`).join('; ')}.`
  return groups.filter(({ lines, later: how }) => lines.length || how)
}

// -- pressed from elsewhere: Ctrl+K lists what the page can do, and begins things on other pages
/** What a button of the page does now, or a key that no button shows, in its own words. */
export interface PageAct {
  act: Act
  does: string
  /** Whether pressing it from elsewhere only goes to it, for who sees the button to press it. */
  goes: boolean
  press: () => void
}
/** Those that answer what is open, or go to a level, are nothing that a page can do. */
const NONE: readonly Act[] = ['cancel', 'confirm', 'yes', ...LEVELS]
/** What ends or replaces something, or runs something. */
const SEEN: readonly Act[] = [...HARMS, 'doIt', 'run']
/** What the page with the focus can do now, in the order of `acts.ts`: its buttons that can be pressed, and
 * its keys that no button shows. `isUnder`: of the page under the box that is on top. */
export function pageActs(isUnder = false): PageAct[] {
  const over = isUnder ? modals.pop() : undefined
  const able = bound.filter((one) => !NONE.includes(one.act) && !everywhere(one) && viewOf(one).above < (over?.above ?? Infinity) && isAble(one) && words(one))
  if (over) modals.push(over)
  return onTopOf(able).sort((a, b) => ORDER.indexOf(a.act) - ORDER.indexOf(b.act)).map((one) => {
    const goes = SEEN.includes(one.act)
    const does = words(one)
    // one that says something else by now (`Take the pin off this page`) does that: its reader sees it first
    return { act: one.act, does, goes, press: () => { if (bound.includes(one)) void (goes || !isAble(one) || words(one) !== does ? goTo : run)(one) } }
  })
}
/** The focus goes to its button; one in a menu that is closed is there once that is open. */
async function goTo(one: Bound): Promise<void> {
  const button = one.button?.()
  if (!(button instanceof HTMLElement)) return
  const closed = button.closest('.menu-place')?.querySelector('[aria-expanded=false]')
  const menu = closed && bound.find((other) => other.button?.() === closed)
  if (menu) {
    run(menu)
    for (let i = 0; i < 2; i += 1) await nextTick() // it gives the focus to its first line first
  }
  button.focus()
}
/** The button of `act` that says `does`, on a page. */
export interface Wanted { act: Act; does: string }
/** Press it as its key does, if the page with the focus has it and it can be pressed. */
export function pressNow({ act, does }: Wanted): boolean {
  const one = bound.find((other) => other.act === act && !!other.button && !everywhere(other) && isAble(other) && words(other) === does)
  if (!one) return false
  mayCome(act) // the field that it opens
  run(one)
  return true
}
const COMES = 15_000 // ms that a page may take until it has the button
const LOOK = 30 // ms
/** The same for a page that is still to be opened: what is typed until then is for what the button opens.
 * What this gives is to be called once the page is there. Esc, a click or a key that means something else
 * gives it up. `then`: once it is pressed; it can ask whether its reader pressed nothing since. */
export function pressSoon(wanted: Wanted, then?: (isLast: () => boolean) => void): () => void {
  toText(wanted.act)
  return () => {
    const end = performance.now() + COMES
    const look = () => {
      if (!isTextAwaited(wanted.act)) return
      if (pressNow(wanted)) {
        const at = presses
        return then?.(() => presses === at)
      }
      if (performance.now() < end) window.setTimeout(look, LOOK)
      else meant()
    }
    look()
  }
}

// -- while a form is being sent: what its reader does next is of the next one (`forms.ts`)
interface GoesOn {
  /** What opened the form, whose key opens the next one. */
  act: Act | null
  /** Whether what was typed in it is on its way, and it can have a next one. */
  isGoing: () => boolean
  has: (at: Element | null) => boolean
  /** Have the next one ready and the cursor in it: in `at`, the text that is about to be changed. */
  begin: (at?: HTMLElement) => void
}
const goers: GoesOn[] = []
let byAct: Act | null = null // the one that is run now, by its key or its button
/** That `act` is done: what is opened before the page is drawn again was opened by it. */
export function doing(act: Act | undefined): void {
  byAct = act ?? null
  window.setTimeout(() => { byAct = null })
}
const OPENED_BY: InjectionKey<Act | null> = Symbol('the act that opened the box around a form')
/** For a box that asks for its form first: what opens the box now opens the form in it. */
export function useOpener(): void {
  provide(OPENED_BY, byAct)
}
/** The key that opened this component, or the first change of a text in it, begins the next one. */
export function useGoOn(one: Omit<GoesOn, 'act'>): void {
  const mine: GoesOn = { ...one, act: byAct ?? inject(OPENED_BY, null) }
  goers.push(mine)
  onBeforeUnmount(() => { goers.splice(goers.indexOf(mine), 1) })
}
/** Whether `event` was the key of the form that is being sent, which has the focus, or nothing has it. */
function goesOn(event: KeyboardEvent): boolean {
  const at = document.activeElement
  const one = goers.findLast(({ isGoing, has }) => isGoing() && (at === document.body || has(at)))
  if (!one?.act || !matches(event, ACTS[one.act])) return false
  one.begin()
  return true
}
/** A text is about to be changed, by whatever: a letter, Backspace, a paste, a text that is dropped or dictated,
 * an input method. The browser changes what is there after this, so that is the next one's. */
function changes(event: Event): void {
  const at = event.target
  const isField = at instanceof HTMLInputElement || at instanceof HTMLTextAreaElement
  // an editor says so itself (`goesOnIn`); but its text can't be taken from under an input method that writes in it
  if (!(isField || (at instanceof HTMLElement && event.type === 'compositionstart'))) return
  if (at instanceof HTMLInputElement && (event as InputEvent).inputType === 'insertLineBreak') return // Enter, which puts nothing in it
  goers.findLast(({ isGoing, has }) => isGoing() && has(at))?.begin(at)
}

/** The text of the editor `at` was changed. Whether the next one began with that, and has only what was put in. */
export function goesOnIn(at: HTMLElement | null): boolean {
  const one = goers.findLast(({ isGoing, has }) => isGoing() && has(at))
  one?.begin(at ?? undefined)
  return !!one
}

// -- a letter after a key, as after G
/** What waits for it: `by` is the key that it came with. */
interface Next { by: Bound; take: (letter: string) => Taken; end: () => void }
/** Whether one `more` is to come, it is `done`, or the letter is for nothing: then it is typed. */
export type Taken = 'more' | 'done' | 'none'
let next: Next | undefined
let down = '' // where the last letter was, which may still be held

/** After the key of `act`, give the next letter or number to `take` before anything else has it: a row, a
 * picture, the page's own F. `take` says what it was. It is over, and `end` is told, with
 * the last letter, Esc, any other key, and as soon as the focus is where the key itself does nothing:
 * what is typed there is no letter of this. What this gives ends it too. */
export function hearNext(act: Act, take: Next['take'], end: Next['end']): () => void {
  endNext()
  const by = bound.find((one) => one.act === act)
  if (by) next = { by, take, end }
  else end()
  return endNext
}
function endNext(): void {
  const was = next
  next = undefined
  was?.end()
}
let wayOut = false
/** Whether the last thing that the reader pressed is what leaves a box as it is: Esc, or the button that has it.
 * One that does so while Esc is another's is marked with `data-way-out`. */
export const isWayOut = (): boolean => wayOut
function heard(event: KeyboardEvent): void {
  if (/^(Shift|Control|Alt|AltGraph|Meta|CapsLock)$/.test(event.key)) return // not pressed for itself
  const mine = () => {
    event.preventDefault()
    event.stopImmediatePropagation()
  }
  if (isSecond(event)) return mine()
  if (!event.repeat && goesOn(event)) return mine()
  wayOut = event.key === 'Escape'
  if (!event.repeat) typing(event, matches(event, ACTS.keepVersion))
  if (isTyped()) endNext()
  // a letter that is held must not go on into the field of the page that it opened
  if (event.repeat) return next || (down && event.code === down) ? mine() : undefined
  down = ''
  if (!next) return
  const letter = event.ctrlKey || event.altKey || event.metaKey || event.isComposing ? null : letterOf(event)
  if (!isAble(next.by) || isKept(next.by, event.composedPath()[0]) || (!letter && event.key !== 'Escape')) return endNext()
  mine()
  down = event.code
  const was = letter ? next.take(letter) : 'done'
  if (was === 'more') return
  endNext()
  if (was === 'none') unheard(event)
}
function clickedTwice(event: MouseEvent): void {
  if (!isSecondClick(event)) {
    presses += 1 // the mouse's, and that of Enter on a button, which no pointer goes before
    wayOut = event.target instanceof Element && !!event.target.closest('[aria-keyshortcuts=Escape], [data-way-out]')
    return
  }
  event.preventDefault()
  event.stopImmediatePropagation()
}
const pointed = (event: Event) => clicked(event.composedPath()[0])
function moved(event: FocusEvent): void {
  cameTo(event.composedPath()[0])
  if (next && (!isAble(next.by) || isKept(next.by, event.composedPath()[0]))) endNext()
}
let isLatin = true // whether the letter that was typed last is one of A to Z
/** The letter or the number that a key types, in capitals: by what is typed, as a Dvorak keyboard has it
 * elsewhere, and by its place where another alphabet is typed. That may have a sign at the place of a
 * letter, as Greek has at Q: it counts right after a letter of that alphabet, which G is there. */
function letterOf({ key, code, shiftKey }: KeyboardEvent): string | null {
  const isLetter = /^\p{L}$/u.test(key)
  if (isLetter) isLatin = /^[a-z]$/i.test(key)
  if (/^[a-z\d]$/i.test(key)) return key.toUpperCase()
  const digit = shiftKey ? undefined : /^Digit(\d)$/.exec(code)?.[1] // a French keyboard types a sign there, and a Vietnamese one a letter or a tone
  if (digit) return digit
  return isLetter || !isLatin && [...key].length === 1 ? /^(?:Key|Digit)([A-Z\d])$/.exec(code)?.[1] ?? null : null
}

/** Whether a button of the page that has the focus, or of its row that has it, is for `act`: pressable or not. */
export const hasButton = (act: Act): boolean => bound.some((one) => one.act === act && !!one.button?.() && isInReach(one))

/** Whether Esc closes something in the page now, or lets go of it: an open menu, a form, a question, a
 * card that is carried. The letters are that one's then. */
export const isBusy = (): boolean =>
  bound.some((one) => keysOf(one) === 'Escape' && !one.aside && isAble(one))
const isAble = (one: Bound): boolean => isInReach(one) && (one.enabled?.() ?? true)
const isInReach = (one: Bound): boolean =>
  viewOf(one).above >= (modals.at(-1)?.above ?? 0) && (one.view?.here?.() ?? true)

/** Where toft has no page to go back to, the browser may: to where the console was opened from. */
const BROWSER_GOES_ON: ReadonlySet<Bound['act']> = new Set(['back', 'forward'])

function pressed(event: KeyboardEvent): void {
  if (event.defaultPrevented) return // what has the focus took it
  if (event.isComposing && event.keyCode === 229) return unheard(event) // an input method takes it
  const topOf = (some: Bound[]) => some.reduce<Bound | undefined>((top, one) => (top && viewOf(one).above < viewOf(top).above ? top : one), undefined)
  const isLeft = (one: Bound) => isKept(one, event.composedPath()[0]) || (/^(.|Delete)$/.test(keysOf(one)) && isTyped())
  const its = bound.filter((one) => matches(event, keysOf(one)) && (one.inWord || !event.isComposing) && isInReach(one))
  const found = topOf(its.filter(isAble))
  if (!found) {
    const cannot = topOf(its.filter((one) => one.refuse && !BROWSER_GOES_ON.has(one.act)))
    if (cannot && !isLeft(cannot) && cannot.refuse?.()) return event.preventDefault()
    // a page that saves with it can't now: the browser would save the page itself as a file
    if (matches(event, ACTS.keepVersion) && bound.some((one) => one.act === 'keepVersion')) event.preventDefault()
    const into = !takesLetters(event.composedPath()[0]) && INTO_TEXT.find((act) => matches(event, ACTS[act]))
    return into ? mayCome(into) : unheard(event)
  }
  if (isKept(found, event.composedPath()[0])) return
  if (/^(.|Delete)$/.test(keysOf(found)) && isTyped()) return unheard(event)
  event.preventDefault()
  if (event.repeat) return
  down = event.code // while it is held it presses nothing of what comes of it
  run(found)
}
let byKey: Element | null = null // the button that a key presses now
let presses = 0 // by a key or a click
function run(one: Bound): void {
  presses += 1
  doing(one.act)
  byKey = one.button?.() ?? null
  window.setTimeout(() => { byKey = null }) // what it opens is there by then
  one.run()
}

/** What opens a dialog now, which has the focus back as that goes: what has it, in an editor its text, or the
 * button whose key was pressed while nothing had it. */
export function openedBy(): HTMLElement | null {
  const at = focusedNow()
  const by = at && at !== document.body ? at : byKey
  return by instanceof HTMLElement ? by : null
}

/** What has the focus, also in a tree of its own, as an editor's text is. */
export function focusedNow(): Element | null {
  let at = document.activeElement
  while (at?.shadowRoot?.activeElement) at = at.shadowRoot.activeElement
  return at
}
/** Whether the focus is in a field that takes text, which has an undo of its own. */
export function isTyping(): boolean {
  const at = focusedNow()
  return at instanceof HTMLElement && (at.isContentEditable || at.matches(TEXT))
}
const TEXT = `textarea, input${['checkbox', 'radio', 'button', 'submit', 'reset', 'range', 'color', 'file'].map((type) => `:not([type=${type}])`).join('')}`

/** Whether `event` is a press of `keys`, as `acts.ts` writes them. */
export function matches(event: KeyboardEvent, keys: string): boolean {
  if (keys === '?') return event.key === '?' && !event.altKey && !event.ctrlKey && !event.metaKey // Shift or not
  const parts = keys.split('+')
  const key = parts.pop() ?? ''
  const wants = (name: string) => parts.includes(name)
  if (event.altKey !== wants('Alt') || event.metaKey) return false
  if (event.ctrlKey !== wants('Ctrl') || (event.shiftKey && !wants('Shift'))) return false
  if (wants('Shift') && !event.shiftKey) return false
  if (/^[A-Z]$/.test(keys)) return letterOf(event) === keys
  // by its place too: with Alt, a Mac types another letter
  if (/^[A-Z]$/.test(key)) return event.code === `Key${key}` || event.key.toUpperCase() === key
  if (/^\d$/.test(key)) return event.code === `Digit${key}` || event.key === key
  // the full stop is where a Dvorak keyboard has V, and a Russian one a letter of its own
  if (key === '.') return event.key === key || (event.code === 'Period' && !/^[a-z]$/i.test(event.key))
  return event.key === key || event.code === key
}

/** Whether a plain key of a page belongs to what has the focus: a letter to the field it is typed in, or
 * to the rows of a result, Enter to another button or link, Del to nearly all. A field may be in a tree
 * of its own, as the editor is. */
function isKept(found: Bound, target: EventTarget | null | undefined): boolean {
  const keys = keysOf(found)
  if (/[^+]\+|^F\d+$/.test(keys) || keys === 'Escape' || !(target instanceof HTMLElement)) return false
  if (keys === 'Enter') return target !== found.button?.() && !!target.closest('button, a, summary')
  if (keys === 'Delete' && !isOfPage(target, found.button?.())) return true
  return takesLetters(target)
}
/** Whether Del there means the thing that the page is about, whose button is `button`: only while no
 * more than the page itself has the focus, or what is marked `data-del`, the thing's own title and
 * buttons. All else is of another thing: a row, a tag, a line, a tab; and a link leads to one. A row that
 * is marked `data-del="row"` is what its page's button is of, while it has the focus; what is typed in a small
 * form there (`data-del="off"`) is none of it. */
function isOfPage(target: Element, button?: Element | null): boolean {
  if (target === document.body || !!button && target !== button && target.contains(button)) return true
  const of = target.closest('[data-del]')?.getAttribute('data-del') ?? 'off'
  return of === 'row' || of !== 'off' && !target.closest('a[href]')
}
