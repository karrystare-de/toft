// The rows of a list with the keyboard: `rows.ts`, which every page that marks its rows has. The runs
// stand for them here; that each page has it is in tests/lists.test.ts.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { beside, shownTabs } from '../src/tabs'
import { REAL } from './answers'
import { type Answers, type Asked, close, counts, later, open, refused, row, settled, type ShownPage } from './page'

afterEach(() => { beside.value = null; close(); vi.unstubAllGlobals() })
const RUNS = '/api/levels/acme/runs'

/** A level with the runs `has.runs`, `size` to a page, each answer after `has.after` ms, or none. */
function level(first: string, size = 50) {
  const has = { runs: [...first], after: 0, fails: false }
  const answers: Answers = {
    [RUNS]: async ({ query }: Asked) => {
      const of = has.runs.filter((id) => (!query.before || id < query.before) && (!query.find || query.find.toUpperCase().includes(id)) && (!query.all || id < 'C'))
      if (has.after) await new Promise((ok) => setTimeout(ok, has.after))
      return has.fails ? refused(500, 'BROKEN', 'it broke', 'Try again.') : { runs: of.slice(0, size).map((id) => row(id)), more: of.length > size }
    },
    [`${RUNS}/counts`]: () => counts(has.runs.length),
  }
  for (const id of 'ABCDEFGHIJKLMNOPQRSTUVWXYZ') {
    answers[`${RUNS}/${id}`] = { ...row(id), artifacts: [], asks_for: [], dates: [], result: null }
    answers[`${RUNS}/${id}/log`] = { log: null, note: null, size: 0, live: false }
  }
  return { has, answers }
}
const field = (page: ShownPage) => page.the('input[type=search]', 'Filter runs') as HTMLInputElement
/** The run whose row has the focus, or what else has it. */
function at(): string {
  const now = document.activeElement as HTMLElement
  return now.closest<HTMLElement>('[data-row]')?.dataset.row ?? now.getAttribute('aria-label') ?? now.tagName
}
/** Type `text` in the filter, and let no time pass. */
async function typed(page: ShownPage, text: string) {
  field(page).focus()
  field(page).value = text
  field(page).dispatchEvent(new Event('input', { bubbles: true }))
  await settled()
}
/** Press a key where the focus is, and say whether something took it. */
function took(init: KeyboardEventInit): boolean {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
  document.activeElement?.dispatchEvent(event)
  return event.defaultPrevented
}
/** A browser that says it when what it is asked to look at has another height: that is said here. */
function sizes(): (what: string, height: number) => void {
  type Said = (entries: { borderBoxSize: { blockSize: number }[] }[]) => void
  const all = new Set<{ say: Said; of: Set<Element> }>()
  vi.stubGlobal('ResizeObserver', class {
    of = new Set<Element>()
    say: Said
    constructor(say: Said) {
      this.say = say
      all.add(this)
    }
    observe(one: Element) { this.of.add(one) }
    disconnect() { this.of.clear() }
  })
  return (what, blockSize) => { for (const { say, of } of all) if ([...of].some((one) => one.matches(what))) say([{ borderBoxSize: [{ blockSize }] }]) }
}
const ids = (page: ShownPage) => page.all('[data-row]').map((one) => one.dataset.row).join('')
/** What the focus was on after each of `keys`. */
async function went(page: ShownPage, ...keys: string[]): Promise<string> {
  const been = []
  for (const key of keys) {
    await page.press(key)
    been.push(at())
  }
  return been.join(' ')
}
async function inRows(first = 'EDCBA', size?: number) {
  const { has, answers } = level(first, size)
  const page = await open('/l/acme/runs', answers)
  field(page).focus()
  await page.press('ArrowDown')
  return { page, has }
}

