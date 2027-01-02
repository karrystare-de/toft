// The rows of a page's lists, walked with the keyboard. A page only marks each row with `data-row` and
// what it is known by: its id, or another name that stays when its title changes. Then the arrows walk
// from the page's filter to the rows and back, Ctrl+Enter and Alt+Enter open the one with the focus
// elsewhere, Space ticks it, and the focus stays with it whatever the list does.
//
// The focus itself goes from row to row, to the link that opens each; so Enter, the menu of the mouse
// and a screen reader have what they have on any link. A row without one has the focus on its box to
// tick, or on itself.
//
// `data-space="WORDS"` on a button in a row: Space presses that one in place of a box to tick, and does what
// the words say. On a box to tick: Space goes to it, and only the next one ticks it.
//
// `data-rows="NAME"` on what holds some of the rows makes a list of its own of them, which keeps its
// focus: for two lists on one page, where the same thing may stand in both. `data-walks` beside it: it
// walks its rows itself, and leaves by the arrow up. `data-rest` is for the words that say how many
// more there are than show.
//
// No key does something to a row that its reader did not mean. Rows that are not yet what the filter
// says are not gone into (`behind.ts`); a key that is held does one thing; and where the focus went to
// another row by itself, that one takes no key of an act until it could be seen.
import { inject, type InjectionKey, nextTick, onBeforeUnmount, onMounted, shallowRef, watch } from 'vue'
import { type Act, ACTS } from './acts'
import { type Asked, provideAsked } from './behind'
import { type Focusable, give, isNobodys } from './focus'
import { underHead, underHeads } from './heads'
import { filterIn, focusedNow, matches, type PartKeys, usePartKeys } from './keys'
import type { Place as Opens } from './looking'
import { MOMENT } from './moment'
import { awayFrom, NAMES_NOTHING, tell } from './notices'
import { placeOn } from './sought'

const ROW = '[data-row]'
const LIST = '[data-rows]'
/** In a list that a button in a row opened. */
const OPENED = '.pop-list *'
/** What in a row takes its keys itself. */
const FIELD = `input:not([type=checkbox]), select, textarea, [contenteditable], ${OPENED}`
const SOME = 10 // rows a screen has, where nothing says how high one is

/** Open a page in a tab of its own, or beside this one (`App.vue`). */
export const ELSEWHERE: InjectionKey<(place: Opens, where: 'tab' | 'beside') => void> = Symbol('how a row is opened elsewhere')

export const rowOf = (at: Element | null | undefined): HTMLElement | null => at?.closest<HTMLElement>(ROW) ?? null
const listOf = (row: Element) => row.closest<HTMLElement>(LIST)
const nameOf = (row: Element) => listOf(row)?.dataset.rows ?? null
const isShown = (one: Element) => one.checkVisibility?.() ?? true
const rowsOf = (pane: Element): HTMLElement[] => [...pane.querySelectorAll<HTMLElement>(ROW)].filter(isShown)
const tickOf = (row: Element) => row.querySelector<HTMLElement>('[data-space]') ?? row.querySelector<HTMLInputElement>('input[type=checkbox]')
const labelOf = (box: HTMLElement) => (box as HTMLInputElement).labels?.[0]?.textContent?.trim()
/** Why Space does nothing there: null when it does. */
const whyNot = (box: HTMLElement): string | null => {
  if (box.matches(':disabled')) return box.title || 'It can’t be ticked here'
  return box.matches('[aria-disabled=true]') ? box.querySelector('.tip')?.textContent?.trim() ?? 'It can’t be pressed now' : null
}
const linkOf = (row: Element) => (row.matches('a[href]') ? row : row.querySelector('a[href]')) as HTMLElement | null
/** What has the focus of a row that is walked to. */
const mainOf = (row: HTMLElement): HTMLElement => linkOf(row) ?? row.querySelector<HTMLElement>('input[type=checkbox]:not(:disabled)') ?? row

/** Give the focus to `to`, in a row, and bring that into sight: who asked for it looks at it. */
function go(to: HTMLElement): void {
  moved = null
  if (to.matches(ROW) && !to.matches('a[href], [tabindex]')) to.tabIndex = -1
  to.focus({ preventScroll: true })
  inSight(to)
}
/** Not under what stays over a list (`heads.ts`; `scroll-margin` in `style.css`), and also when the list is
 * scrolled sideways. */
function inSight(to: HTMLElement): void {
  underHead(to)
  for (const one of [rowOf(to), to]) one?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}

