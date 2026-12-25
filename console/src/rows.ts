// The rows of a page's lists, walked with the keyboard. A page only marks each row with `data-row` and
// what it is known by: its id, or another name that stays when its title changes. Then the arrows walk
// from the page's filter to the rows and back, Ctrl+Enter and Alt+Enter open the one with the focus
// elsewhere, Space ticks it, and the focus stays with it whatever the list does.
//
// The focus itself goes from row to row, to the link that opens each; so Enter, the menu of the mouse
// and a screen reader have what they have on any link. A row without one has the focus on its box to
// tick, or on itself.
//
// `data-rows="NAME"` on what holds some of the rows makes a list of its own of them, which keeps its
// focus: for two lists on one page, where the same thing may stand in both. `data-walks` beside it: it
// walks its rows itself, and leaves by the arrow up. `data-rest` is for the words that say how many
// more there are than show.
import { inject, type InjectionKey, onBeforeUnmount, onMounted, ref, type Ref } from 'vue'
import { type Act, ACTS } from './acts'
import { filterIn, focusedNow, matches, type PartKeys, usePartKeys } from './keys'
import { MOMENT } from './moment'
import { tell } from './notices'

const ROW = '[data-row]'
const LIST = '[data-rows]'
/** What in a row takes the arrows and Space itself. */
const FIELD = 'input:not([type=checkbox]), select, textarea, [contenteditable]'
const SOME = 10 // rows a screen has, where nothing says how high one is

/** Open a page in a tab of its own, or beside this one (`App.vue`). */
export const ELSEWHERE: InjectionKey<(place: string, where: 'tab' | 'beside') => void> = Symbol('how a row is opened elsewhere')

export const rowOf = (at: Element | null | undefined): HTMLElement | null => at?.closest<HTMLElement>(ROW) ?? null
const listOf = (row: Element) => row.closest<HTMLElement>(LIST)
const nameOf = (row: Element) => listOf(row)?.dataset.rows ?? null
const isShown = (one: Element) => one.checkVisibility?.() ?? true
const rowsOf = (pane: Element): HTMLElement[] => [...pane.querySelectorAll<HTMLElement>(ROW)].filter(isShown)
const tickOf = (row: Element) => row.querySelector<HTMLInputElement>('input[type=checkbox]')
const linkOf = (row: Element) => (row.matches('a[href]') ? row : row.querySelector('a[href]')) as HTMLElement | null
/** What has the focus of a row that is walked to. */
const mainOf = (row: HTMLElement): HTMLElement => linkOf(row) ?? row.querySelector<HTMLElement>('input[type=checkbox]:not(:disabled)') ?? row

/** Give the focus to `to`, in a row, and bring that into sight. */
function go(to: HTMLElement): void {
  if (to.matches(ROW) && !to.matches('a[href], [tabindex]')) to.tabIndex = -1
  to.focus({ preventScroll: true })
  inSight(to)
}
/** Not under the page's head, which stays (`scroll-margin` in `style.css`), and also when the list is
 * scrolled sideways. */
function inSight(to: HTMLElement): void {
  for (const one of [rowOf(to), to]) one?.scrollIntoView?.({ block: 'nearest', inline: 'nearest' })
}

// -- where the focus is, to find it again

/** Where in a list the focus is: the row, and those around it as they were. */
export interface Place {
  list: string | null; id: string; order: string[]
  /** Which thing in the row, of those like it: its link, its box, a button. */
  tag: string; nth: number
}
const order = (pane: Element, list: string | null) => rowsOf(pane).filter((row) => nameOf(row) === list)
const idOf = (row: HTMLElement) => row.dataset.row ?? ''

export function placeIn(pane: Element, at: Element | null): Place | null {
  const row = pane.contains(at) ? rowOf(at) : null
  if (!row || !at) return null
  const list = nameOf(row)
  return { list, id: idOf(row), order: order(pane, list).map(idOf), tag: at.tagName, nth: [...row.querySelectorAll(at.tagName)].indexOf(at) }
}
/** What is at `place` now: the row, else the one after it that is still there, else the one before.
 * Null while the list has none. */
export function foundAt(pane: Element, { list, id, order: was, tag, nth }: Place): { to: HTMLElement; same: boolean } | null {
  const rows = order(pane, list)
  const here = was.indexOf(id)
  const row = [id, ...was.slice(here + 1), ...was.slice(0, Math.max(here, 0)).reverse()]
    .reduce<HTMLElement | undefined>((found, one) => found ?? rows.find((row) => idOf(row) === one), undefined) ?? rows[0]
  if (!row) return null
  const same = idOf(row) === id
  // in another row its link, and not another one that it has too
  const like = same || tag !== 'A' ? row.querySelectorAll<HTMLElement>(tag)[nth] : undefined
  return { to: like ?? mainOf(row), same }
}