describe('walking', () => {
  it('goes from the filter to the first row, from row to row, and from the first one back to the filter', async () => {
    const { page } = await inRows('CBA')
    expect(at()).toBe('C')
    expect(document.activeElement?.matches('a.strong')).toBe(true) // its link, so it is read out, and Enter opens it
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp', 'ArrowUp', 'ArrowUp')).toBe('B A A B C Filter runs')
  })
  it('leaves what is typed in the filter as it was, and the caret where it was', async () => {
    const { page } = await inRows('CBA')
    await page.type('Filter runs', 'abc')
    field(page).focus()
    field(page).setSelectionRange(1, 1)
    expect(await went(page, 'ArrowDown', 'ArrowUp')).toBe('C Filter runs')
    expect([field(page).value, field(page).selectionStart]).toEqual(['abc', 1])
  })
  it('goes to the first and the last, and a screen on and back', async () => {
    const { page } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA')
    // happy-dom lays nothing out: ten rows are a screen then
    expect(await went(page, 'End', 'Home', 'PageDown', 'PageDown', 'PageDown', 'PageUp', 'PageUp', 'PageUp')).toBe('A Z P F A K U Z')
  })
  it('goes on as far as both rows still show, where a page has a size', async () => {
    const { page } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA')
    window.innerHeight = 500
    page.all('[data-row]').forEach((one, at) => { one.getBoundingClientRect = () => new DOMRect(0, 300 + at * 100, 900, 100) })
    expect(await went(page, 'PageDown', 'PageDown', 'PageUp', 'End', 'PageUp', 'PageDown', 'PageDown')).toBe('V R V A E A A')
    const event = new KeyboardEvent('keydown', { key: 'PageDown', bubbles: true, cancelable: true })
    document.activeElement?.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true) // the page does not scroll away from it
  })
  it('goes a screen on by what shows under the head of the table, also at the first key', async () => {
    const { page } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA')
    window.innerHeight = 500
    page.all('[data-row]').forEach((one, at) => { one.getBoundingClientRect = () => new DOMRect(0, 300 + at * 100, 900, 100) })
    vi.spyOn(page.the('main thead', '') as HTMLElement, 'offsetHeight', 'get').mockReturnValue(150)
    const own = window.getComputedStyle.bind(window)
    vi.stubGlobal('getComputedStyle', (one: Element) => (one.matches('[data-row]') // as `style.css` has it for a row
      ? { scrollMarginTop: one.closest('table')?.style.getPropertyValue('--thead') || '0px', scrollMarginBottom: '0px' } : own(one)))
    page.all<HTMLElement>('[data-row] a.strong')[0]?.focus()
    expect(await went(page, 'PageDown')).toBe('X') // two more, not four
  })
  it('goes over a row that does not show', async () => {
    const { page } = await inRows('CBA')
    Object.assign(page.the('[data-row=B]', ''), { checkVisibility: () => false })
    expect(await went(page, 'ArrowDown')).toBe('A')
  })
  it('brings each row into sight, and its link where the list is scrolled sideways', async () => {
    const { page } = await inRows('CBA')
    const seen: unknown[] = []
    page.all('[data-row], [data-row] a.strong').forEach((one) => { one.scrollIntoView = (how) => { seen.push([one, how]) } })
    await page.press('ArrowDown')
    const least = { block: 'nearest', inline: 'nearest' }
    expect(seen).toEqual([[page.the('[data-row=B]', ''), least], [document.activeElement, least]])
  })
  it('leaves room for the head, however many lines that has', async () => {
    const resized = sizes()
    await inRows('CBA')
    resized('header', 97.4)
    expect(document.documentElement.style.getPropertyValue('--header')).toBe('98px') // `scroll-margin` in style.css
  })
  it('goes on from whatever has the focus in a row', async () => {
    const { page } = await inRows('CBA')
    const cell = document.createElement('button')
    page.all('[data-row=B] td')[0]?.append(cell)
    cell.focus()
    expect(await went(page, 'ArrowDown')).toBe('A')
  })
  it('takes no key that has Ctrl, Alt or Shift held, and none while a letter is composed', async () => {
    const { page } = await inRows('CBA')
    expect(await went(page, 'Ctrl+ArrowDown', 'Shift+ArrowDown', 'Shift+End', 'Ctrl+End')).toBe('C C C C')
    field(page).focus()
    for (const composing of [{ isComposing: true }, { keyCode: 229 }]) {
      const event = new KeyboardEvent('keydown', { key: 'ArrowDown', bubbles: true, cancelable: true, ...composing } as KeyboardEventInit)
      field(page).dispatchEvent(event)
      await settled()
      expect([at(), event.defaultPrevented]).toEqual(['Filter runs', false])
    }
  })
  it('leaves Home, End and the pages to a field, and Down to one that suggests something', async () => {
    const { page } = await inRows('CBA')
    field(page).focus()
    expect(await went(page, 'End', 'Home', 'PageDown', 'PageUp')).toBe('Filter runs Filter runs Filter runs Filter runs')
    field(page).setAttribute('aria-expanded', 'true')
    expect(await went(page, 'ArrowDown')).toBe('Filter runs')
    field(page).setAttribute('aria-expanded', 'false')
    expect(await went(page, 'ArrowDown')).toBe('C')
  })
  it('leaves the arrows to a field in a row', async () => {
    const { page } = await inRows('CBA')
    const inside = document.createElement('input')
    page.all('[data-row=B] td')[0]?.append(inside)
    inside.focus()
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(inside)
  })
  it('scrolls the page itself while no row has the focus', async () => {
    const { answers } = level('CBA')
    const page = await open('/l/acme/runs', answers)
    for (const key of ['ArrowDown', ' ', 'End']) {
      const event = new KeyboardEvent('keydown', { key, bubbles: true, cancelable: true })
      document.body.dispatchEvent(event)
      expect(event.defaultPrevented).toBe(false)
    }
    expect(page.all('[data-row]:focus-within')).toEqual([])
  })
  it('lets Space scroll where a row can’t be ticked', async () => {
    await inRows('CBA')
    const event = new KeyboardEvent('keydown', { key: ' ', bubbles: true, cancelable: true })
    document.activeElement?.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(false)
  })
})