/** What scrolls the page in `pane`: the window, or the side that it is. */
const scrollerOf = (pane: Element): Element =>
  (/auto|scroll/.test(getComputedStyle(pane).overflowY) ? pane : document.scrollingElement ?? document.documentElement)
const heightOf = (scroller: Element) => (scroller === document.scrollingElement ? window.innerHeight : scroller.clientHeight)

// -- where the focus is, to find it again

/** Where in a list the focus is: the row, and those around it as they were. */
export interface Place {
  list: string | null; id: string; order: string[]
  /** At the row's box to tick; else at which of its links. */
  tick: boolean; link: number
}
const order = (pane: Element, list: string | null) => rowsOf(pane).filter((row) => nameOf(row) === list)
const idOf = (row: HTMLElement) => row.dataset.row ?? ''

export function placeIn(pane: Element, at: Element | null): Place | null {
  const row = pane.contains(at) ? rowOf(at) : null
  if (!row || !at) return null
  const list = nameOf(row)
  return { list, id: idOf(row), order: order(pane, list).map(idOf), tick: at.matches('[type=checkbox]'), link: [...row.querySelectorAll('a[href]')].indexOf(at) }
}
interface Found {
  to: HTMLElement
  /** The arrow that leads there from the row that is gone; none: it is the row itself. */
  by: 'ArrowDown' | 'ArrowUp' | null
  /** Whether all that stood after the row are gone with it, as they are when others push them down. */
  isPushed: boolean
}
/** What is at `place` now: the row, else the one after it that is still there, else the one before; its
 * link or its box, and never a button, which may do another thing by now. Null when none of them is
 * there: a row that never stood beside it is not what its reader was at. */
export function foundAt(pane: Element, { list, id, order: was, tick, link }: Place): Found | null {
  const there = new Map(order(pane, list).reverse().map((row) => [idOf(row), row])) // the first of two with one id
  const here = was.indexOf(id)
  const firstOf = (ids: string[]) => ids.map((one) => there.get(one)).find((row) => !!row)
  const [itself, after] = [there.get(id), was.slice(here + 1)]
  const next = firstOf(after)
  const row = itself ?? next ?? firstOf(was.slice(0, Math.max(here, 0)).reverse())
  if (!row) return null
  const like = tick ? row.querySelector<HTMLElement>('input[type=checkbox]:not(:disabled)') : itself ? row.querySelectorAll<HTMLElement>('a[href]')[link] : null
  return { to: like ?? mainOf(row), by: itself ? null : next ? 'ArrowDown' : 'ArrowUp', isPushed: !itself && !next && !!after.length }
}

let rests = 0 // two pages side by side may have the same list
/** When the focus went to another row by itself, and by which arrow its reader would have gone there. */
let moved: { to: Element | null; at: number; by: Found['by'] } | null = null
const itWent = (by: Found['by']) => { moved = { to: document.activeElement, at: performance.now(), by } }
const wentTo = ({ by }: Found) => { if (by) itWent(by) }
/** Whether nobody has seen yet where the focus is: a second press was meant for the row before it. */
const isUnseen = () => !!moved && document.activeElement === moved.to && performance.now() - moved.at < MOMENT

/** How many rows show at most while one that others pushed down is looked for. */
const REACH = 500

/** Where the focus was in a page, and what tells how far that has come since. */
interface Had {
  at: Element; page: Element; place: Place | null; list: HTMLElement | null
  /** How far down in the page its row is, however far that is scrolled. */
  deep: number
  /** What the rows were of. */
  question: string
  /** It was looked for, and is further down than anybody walks. */
  isFar?: boolean
}
/** Know where the focus is in the rows of `pane`, and give it back when the list changes under it: a
 * row that is moved loses it, one that is gone leaves it to its neighbour. It scrolls nothing, but to
 * keep the row where it was on the screen. `into`: the row was gone into, as a folder is, and `at` has
 * the focus until what is in there can be walked. What this gives puts the focus back on the row that
 * the page was left at, or into the text, and says whether it did: for who comes back from the page beside. */
