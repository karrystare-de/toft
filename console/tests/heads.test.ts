// What stays under the header while a list scrolls (`heads.ts`). There is no layout here: the sizes are made
// up, and that it stays, in a table that scrolls sideways too, was looked at in Edge.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import css from '../src/style.css?raw'
import { markHeads } from '../src/heads'
import { close, counts, later, open, row, type ShownPage } from './page'
import { giveRoom } from './width'

const ANSWERS = { '/api/levels/acme/runs': { runs: ['A', 'B', 'C'].map((id) => row(id)), more: false }, '/api/levels/acme/runs/counts': counts(3) }
const filters = (page: ShownPage) => page.the('main [data-filters]', '')
const ofTable = (page: ShownPage) => (page.the('main table', '') as HTMLTableElement).style.getPropertyValue('--thead')

/** What has a place, by what finds it: its top, and how high it is. */
let places: [what: string, top: number, height: number, left?: number][] = []
let resized: (() => void)[] = []
beforeEach(() => {
  resized = []
  vi.stubGlobal('ResizeObserver', class {
    readonly tell: (entries: object[]) => void
    constructor(tell: (entries: object[]) => void) { this.tell = tell }
    observe(box: Element): void { if (box.matches('[data-filters]')) resized.push(() => this.tell([])) }
    disconnect(): void { return undefined }
    unobserve(): void { return undefined }
  })
  const found = (box: Element) => places.find(([what]) => box.matches(what))
  vi.spyOn(Element.prototype, 'getBoundingClientRect').mockImplementation(function (this: Element) {
    const [, top, height, left = 0] = found(this) ?? ['', 0, 0]
    return new DOMRect(left, top, 0, height)
  })
  vi.spyOn(HTMLElement.prototype, 'offsetHeight', 'get').mockImplementation(function (this: Element) { return found(this)?.[2] ?? 0 })
})
afterEach(() => { places = []; close(); vi.restoreAllMocks(); vi.unstubAllGlobals(); document.documentElement.removeAttribute('data-heads') })

describe('the row with the filter of a page', () => {
  it('stays, and says how high it is to what stands under it: again when it goes on in a second line', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    expect(filters(page).contains(page.the('input[type=search]', 'Filter runs'))).toBe(true)
    const list = filters(page).parentElement as HTMLElement
    expect(list.contains(page.the('main table', ''))).toBe(true)
    places = [['[data-filters]', 55, 47.6]]
    for (const now of resized) now()
    expect(list.style.getPropertyValue('--filters')).toBe('47px') // never past it: a row would show between the two
    places = [['[data-filters]', 55, 84]]
    for (const now of resized) now()
    expect(list.style.getPropertyValue('--filters')).toBe('84px')
  })
  it('is not the head of the page, though its filter stands in that', async () => {
    const page = await open('/l/acme/graph')
    expect(page.the('input[type=search]', 'Light up by name').closest('.row')).not.toBeNull()
    expect(page.all('[data-filters]')).toEqual([])
  })
  it('leads to where the list begins as its reader types, and not when it only gets the focus', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    const by = vi.spyOn(document.scrollingElement as Element, 'scrollBy').mockImplementation(() => undefined)
    places = [['[data-filters]', 55, 48], ['[data-filters] + *', -400, 5000]]
    const field = page.the('input[type=search]', 'Filter runs') as HTMLInputElement
    field.focus()
    await later(5)
    expect(by).not.toHaveBeenCalled()
    field.value = 'sync'
    field.dispatchEvent(new Event('input', { bubbles: true }))
    await later(5)
    expect(by.mock.calls).toEqual([[{ top: -503 }]])
    places = [['[data-filters]', 300, 48], ['[data-filters] + *', 360, 5000]] // it is in sight
    field.dispatchEvent(new Event('input', { bubbles: true }))
    await later(5)
    expect(by).toHaveBeenCalledTimes(1)
  })
  it('leaves the page where it is at a press only to look, or to tick, and what is picked begins it again', async () => {
    giveRoom(999)
    const page = await open('/l/acme/artifacts', ANSWERS)
    const [by, to] = [vi.spyOn(document.scrollingElement as Element, 'scrollBy').mockImplementation(() => undefined), vi.spyOn(window, 'scrollTo').mockImplementation(() => undefined)]
    places = [['[data-filters]', 55, 48], ['[data-filters] + *', -400, 5000]]
    await page.click(page.button('Columns'))
    await page.click(page.the('main button[aria-expanded]', 'Filters'))
    const box = filters(page).appendChild(document.createElement('input')) // as Select all is in the inbox
    box.type = 'checkbox'
    await page.click(box)
    await later(20)
    expect([by.mock.calls, to.mock.calls]).toEqual([[], []])
    await page.click(page.all('.filters-panel input:not(:checked)')[0] as HTMLElement)
    await later(20)
    expect(location.search).not.toBe('')
    expect([by.mock.calls, to.mock.calls]).toEqual([[], [[{ top: 0 }]]])
  })
})