describe('a list that is behind its filter', () => {
  it('is gone into once it is what was typed, which is asked for at once', async () => {
    const { page, has } = await inRows()
    has.after = 200
    await typed(page, 'cab')
    const asked = page.of('/runs').length
    await page.press('ArrowDown')
    expect([at(), page.of('/runs').length, page.of('/runs').at(-1)?.query.find]).toEqual(['Filter runs', asked + 1, 'cab'])
    expect([took({ key: 'Enter' }), location.pathname, field(page).value]).toEqual([true, '/l/acme/runs', 'cab']) // of a row that is not there yet
    await later(199)
    expect([ids(page), at()]).toEqual(['EDCBA', 'Filter runs'])
    await later(1)
    expect([ids(page), at()]).toEqual(['CBA', 'C'])
    await page.click(document.activeElement as HTMLElement)
    expect(location.pathname).toBe('/l/acme/runs/C')
  })
  it('is gone into as far as the arrow was pressed, and not when that was taken back', async () => {
    const { page, has } = await inRows()
    has.after = 200
    await typed(page, 'cab')
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown', 'ArrowUp')).toBe('Filter runs Filter runs Filter runs Filter runs')
    await later(200)
    expect(at()).toBe('B')
    await typed(page, 'ca')
    await went(page, 'ArrowDown', 'ArrowUp')
    await later(600)
    expect([ids(page), at()]).toEqual(['CA', 'Filter runs'])
  })
  it.each<[string, (page: ShownPage) => Promise<unknown>]>([
    ['types on', (page) => typed(page, 'cabd')], ['moves the caret', (page) => page.press('ArrowLeft')],
        ['goes elsewhere', async (page) => { page.the('main', '').focus() }],
  ])('leaves the focus to a reader who %s', async (_, does) => {
    const { page, has } = await inRows()
    has.after = 200
    await typed(page, 'cab')
    await page.press('ArrowDown')
    await does(page)
    const there = document.activeElement
    await later(1000)
    expect(ids(page)).toMatch(/^D?CBA$/)
    expect(document.activeElement).toBe(there)
  })
  it('is not gone into when it gets no answer, also after the next one', async () => {
    const { page, has } = await inRows()
    Object.assign(has, { after: 200, fails: true })
    await typed(page, 'cab')
    await page.press('ArrowDown')
    await later(300)
    expect([ids(page), at()]).toEqual(['EDCBA', 'Filter runs'])
    has.fails = false
    await later(20_000)
    expect([ids(page), at()]).toEqual(['CBA', 'Filter runs'])
  })
  it('is waited for after a press of another filter too', async () => {
    const { page, has } = await inRows()
    has.after = 200
    await page.click(page.the('label.check', 'Show child runs').querySelector('input') as HTMLElement)
    field(page).focus()
    await page.press('ArrowDown')
    expect([ids(page), at()]).toEqual(['EDCBA', 'Filter runs'])
    await later(200)
    expect([ids(page), at()]).toEqual(['BA', 'B'])
  })
})