function useKeptFocus(pane: () => HTMLElement | null | undefined, asked: ReadonlySet<Asked>, into: (at: Element) => void): () => boolean {
  let had: Had | null = null
  let last: Had | null = null // the row that the focus left this page from
  let text: HTMLElement | null = null // or the text
  let gone: { had: Had; at: Element } | null = null // the list has neither it nor its neighbours: for now, it may be
  const question = () => [...asked].map((one) => one.question?.() ?? '').join('\n')
  const pageOf = (at: Element) => [...pane()?.children ?? []].find((one) => one.contains(at)) ?? null
  function deepOf(at: Element): number {
    const [box, row] = [pane(), rowOf(at)]
    return box && row ? row.getBoundingClientRect().top + scrollerOf(box).scrollTop : 0
  }
  /** What comes above a row pushes it down: scroll by as much, where the row was in sight. A page at its
   * start stays there, for as long as that shows the row. The browser would do it for some lists, and not
   * for a table that scrolls sideways: `style.css` has it leave this alone (`overflow-anchor`). */
  function hold(box: HTMLElement, { at, deep }: Had): void {
    const [row, scroller] = [rowOf(at), scrollerOf(box)]
    const [by, top] = [deepOf(at) - deep, deep - scroller.scrollTop]
    if (!row || !by || top < 0 || top > heightOf(scroller)) return
    if (scroller.scrollTop) scroller.scrollTop += by
    else row.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
  }
  // A window of another width, or words that open, move the row too. Nothing is to be scrolled for that,
  // then or with the next change of the list: from now on the row is where it is.
  const sized = new ResizeObserver(() => { if (had) had.deep = deepOf(had.at) })
  function note(): void {
    if (gone?.at !== document.activeElement) gone = null
    const [box, at] = [pane(), document.activeElement]
    const isHere = !!at && !!box?.contains(at)
    const list = isHere ? listOf(at) : null
    const place = box ? placeIn(box, at) : null
    const page = at && (place || list) ? pageOf(at) : null
    if (page !== had?.page) sized.disconnect()
    if (page) sized.observe(page)
    // rows that are behind are of the question before
    const isOf = [...asked].some((one) => one.behind?.()) ? had?.question ?? '' : question()
    had = at && page ? { at, page, place, list, deep: deepOf(at), question: isOf } : null
    if (!isHere) return
    last = place ? had : null
    text = at.shadowRoot?.querySelector<HTMLElement>('[contenteditable=true]') ?? null
  }
  /** It went from there: by a press elsewhere, or as the list was drawn again, which is known by then. */
  function left(): void {
    const was = had
    setTimeout(() => { if (was && had === was && document.activeElement !== was.at) had = null })
  }
  function drawn(): void {
    if (!last?.page.isConnected) last = null
    if (!had?.page.isConnected) had = null // it is another page
    const [box, was, at] = [pane(), had, document.activeElement]
    if (!box) return
    if (gone && at === gone.at) return void comeBack(box, gone.had)
    if (!was || at && at !== document.body && at !== was.at) return
    if (box.contains(was.at)) {
      if (at !== was.at) give(was.at as HTMLElement) // it was moved
      hold(box, was)
      return note()
    }
    const { place } = was
    const isIn = !!place && [...asked].some((one) => one.entered?.(place.id))
    if (!isIn && comeBack(box, was)) return
    const to = was.list?.isConnected && was.list.matches('[tabindex]') ? was.list : filterIn(box) ?? box
    give(to)
    if (isIn) into(to)
    else if (place) gone = { had: was, at: to }
  }
  function comeBack(box: HTMLElement, was: Had): boolean {
    const found = was.place && foundAt(box, was.place)
    if ((!found || found.isPushed) && isSought(box, was) || !found) return false
    if (found.to.matches(ROW)) found.to.tabIndex = -1
    const wasAway = !!gone
    give(found.to)
    wentTo(found)
    if (wasAway) inSight(found.to)
    return true
  }
  /** Whether the row may be after those that show, as many others were put before it: they are asked for,
   * and this is called again once they are there. */
  function isSought(box: HTMLElement, was: Had): boolean {
    const { length } = was.place && !was.place.list ? order(box, null) : []
    if (!length || was.isFar || was.question !== question()) return false
    if (length < REACH) return [...asked].some((one) => one.further?.())
    was.isFar = true
    tell(`The row you were at is not among the first ${length}. The filter finds it.`, { on: NAMES_NOTHING })
    return false
  }
  const acted = () => { gone = null } // who types in the filter by then has found another place
  const seen = new MutationObserver(drawn)
  onMounted(() => {
    const box = pane()
    if (box) seen.observe(box, { childList: true, subtree: true })
    document.addEventListener('focusin', note)
    document.addEventListener('focusout', left)
    for (const kind of ['keydown', 'pointerdown']) document.addEventListener(kind, acted)
  })
  onBeforeUnmount(() => {
    seen.disconnect()
    sized.disconnect()
    document.removeEventListener('focusin', note)
    document.removeEventListener('focusout', left)
    for (const kind of ['keydown', 'pointerdown']) document.removeEventListener(kind, acted)
  })
  return () => {
    if (text?.isConnected) {
      text.focus({ preventScroll: true })
      return true
    }
    const [box, place] = [pane(), last?.place]
    const found = box && place ? foundAt(box, place) : null
    if (!found) return false
    go(found.to)
    wentTo(found)
    return true
  }
}