let movedAt = -Infinity // when the focus went to another row by itself
/** Whether nobody has seen yet where the focus is: a second press was meant for the row before it. */
const isUnseen = () => performance.now() - movedAt < MOMENT

/** Know where the focus is in the rows of `pane`, and give it back when the list changes under it: a
 * row that is moved loses it, one that is gone leaves it to its neighbour. It scrolls nothing. */
function useKeptFocus(pane: () => HTMLElement | null | undefined, changed: () => void): void {
  interface Had { at: Element; page: Element | null; place: Place | null; list: HTMLElement | null }
  let had: Had | null = null
  const pageOf = (at: Element) => [...pane()?.children ?? []].find((one) => one.contains(at)) ?? null
  function note(): void {
    const [box, at] = [pane(), document.activeElement]
    const list = at && box?.contains(at) ? listOf(at) : null
    const place = box ? placeIn(box, at) : null
    had = at && (place || list) ? { at, page: pageOf(at), place, list } : null
  }
  /** It went from there: by a press elsewhere, or as the list was drawn again, which is known by then. */
  function left(): void {
    const was = had
    setTimeout(() => { if (was && had === was && document.activeElement !== was.at) had = null })
  }
  function drawn(): void {
    changed()
    const [box, was, at] = [pane(), had, document.activeElement]
    if (!box || !was) return
    if (at && at !== document.body) return void (at === was.at && note())
    if (!was.page?.isConnected) return // it is another page
    const found = was.place && foundAt(box, was.place)
    if (found && !found.same) movedAt = performance.now()
    if (found?.to.matches(ROW)) found.to.tabIndex = -1
    ;(found?.to ?? (was.list?.isConnected ? was.list : filterIn(box) ?? box)).focus({ preventScroll: true })
    note()
  }
  const seen = new MutationObserver(drawn)
  onMounted(() => {
    const box = pane()
    if (box) seen.observe(box, { childList: true, subtree: true })
    document.addEventListener('focusin', note)
    document.addEventListener('focusout', left)
  })
  onBeforeUnmount(() => {
    seen.disconnect()
    document.removeEventListener('focusin', note)
    document.removeEventListener('focusout', left)
  })
}

// -- the keys

/** The rows of the page in `pane` have their keys, for as long as this component is there. Gives
 * whether they are the only way in: there are some, and no filter. */