describe('of a list that shows only some of its rows', () => {
  const said = () => document.getElementById(document.activeElement?.getAttribute('aria-describedby') ?? '')?.textContent?.trim()
  it('the last one says how many are not there, and no other', async () => {
    const { page } = await inRows('FEDCBA', 2)
    expect(said()).toBeUndefined()
    await page.press('End')
    expect(at()).toBe('E')
    expect(said()).toBe('2 of 6 shown')
    await page.press('Alt+M')
    expect([ids(page), at()]).toEqual(['FEDC', 'E']) // it goes on from where it was
    expect(await went(page, 'ArrowDown')).toBe('D')
    expect(said()).toBeUndefined()
    expect(await went(page, 'ArrowDown')).toBe('C')
    expect(said()).toBe('4 of 6 shown')
  })
  it('says those of its own side', async () => {
    const { page } = await inRows('FEDCBA', 2)
    await page.press('End')
    await page.press('Alt+J')
    await settled()
    const side = page.the('.beside-page', '')
    side.querySelector<HTMLElement>('input[type=search]')?.focus()
    await page.press('ArrowDown')
    await page.press('End')
    expect(side.contains(document.getElementById(document.activeElement?.getAttribute('aria-describedby') ?? ''))).toBe(true)
  })
})

describe('opening', () => {
  it('is Ctrl+Enter for a tab, and Alt+Enter for beside', async () => {
    const { page } = await inRows('CBA')
    await page.press('ArrowDown')
    await page.press('Ctrl+Enter')
    expect([location.pathname, shownTabs.value.length]).toEqual(['/l/acme/runs/B', 2])
    expect(document.activeElement?.id).toBe('main')
    await page.press('Alt+PageUp')
    expect([location.pathname, at()]).toEqual(['/l/acme/runs', 'B']) // the tab is where it was left
    await page.press('ArrowUp')
    await page.press('Alt+Enter')
    expect(location.pathname).toBe('/l/acme/runs')
    expect(beside.value).toEqual({ level: 'acme', place: '/l/acme/runs/C' })
    expect(document.activeElement?.matches('.beside-page')).toBe(true)
  })
  it('opens one, however long the key is held', async () => {
    const { page } = await inRows('CBA')
    expect([took({ key: 'Enter', ctrlKey: true, repeat: true }), took({ key: 'Enter', repeat: true })]).toEqual([true, true])
    await settled()
    expect([shownTabs.value.length, location.pathname]).toEqual([1, '/l/acme/runs'])
    expect(page.all('.beside-page')).toEqual([])
  })
  it('is of the link that has the focus, when a row has several', async () => {
    const { page } = await inRows('CBA')
    const other = document.createElement('a')
    other.href = '/l/acme/runtimes'
    page.all('[data-row=C] td').at(-1)?.append(other)
    other.focus()
    await page.press('Alt+Enter')
    expect(beside.value).toEqual({ level: 'acme', place: '/l/acme/runtimes' })
  })
})