/** Go to the row of `box` known by `id`, or to its first, once the page is as it will be. */
export async function toRow(box: Element | null | undefined, id?: string): Promise<void> {
  await nextTick()
  const rows = box ? rowsOf(box) : []
  const row = id === undefined ? rows[0] : rows.find((one) => idOf(one) === id)
  if (row) go(mainOf(row))
}

/** For a page that knows better than its neighbour what has the focus once a row went by a change of the
 * page's own: `to` has it, unless the reader took it elsewhere meanwhile. Nobody could see that yet, so it
 * takes no key of an act for half a second, as a row does. */
export function goOn(to: Focusable | null | undefined): void {
  if (!to || !isNobodys()) return
  const was = moved?.to === document.activeElement ? moved : null
  to.focus()
  itWent(was && rowOf(was.to) === rowOf(document.activeElement) ? was.by : null)
}

// -- the keys

export interface RowKeys {
  /** Go to the first row. */
  toFirst: () => void
  /** Whether that is the way in: there is one, and no filter. */
  isWayIn: () => boolean
  /** Go back to the row that the page was left at. False: it was left at none, or shows another page. */
  toLast: () => boolean
}
/** The rows of the page in `pane` have their keys, for as long as this component is there. */
export function useRowKeys(pane: () => HTMLElement | null | undefined, level: () => string | null): RowKeys {
  const open = inject(ELSEWHERE, null)
  /** Those that are walked from here. */
  const walked = (box: Element) => rowsOf(box).filter((row) => !row.closest('[data-walks]'))
  const first = () => {
    const box = pane()
    return box ? walked(box)[0] : undefined
  }
  const asked = provideAsked()
  const isBehind = () => [...asked].some((one) => one.behind?.())
  const failures = () => [...asked].flatMap((one) => one.failure?.() ?? [])
  /** `at` has the focus until the rows are what the filter says; then the one `down` from it. */
  interface Wait { at: Element; down: number; isIn: boolean; failed: unknown[] }
  const waits = shallowRef<Wait | null>(null)
  const wait = (at: Element, isIn = false) => { waits.value = { at, down: 1, isIn, failed: failures() } }
  const toLast = useKeptFocus(pane, asked, (at) => wait(at, true))
  watch([waits, isBehind, failures], () => {
    const [box, now] = [pane(), waits.value]
    if (!box || !now) return
    const hasFailed = failures().some((one) => !now.failed.includes(one))
    if (!hasFailed && document.activeElement === now.at && isBehind()) return
    waits.value = null
    if (hasFailed || document.activeElement !== now.at) return // the reader is elsewhere by now
    const all = stops(box)
    const to = all[Math.min(all.indexOf(now.at as HTMLElement) + now.down, all.length - 1)]
    if (!to || to === now.at) return
    goTo(box, to)
    if (now.isIn) itWent(null)
  }, { flush: 'post' })
  /** A key in the filter: down to the rows. */
  function fromFilter(event: KeyboardEvent, box: HTMLElement, at: HTMLElement): void {
    const { value: now } = waits
    const suggests = at.getAttribute('aria-expanded') === 'true' || at.hasAttribute('list')
    const isStep = isPlain(event) && !suggests && /^Arrow(Up|Down)$/.test(event.key)
    if (now && isPlain(event) && event.key === 'Enter') return event.preventDefault() // of a row that is not there yet
    if (now && isStep) {
      event.preventDefault()
      const down = now.down + (event.key === 'ArrowDown' ? 1 : -1)
      waits.value = down ? { ...now, down } : null
      return
    }
    if (now && !/^(Alt|Control|Meta|Shift)$/.test(event.key)) waits.value = null // it goes on in the filter
    if (!isStep) return
    if (event.key === 'ArrowDown') for (const one of asked) if (one.behind?.()) one.now?.()
    if (event.key === 'ArrowDown' && isBehind()) {
      event.preventDefault()
      return wait(at)
    }
    const to = step(box, at, event.key)
    if (!to) return
    event.preventDefault()
    goTo(box, to)
  }

  /** The rows and the filter, as they stand on the page. */
  function stops(box: HTMLElement): HTMLElement[] {
    const [rows, field] = [rowsOf(box), filterIn(box)]
    if (!field) return rows
    const after = rows.findIndex((row) => field.compareDocumentPosition(row) & Node.DOCUMENT_POSITION_FOLLOWING)
    return after < 0 ? [...rows, field] : [...rows.slice(0, after), field, ...rows.slice(after)]
  }
  let told: HTMLElement | null = null // the last row, which says what is not there
  function goTo(box: HTMLElement, stop: HTMLElement): void {
    told?.removeAttribute('aria-describedby')
    told = null
    if (!stop.matches(ROW)) return stop.focus()
    const main = mainOf(stop)
    const list = nameOf(stop)
    const isAfter = (one: Element) => !!(stop.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING)
    const words = order(box, list).at(-1) === stop ? [...box.querySelectorAll<HTMLElement>('[data-rest]')].filter((one) => nameOf(one) === list) : []
    const rest = words.find(isAfter) ?? words.at(-1)
    if (rest?.textContent?.trim() && !main.hasAttribute('aria-describedby')) {
      rest.id ||= `rest-${rests += 1}`
      main.setAttribute('aria-describedby', rest.id)
      told = main
      if (isAfter(rest)) rest.scrollIntoView?.({ block: 'nearest' })
    }
    go(main)
  }
  /** The row a screen on, or back, in whichever list of the page: the last one that shows together with
   * `row`. */
  function screenFrom(box: HTMLElement, row: HTMLElement, by: 1 | -1): HTMLElement | undefined {
    const rows = walked(box)
    const here = rows.indexOf(row)
    const { top, height } = row.getBoundingClientRect()
    underHead(row)
    if (!height) return rows[Math.min(rows.length - 1, Math.max(0, here + by * SOME))]
    const { scrollMarginTop, scrollMarginBottom } = getComputedStyle(row)
    const view = heightOf(scrollerOf(box)) - (parseFloat(scrollMarginTop) || 0) - (parseFloat(scrollMarginBottom) || 0)
    const isNear = (one: HTMLElement) => {
      const its = one.getBoundingClientRect()
      return by > 0 ? its.bottom - top <= view : top + height - its.top <= view
    }
    let to = here + by
    while (rows[to + by] && isNear(rows[to + by] as HTMLElement)) to += by
    return rows[to] ?? row
  }

  function step(box: HTMLElement, from: HTMLElement, key: string): HTMLElement | undefined {
    const all = stops(box)
    const list = from.matches(ROW) ? listOf(from) : null
    if (list?.matches('[data-walks]')) return key === 'ArrowUp' ? all[all.findIndex((one) => list.contains(one)) - 1] : undefined
    if (key === 'ArrowDown') return all[all.indexOf(from) + 1]
    if (key === 'ArrowUp') return all[all.indexOf(from) - 1]
    if (!from.matches(ROW)) return undefined
    if (key === 'Home') return order(box, nameOf(from))[0]
    if (key === 'End') return order(box, nameOf(from)).at(-1)
    if (key === 'PageDown' || key === 'PageUp') return screenFrom(box, from, key === 'PageDown' ? 1 : -1)
    return undefined
  }
  const isPlain = ({ altKey, ctrlKey, metaKey, shiftKey }: KeyboardEvent) => !altKey && !ctrlKey && !metaKey && !shiftKey
  function pressed(event: KeyboardEvent): void {
    const [box, at] = [pane(), event.target]
    if (!box || !(at instanceof HTMLElement) || !box.contains(at)) return
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return // a letter that is being composed
    if (at === filterIn(box)) return fromFilter(event, box, at)
    const row = rowOf(at)
    if (!row || at.matches(FIELD)) return
    const link = at.closest<HTMLElement>('a[href]') ?? linkOf(row)
    const where = matches(event, ACTS.openInTab) ? 'tab' : matches(event, ACTS.openBeside) ? 'beside' : null
    if (where && link && open) {
      event.preventDefault()
      return open(placeOn(link), where)
    }
    if (!isPlain(event)) return
    if (event.key === ' ') return tick(event, at, row)
    const to = step(box, row, event.key)
    if (!to || to === row) {
      if (to || /^Arrow(Down|Up)$/.test(event.key) && !row.closest('[data-walks]') && step(box, row, 'Home')) event.preventDefault() // it is there already
      return
    }
    event.preventDefault()
    goTo(box, to)
  }
  function tick(event: KeyboardEvent, at: HTMLElement, row: HTMLElement): void {
    const box = tickOf(row)
    if (!box || at.matches('button, summary, input')) return // Space is its own there
    event.preventDefault()
    const why = whyNot(box)
    if (why) tell(`${why}.`, { on: awayFrom(level(), 'a line can’t be ticked.') })
    else if (box.matches('input[data-space]')) go(box)
    else box.click()
  }
  /** A press that was not meant for the row that has the focus, before anything in the row hears it: of an
   * act, while nobody could see yet that the focus went on by itself, or by a key that is held, maybe
   * since another row had it. The arrow to the row that the focus went to by then has been obeyed. */
  function tooEarly(event: KeyboardEvent): void {
    const { target: at, key, repeat } = event
    if (key === 'Tab') underHeads(pane())
    const row = at instanceof HTMLElement && !at.matches(FIELD) && pane()?.contains(at) ? rowOf(at) : null
    if (!row) return
    const isHeld = repeat && (key === 'Enter' || !!tickOf(row) || (at as HTMLElement).matches('button, summary')) // else Space scrolls
    const isMissed = (key === 'Enter' || key === ' ') && (isHeld || isUnseen())
    const isThere = isUnseen() && isPlain(event) && key === moved?.by
    if (!isMissed && !isThere) return
    event.preventDefault()
    event.stopPropagation()
    if (isThere) moved = null // and its reader has seen it
  }
  const typed = ({ target }: Event) => { if (target === waits.value?.at) waits.value = null }
  onMounted(() => {
    document.addEventListener('input', typed)
    document.addEventListener('keydown', pressed)
    document.addEventListener('keydown', tooEarly, true)
  })
  onBeforeUnmount(() => {
    document.removeEventListener('input', typed)
    document.removeEventListener('keydown', pressed)
    document.removeEventListener('keydown', tooEarly, true)
  })

  const now = () => {
    const at = focusedNow()
    if (at?.matches(OPENED)) return undefined
    const row = rowOf(at)
    return row && pane()?.contains(row) && !row.closest('[data-walks]') ? row : first()
  }
  usePartKeys({
    name: 'On a row', at: now, later: '↓ in the filter goes to the first one, or Tab to any. F1 there shows their keys.',
    lines: () => linesOf(now()),
  })
  return { toFirst: () => { const row = first(); if (row) go(mainOf(row)) }, isWayIn: () => !filterIn(pane()) && !!first(), toLast }
}