export function useRows(pane: () => HTMLElement | null | undefined): { alone: Ref<boolean>; toFirst: () => void } {
  const open = inject(ELSEWHERE, null)
  const some = ref(false)
  const alone = ref(false)
  const walked = () => rowsOf(pane() ?? document.createElement('div')).filter((row) => !row.closest('[data-walks]'))
  useKeptFocus(pane, () => {
    some.value = !!pane()?.querySelector(ROW)
    alone.value = some.value && !filterIn(pane())
  })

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
    const rest = order(box, list).at(-1) === stop ? [...box.querySelectorAll<HTMLElement>('[data-rest]')].find((one) => nameOf(one) === list) : undefined
    if (rest?.textContent?.trim() && !main.hasAttribute('aria-describedby')) {
      rest.id ||= `rest-${list ?? 'of-the-page'}`
      main.setAttribute('aria-describedby', rest.id)
      told = main
      if (stop.compareDocumentPosition(rest) & Node.DOCUMENT_POSITION_FOLLOWING) rest.scrollIntoView?.({ block: 'nearest' })
    }
    go(main)
  }
  /** The row a screen on, or back: the last one that shows together with `row`. */
  function screenFrom(box: HTMLElement, rows: HTMLElement[], here: number, by: 1 | -1): HTMLElement | undefined {
    const row = rows[here] as HTMLElement
    const { top, height } = row.getBoundingClientRect()
    if (!height) return rows[Math.min(rows.length - 1, Math.max(0, here + by * SOME))]
    const { scrollMarginTop, scrollMarginBottom } = getComputedStyle(row)
    const own = /auto|scroll/.test(getComputedStyle(box).overflowY) ? box.clientHeight : window.innerHeight
    const view = own - (parseFloat(scrollMarginTop) || 0) - (parseFloat(scrollMarginBottom) || 0)
    const isNear = (one: HTMLElement) => {
      const its = one.getBoundingClientRect()
      return by > 0 ? its.bottom - top <= view : top + height - its.top <= view
    }
    let to = here + by
    while (rows[to + by] && isNear(rows[to + by] as HTMLElement)) to += by
    return rows[to]
  }

  function step(box: HTMLElement, from: HTMLElement, key: string): HTMLElement | undefined {
    const all = stops(box)
    const list = from.matches(ROW) ? listOf(from) : null
    if (list?.matches('[data-walks]')) return key === 'ArrowUp' ? all[all.findIndex((one) => list.contains(one)) - 1] : undefined
    if (key === 'ArrowDown') return all[all.indexOf(from) + 1]
    if (key === 'ArrowUp') return all[all.indexOf(from) - 1]
    if (!from.matches(ROW)) return undefined
    const rows = order(box, nameOf(from))
    if (key === 'Home') return rows[0]
    if (key === 'End') return rows.at(-1)
    if (key === 'PageDown' || key === 'PageUp') return screenFrom(box, rows, rows.indexOf(from), key === 'PageDown' ? 1 : -1)
    return undefined
  }
  const isPlain = ({ altKey, ctrlKey, metaKey, shiftKey }: KeyboardEvent) => !altKey && !ctrlKey && !metaKey && !shiftKey
  function pressed(event: KeyboardEvent): void {
    const [box, at] = [pane(), event.target]
    if (!box || !(at instanceof HTMLElement) || !box.contains(at)) return
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return // a letter that is being composed
    if (at === filterIn(box)) {
      const suggests = at.getAttribute('aria-expanded') === 'true' || at.hasAttribute('list')
      const to = isPlain(event) && !suggests && /^Arrow(Up|Down)$/.test(event.key) ? step(box, at, event.key) : undefined
      if (!to) return
      event.preventDefault()
      return goTo(box, to)
    }
    const row = rowOf(at)
    if (!row || at.matches(FIELD)) return
    if (['Enter', ' '].includes(event.key) && isUnseen()) return event.preventDefault()
    const link = at.closest<HTMLElement>('a[href]') ?? linkOf(row)
    const where = matches(event, ACTS.openInTab) ? 'tab' : matches(event, ACTS.openBeside) ? 'beside' : null
    if (where && link && open) {
      event.preventDefault()
      if (!event.repeat) open(link.getAttribute('href') ?? '', where)
      return
    }
    if (!isPlain(event)) return
    if (event.key === ' ') return tick(event, at, row)
    const to = step(box, row, event.key)
    if (!to || to === row) {
      if (to || /^Arrow(Down|Up)$/.test(event.key) && !row.closest('[data-walks]') && step(box, row, 'Home')) event.preventDefault() // it is there already
      return
    }
    event.preventDefault()
    movedAt = -Infinity
    goTo(box, to)
  }
  function tick(event: KeyboardEvent, at: HTMLElement, row: HTMLElement): void {
    const box = tickOf(row)
    if (!box || at.matches('button, summary, input')) return // Space is its own there
    event.preventDefault()
    if (event.repeat) return
    if (box.disabled) tell(`${box.title || 'It can’t be ticked here'}.`)
    else box.click()
  }
  onMounted(() => { document.addEventListener('keydown', pressed) })
  onBeforeUnmount(() => { document.removeEventListener('keydown', pressed) })

  const now = () => {
    const row = rowOf(focusedNow())
    return row && pane()?.contains(row) && !row.closest('[data-walks]') ? row : walked()[0]
  }
  usePartKeys({
    name: 'On a row', at: now, later: '↓ in the filter goes to the first one, or Tab to any. F1 there shows their keys.',
    lines: () => linesOf(now()),
  })
  return { alone, toFirst: () => { const [first] = walked(); if (first) go(mainOf(first)) } }
}

function linesOf(row: HTMLElement | undefined): ReturnType<PartKeys['lines']> {
  if (!row) return []
  const [at, box] = [focusedNow(), tickOf(row)]
  const said = box && !box.disabled ? box.getAttribute('aria-label') ?? box.labels?.[0]?.textContent?.trim() ?? 'Tick it' : ''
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

/** Remember the row that has the focus in `pane`. What this gives puts the focus back on it, or on its
 * neighbour, once what took it is gone. */
export function rowKept(pane: () => Element | null | undefined): () => boolean {
  const box = pane()
  const place = box ? placeIn(box, focusedNow()) : null
  return () => {
    const now = pane()
    const found = now && place && foundAt(now, place)
    if (found) go(found.to)
    return !!found
  }
}