describe('a list that changes under its reader', () => {
  it('keeps the focus where it is, and scrolls nothing, as a new row comes', async () => {
    const { page, has } = await inRows('CBA')
    await page.press('ArrowDown')
    window.scrollTo(0, 340)
    has.runs = [...'EDCBA']
    await later(6000)
    expect([ids(page), at(), window.scrollY]).toEqual(['EDCBA', 'B', 340])
    expect(document.activeElement?.isConnected).toBe(true)
  })
  it('keeps it in a row that goes to another place', async () => {
    const { page, has } = await inRows('EDCBA')
    const row = page.the('[data-row=E]', '')
    has.runs = [...'DCBAE'] // none has another id, or another place, but this one
    const put = Element.prototype.insertBefore
    Element.prototype.insertBefore = function insertBefore<T extends Node>(this: Element, node: T, before: Node | null): T {
      if (node === (row as Node)) (document.activeElement as HTMLElement).blur() // as in a browser
      return put.call(this, node, before) as T
    }
    await later(6000)
    Element.prototype.insertBefore = put
    expect([ids(page), at(), page.the('[data-row=E]', '') === row]).toEqual(['DCBAE', 'E', true])
  })
  it.each([['the next one', 'C', 'EDBA', 'B'], ['the one before, of the last', 'A', 'EDC', 'C'], ['the next that is still there', 'D', 'EA', 'A']])('goes to %s when the row is gone', async (_, from, now, to) => {
    const { page, has } = await inRows('EDCBA')
    while (at() !== from) await page.press('ArrowDown')
    has.runs = [...now]
    await later(6000)
    expect(at()).toBe(to)
    expect(document.activeElement?.matches('a.strong')).toBe(true)
  })
  it('stays where it is on the screen as rows come and go above it', async () => {
    const { page, has } = await inRows('MLKJIHGFEDCBA')
    window.innerHeight = 400
    const scroller = document.scrollingElement as HTMLElement
    const lay = (of: HTMLElement[]) => { for (const one of of) one.getBoundingClientRect = () => new DOMRect(0, 200 + page.all('[data-row]').indexOf(one) * 50 - scroller.scrollTop, 900, 50) }
    const onScreen = () => document.activeElement?.closest('tr')?.getBoundingClientRect().top
    const next = async (...runs: string[]) => {
      has.runs = runs
      const append = Element.prototype.insertBefore
      Element.prototype.insertBefore = function insertBefore<T extends Node>(this: Element, node: T, before: Node | null): T {
        if (node instanceof HTMLElement && node.matches('[data-row]')) lay([node])
        return append.call(this, node, before) as T
      }
      await later(6000)
      Element.prototype.insertBefore = append
    }
    lay(page.all('[data-row]'))
    for (let n = 0; n < 6; n += 1) await page.press('ArrowDown')
    scroller.scrollTop = 300
    window.dispatchEvent(new Event('scroll'))
    expect([at(), onScreen()]).toEqual(['G', 200])
    await next(...'PONMLKJIHGFEDCBA')
    expect([at(), onScreen(), scroller.scrollTop]).toEqual(['G', 200, 450])
    await next(...'PONGFEDCBA')
    expect([at(), onScreen(), scroller.scrollTop]).toEqual(['G', 200, 150])
    scroller.scrollTop = 0 // at its start a page stays there: the new one is what shows
    await next(...'QPONGFEDCBA')
    expect([at(), scroller.scrollTop]).toEqual(['G', 0])
  })
  it('scrolls nothing for a page that has another width since', async () => {
    const resized = sizes()
    const { page, has } = await inRows('EDCBA')
    const scroller = document.scrollingElement as HTMLElement
    const lay = (from: number) => page.all('[data-row]').forEach((one, n) => { one.getBoundingClientRect = () => new DOMRect(0, from + n * 50 - scroller.scrollTop, 900, 50) })
    window.innerHeight = 800
    lay(200)
    await page.press('ArrowDown')
    scroller.scrollTop = 100
    lay(260) // its head takes another line
    resized('.page', 0)
    has.runs = [...'EDCB'] // below it
    await later(6000)
    expect([at(), scroller.scrollTop]).toEqual(['D', 100])
  })
  it.each([['no row is left', ''], ['none is left that stood beside it', 'ZY']])('goes to the filter when %s', async (_, now) => {
    const { page, has } = await inRows('CBA')
    has.runs = [...now]
    await later(6000)
    expect([ids(page), at()]).toEqual([now, 'Filter runs'])
  })
  it('takes no Enter and no Space for a moment after the focus went to another row by itself', async () => {
    const { page, has } = await inRows('CBA')
    has.runs = [...'BA']
    await later(5000)
    expect(at()).toBe('B')
    expect([took({ key: 'Enter' }), took({ key: ' ' }), took({ key: 'Enter', ctrlKey: true })]).toEqual([true, true, true])
    await settled()
    expect(shownTabs.value).toHaveLength(1)
    expect(await went(page, 'End')).toBe('A') // who walks has seen it
    expect(took({ key: 'Enter' })).toBe(false)
  })
  it.each([['ArrowDown', 'the next one', 'C', 'DBA', 'B', 'A'], ['ArrowUp', 'the one before', 'A', 'DCB', 'B', 'C']])('takes %s at once for the step to %s that it took by itself', async (key, _, from, now, to, then) => {
    const { page, has } = await inRows('DCBA')
    while (at() !== from) await page.press('ArrowDown')
    has.runs = [...now]
    await later(5000)
    expect(at()).toBe(to)
    expect([await went(page, key), took({ key: 'Enter' })]).toEqual([to, false]) // it is there, and was looked at
    expect(await went(page, key)).toBe(then)
  })
  it('takes the other arrow for a step, and either once the moment is over', async () => {
    const { page, has } = await inRows('EDCBA')
    await went(page, 'ArrowDown', 'ArrowDown')
    has.runs = [...'EDBA']
    await later(5000)
    expect([at(), await went(page, 'ArrowUp'), await went(page, 'ArrowDown'), took({ key: 'Enter' })]).toEqual(['B', 'D', 'B', false])
    await went(page, 'ArrowUp')
    has.runs = [...'EBA']
    await later(5600)
    expect([at(), await went(page, 'ArrowDown')]).toEqual(['B', 'A'])
  })
  it('has the row again when the list was away for a while, unless its reader went on', async () => {
    const { page, has } = await inRows('CBA')
    await page.press('ArrowDown')
    has.runs = []
    await later(6000)
    expect(at()).toBe('Filter runs')
    has.runs = [...'DCBA']
    await later(6000)
    expect(at()).toBe('B')
    has.runs = []
    await later(6000)
    await page.press('x', field(page))
    has.runs = [...'CBA']
    await later(6000)
    expect([ids(page), at()]).toEqual(['CBA', 'Filter runs'])
  })
  it('gives nothing the focus that a reader took away himself', async () => {
    const { page, has } = await inRows('CBA')
    ;(document.activeElement as HTMLElement).blur()
    await later(10)
    has.runs = [...'BA']
    await later(6000)
    expect(document.activeElement).toBe(document.body)
    expect(ids(page)).toBe('BA')
  })
})