function linesOf(row: HTMLElement | undefined): ReturnType<PartKeys['lines']> {
  if (!row) return []
  const [at, box] = [focusedNow(), tickOf(row)]
  const said = box && !whyNot(box) ? box.dataset.space ?? box.getAttribute('aria-label') ?? labelOf(box) ?? 'Tick it' : ''
  return [
    ['Walk the rows', 'ArrowDown | ArrowUp'], ['To the first, and the last', 'Home | End'], ['A screen on, and back', 'PageDown | PageUp'],
    ...(linkOf(row) ? [
      ...(row.contains(at) && !at?.closest('a[href]') ? [] : [['Open it', ACTS.open] as const]),
      ['Open it in a tab', ACTS.openInTab] as const, ['Open it beside', ACTS.openBeside] as const,
    ] : []),
    ...(said ? [[said, 'Space'] as const] : []),
  ]
}

/** For `useKey`: the act of a button that each row has one of (`<KeyButton in-row="…">`). The key
 * presses that of the row with the focus. */
export function inRow(act: Act): { press: () => void; button: () => HTMLElement | null; enabled: () => boolean } {
  const button = () => rowOf(focusedNow())?.querySelector<HTMLElement>(`[data-act=${act}]:not([aria-disabled])`) ?? null
  return { button, enabled: () => !!button(), press: () => { if (!isUnseen()) button()?.click() } }
}

/** Remember the row that `at` is in. What this gives puts the focus back on it, or on its neighbour, else
 * at the way to the others: for a box that takes the focus from a page. */
export function rowKept(at: Element | null): () => void {
  const pane = at?.closest<HTMLElement>('main, .beside-page')
  const place = pane ? placeIn(pane, at) : null
  return () => {
    if (!pane?.isConnected || !place) return
    const found = foundAt(pane, place)
    if (!found) return void (filterIn(pane) ?? pane).focus({ preventScroll: true })
    go(found.to)
    wentTo(found)
  }
}