it('what Tab goes to stops under the head of its table, though no row was walked to', async () => {
  const page = await open('/l/acme/runs', ANSWERS)
  places = [['thead', 100, 31]]
  await page.press('Shift+Tab', page.the('main', ''))
  expect(ofTable(page)).toBe('31px')
  places = [['thead', 100, 48]]
  await page.press('Tab')
  expect(ofTable(page)).toBe('48px')
})
it('a row that is walked to stops under the head of its table, as high as that is', async () => {
  const page = await open('/l/acme/runs', ANSWERS)
  places = [['thead', 100, 31]]
  page.the('main input[type=search]', 'Filter runs').focus()
  await page.press('ArrowDown')
  expect(ofTable(page)).toBe('31px')
  places = [['thead', 100, 48]] // its names go on in a second line
  await page.press('ArrowDown')
  expect(ofTable(page)).toBe('48px')
})

describe('a head stays in a table that scrolls sideways', () => {
  const SIDEWAYS = '[style*="overflow-y: clip"], [style*="overflow-y:clip"]'
  const HEAD = '[style*="sticky"]'
  const marked = () => document.documentElement.hasAttribute('data-heads')
  it('where the browser has it stay: it is tried, and nothing is left of that', () => {
    const before = document.body.childElementCount
    places = [[SIDEWAYS, 70, 100], [HEAD, 100, 5, -10], ['body > div', 100, 20]]
    markHeads()
    expect(marked()).toBe(true)
    expect(document.body.childElementCount).toBe(before)
  })
  it('and not where it would lie in the rows, or not go sideways with them', () => {
    for (const [top, left] of [[70, -10], [100, 0]] as const) {
      places = [[HEAD, top, 5, left], ['body > div', 100, 20]]
      markHeads()
      expect(marked(), `${top}, ${left}`).toBe(false)
    }
  })
})

it('stays by one rule for every page: under what is over it, by its own height, on no paper and in no low window', () => {
  const [, block = ''] = /\n@media screen and \(min-height: 480px\) \{[^\n]*\n([\s\S]*?)\n\}\n/.exec(css) ?? []
  expect(block).toMatch(/\[data-filters\] \{ position: sticky; top: calc\(var\(--over\) - 1px\);[^}]*background: var\(--ground\);/)
  expect(block).toMatch(/:root\[data-heads\] [^{]*thead th\) \{ position: sticky; top: calc\(var\(--over\) \+ var\(--filters, 0px\) - 1px\);/)
  expect(css).toMatch(/\n:root\[data-heads\] \.scroll \{ overflow-y: clip; \}/) // else a browser cuts it off there too
  expect(css).toMatch(/\nmain \{ --over: var\(--header, 53px\);/)
  // a box that scrolls by itself has nothing over it
  expect(css).toMatch(/:is\(dialog, [^)]*\.runtime-packages[^)]*\) > \* \{ --over: 0px; --filters: 0px; \}/)
})
it('a card that is picked up on the board keeps the colour of its title', () => {
  expect(css).not.toMatch(/\n\.held \{/) // that word is another thing's on two other pages
})