it('hears no key and no focus of a side that is closed', async () => {
  const heard = new Map<string, number>()
  const count = (kind: string, by: number) => heard.set(kind, (heard.get(kind) ?? 0) + by)
  const [add, remove] = [document.addEventListener.bind(document), document.removeEventListener.bind(document)]
  const { page } = await inRows('CBA')
  document.addEventListener = (kind: string, ...how: [never, never]) => { count(kind, 1); add(kind, ...how) }
  document.removeEventListener = (kind: string, ...how: [never, never]) => { count(kind, -1); remove(kind, ...how) }
  await page.press('Alt+J')
  await settled()
  expect([...heard].filter(([, many]) => many > 0).map(([kind]) => kind)).toEqual(expect.arrayContaining(['keydown', 'focusin', 'focusout', 'input', 'pointerdown']))
  await page.press('Alt+J')
  await settled()
  expect([...heard].filter(([, many]) => many > 0)).toEqual([])
  Object.assign(document, { addEventListener: add, removeEventListener: remove })
})

describe('back', () => {
  /** Open the run `id` with Enter, which a browser makes a click of. */
  async function openRow(page: ShownPage, id: string) {
    while (at() !== id) await page.press('ArrowDown')
    await page.click(document.activeElement as HTMLElement)
    expect(location.pathname).toBe(`/l/acme/runs/${id}`)
  }
  it.each([
    ['has the row that was opened', 'EDCBA', 'C'], ['has it under new ones', 'JIHGFEDCBA', 'C'], ['has the next one, when it is gone', 'EDBA', 'B'],
    ['has the one before, when no later one is there', 'ED', 'D'],
  ])('%s', async (_, now, to) => {
    const { page, has } = await inRows('EDCBA')
    await openRow(page, 'C')
    has.runs = [...now]
    await page.press('Alt+ArrowLeft')
    await later(6000)
    expect([location.pathname, ids(page), at()]).toEqual(['/l/acme/runs', now, to])
    expect(document.activeElement?.matches('a.strong')).toBe(true)
  })
  const NEW = Array.from({ length: 55 }, (_, n) => `Z${String(99 - n)}`)
  it('has it when so many came that the first page has none of them, and asks for no more than it takes', async () => {
    const { page, has } = await inRows('EDCBA')
    await openRow(page, 'C')
    has.runs = [...NEW, ...'EDCBA']
    const seen: Element[] = []
    HTMLElement.prototype.scrollIntoView = function scrollIntoView() { seen.push(this) }
    await page.press('Alt+ArrowLeft')
    expect([page.all('[data-row]').length, at()]).toEqual([60, 'C'])
    expect(page.of('/runs').map(({ query }) => query.before).filter(Boolean)).toEqual(['Z50'])
    expect(seen.at(-1)).toBe(document.activeElement) // it is where the reader looks
    Reflect.deleteProperty(HTMLElement.prototype, 'scrollIntoView')
  })
  it('is in the filter when the row is further down than anybody walks, and says so', async () => {
    const { page, has } = await inRows('EDCBA', 250)
    await openRow(page, 'C')
    has.runs = [...Array.from({ length: 501 }, (_, n) => `Z${String(999 - n)}`), ...'EDCBA']
    await page.press('Alt+ArrowLeft')
    expect([page.all('[data-row]').length, at()]).toEqual([500, 'Filter runs'])
    expect(page.the('.notice', '').textContent).toContain('The row you were at is not among the first 500. The filter finds it.')
    await page.click(page.the('.notice button', 'Hide'))
    has.runs = ['ZZ', ...has.runs]
    await later(6000)
    expect([page.all('[data-row]')[0]?.dataset.row, page.all('.notice')]).toEqual(['ZZ', []]) // it is said once
    await page.press('ArrowDown')
    expect(at()).toBe('ZZ')
  }, 20_000) // many rows
  it('looks for it no longer once the reader does something else, nor for one that a filter leaves out', async () => {
    const { page, has } = await inRows('EDCBA')
    await openRow(page, 'C')
    has.runs = [...NEW, ...'EDCBA']
    has.after = 50
    await page.press('Alt+ArrowLeft')
    await later(50)
    expect([page.all('[data-row]').length, at()]).toEqual([50, 'Filter runs'])
    await page.press('ArrowRight')
    await later(1000)
    expect([page.all('[data-row]').length, at()]).toEqual([60, 'Filter runs'])
    close()

    const { page: again, has: more } = await inRows('ZYXWVUTSRQPONMLKJIHGFEDCBA', 1)
    more.after = 50
    await again.press('Alt+K') // the other filter's key: the focus stays in the row
    await later(1000)
    expect([ids(again), at()]).toEqual(['B', 'Filter runs']) // and A, for who asks for it
    expect(again.of('/runs').filter(({ query }) => query.before)).toEqual([])
  })
  it('has it after the rows that were asked for', async () => {
    const { page } = await inRows('FEDCBA', 2)
    await page.press('Alt+M')
    await openRow(page, 'C')
    await page.press('Alt+ArrowLeft')
    expect([ids(page), at()]).toEqual(['FEDC', 'C'])
  })
  it('goes on from there', async () => {
    const { page } = await inRows('EDCBA')
    await openRow(page, 'C')
    await page.press('Alt+ArrowLeft')
    expect(await went(page, 'ArrowDown', 'ArrowUp', 'ArrowUp')).toBe('B C D')
  })
  it('has it beside too, and each side its own', async () => {
    const { page } = await inRows('EDCBA')
    await page.press('Alt+J') // the same page beside this one
    await settled()
    const side = page.the('.beside-page', '')
    side.querySelector<HTMLElement>('input[type=search]')?.focus()
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown')).toBe('E D C')
    expect(side.contains(document.activeElement)).toBe(true)
    await page.click(document.activeElement as HTMLElement)
    expect(side.querySelector('h1')?.textContent).toBe('db.query')
    await page.press('Alt+ArrowLeft', side)
    expect([side.contains(document.activeElement), at()]).toEqual([true, 'C'])
    await page.press('Alt+V')
    expect([side.contains(document.activeElement), at()]).toEqual([false, 'E'])
    await page.press('Alt+V')
    expect([side.contains(document.activeElement), at()]).toEqual([true, 'C'])
  })
  it('has the row of a list beside that a page was opened from there', async () => {
    const { page } = await inRows('EDCBA')
    await page.press('Alt+J')
    await settled()
    const side = page.the('.beside-page', '')
    side.querySelector<HTMLElement>('input[type=search]')?.focus()
    expect(await went(page, 'ArrowDown', 'ArrowDown', 'ArrowDown')).toBe('E D C')
    await page.press('Alt+Enter')
    await settled()
    expect([side.querySelector('h1')?.textContent, document.activeElement]).toEqual(['db.query', side])
    await page.press('Alt+ArrowLeft', side)
    expect([side.contains(document.activeElement), at()]).toEqual([true, 'C'])
  })
  it('has the row that each side was left at last, and none of a page that is there no more', async () => {
    const { page, has } = await inRows('EDCBA')
    await page.press('Alt+Enter') // E
    const side = page.the('.beside-page', '')
    await page.press('Alt+V')
    expect(await went(page, 'ArrowDown', 'ArrowDown')).toBe('D C')
    side.focus() // by the mouse
    await page.press('Alt+V')
    expect(at()).toBe('C')
    side.focus()
    has.runs = [...'EDBA']
    await later(6000)
    await page.press('Alt+V')
    expect(at()).toBe('B') // the one next to it, which takes no Enter yet
    expect(took({ key: 'Enter' })).toBe(true)
    field(page).focus() // it was left at no row
    side.focus()
    await page.press('Alt+V')
    expect(document.activeElement?.id).toBe('main')

    await went(page, 'Tab')
    page.all('main [data-row=B] a')[0]?.focus()
    side.focus()
    page.answers['/api/levels/acme/artifacts'] = { ...REAL.artifacts, artifacts: [{ ...REAL.artifacts.artifacts[0], id: 'B' }] } // known by the same name
    await page.click(page.the('nav a', 'Artifacts'))
    await settled()
    expect(page.all('main [data-row=B]')).toHaveLength(1)
    const shut = page.button('Close this side')
    shut.focus()
    await page.click(shut)
    expect([location.pathname, document.activeElement?.id]).toEqual(['/l/acme/artifacts', 'main'])
  })
  it('has nothing of a list on the page that one of its rows opened', async () => {
    const page = await open('/global/runs', level('CBA').answers)
    page.the('[data-row=acme]', '').focus()
    await page.click(document.activeElement as HTMLElement)
    await settled()
    expect([location.pathname, ids(page), document.activeElement?.id]).toEqual(['/l/acme/runs', 'CBA', 'main'])
  })
  it('has it on no link that the page was left by some other time', async () => {
    const { page } = await inRows('EDCBA')
    await openRow(page, 'C')
    await page.press('Alt+ArrowLeft')
    expect(at()).toBe('C')
    const link = page.the('nav a', 'Artifacts')
    link.focus()
    await page.click(link)
    page.the('main', '').focus()
    await page.press('Alt+ArrowLeft')
    expect([location.pathname, document.activeElement?.id]).toEqual(['/l/acme/runs', 'main'])
  })
  it('has the row that a page beside was opened from, when that closes', async () => {
    const { page } = await inRows('EDCBA')
    await page.press('ArrowDown')
    await page.press('Alt+Enter')
    expect(document.activeElement?.matches('.beside-page')).toBe(true)
    await page.press('Alt+J')
    expect([page.all('.beside-page').length, at()]).toEqual([0, 'D'])
    await page.press('Alt+Enter')
    const close = page.button('Close this side')
    close.focus()
    await page.click(close)
    expect([page.all('.beside-page').length, at()]).toEqual([0, 'D'])
  })
  it('keeps nothing of it in the browser', async () => {
    const { page } = await inRows('EDCBA')
    await openRow(page, 'C')
    expect([JSON.stringify(window.history.state).includes('EDCBA'), window.localStorage.length, window.sessionStorage.length]).toEqual([false, 0, 0])
  })
})
