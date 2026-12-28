// The filters of a page that has no room for a column of them: behind one button (`PageFilters.vue`). How
// wide it is is made up here; that they fit was looked at in Edge.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { nextTick } from 'vue'
import { REAL } from './answers'
import { type Answers, close, counts, later, open, row, type ShownPage } from './page'
import { giveRoom } from './width'

afterEach(close)
const RUNS = '/api/levels/acme/runs'
const COUNTS = { counts: [...counts(3).counts, { filter: 'status', value: 'failed', runs: 1 }, { filter: 'status', value: 'succeeded', runs: 2 }], warnings: [] }
const ANSWERS: Answers = { [RUNS]: { runs: [row('A', { environment: null, runs_in: 'main' }), row('B', { environment: 'dev' })], more: false }, [`${RUNS}/counts`]: COUNTS }
const button = (page: ShownPage) => page.the('main button', 'Filters')
const panel = (page: ShownPage) => page.the('main .filters-panel', '')
const isOpen = (page: ShownPage) => panel(page).style.display !== 'none'
const said = (one: Element) => (one.textContent ?? '').replace(/\s+/g, ' ').trim()
const query = () => new URLSearchParams(location.search).toString()
async function narrow(address = '/l/acme/runs', answers = ANSWERS): Promise<ShownPage> {
  giveRoom(999)
  return open(address, answers)
}

const COLUMN = 'main aside[aria-label=Filters]'
/** The page with so much room, and what gives it another width. */
async function resizable(width: number): Promise<[page: ShownPage, sized: (width: number) => void]> {
  const told: (() => void)[] = []
  const own = globalThis.ResizeObserver
  vi.stubGlobal('ResizeObserver', class {
    readonly tell: () => void
    constructor(tell: () => void) { this.tell = tell }
    observe(box: Element): void { if (box.matches('main')) told.push(() => { this.tell() }) }
    disconnect(): void { return undefined }
    unobserve(): void { return undefined }
  })
  giveRoom(width)
  const page = await open('/l/acme/runs', ANSWERS)
  vi.stubGlobal('ResizeObserver', own)
  return [page, (now) => {
    giveRoom(now)
    told.forEach((tell) => { tell() })
  }]
}

describe('the filters of a page', () => {
  it('stand beside its list while it has 1,000 px, and else behind one button beside its field', async () => {
    giveRoom(1000)
    const wide = await open('/l/acme/runs', ANSWERS)
    expect(wide.all('main aside[aria-label=Filters]')).toHaveLength(1)
    expect(wide.all('main button').filter((one) => said(one).startsWith('Filters'))).toEqual([])
    await wide.press('Alt+F', document.body)
    expect(document.activeElement).toBe(document.body)
    close()
    const page = await narrow()
    expect(page.all('main aside[aria-label=Filters]')).toEqual([])
    expect(button(page).closest('.row')?.contains(page.the('input[type=search]', 'Filter runs'))).toBe(true)
    expect([said(button(page)), button(page).getAttribute('aria-expanded'), isOpen(page)]).toEqual(['Filters AltF', 'false', false])
  })
  it('go behind it a frame after the page was measured: at once is a fault of the page to a browser', async () => {
    const [page, sized] = await resizable(1000)
    sized(999)
    await nextTick()
    expect(page.all(COLUMN)).toHaveLength(1)
    await later(20)
    expect([page.all(COLUMN).length, isOpen(page)]).toEqual([0, false])
  })
  it('give the focus on as they go behind it, and back to the same one in the column', async () => {
    const [page, sized] = await resizable(1000)
    page.the(`${COLUMN} label`, 'failed').querySelector('input')?.focus()
    sized(999)
    await later(20)
    expect([isOpen(page), document.activeElement]).toEqual([false, button(page)])
    await page.press('Alt+F')
    await page.press('Alt+L') // at one further down
    const [had, name] = [document.activeElement as HTMLInputElement, () => document.activeElement?.closest('[role=radiogroup]')?.getAttribute('aria-label')]
    expect([had.closest('.filters-panel') === panel(page), name()]).toEqual([true, 'Module'])
    sized(1000)
    await later(20)
    expect([page.the(COLUMN, '').contains(document.activeElement), name(), (document.activeElement as HTMLInputElement).value]).toEqual([true, 'Module', had.value])
    sized(999)
    await later(20)
    expect([isOpen(page), document.activeElement]).toEqual([false, button(page)]) // it does not open by itself
    sized(1000)
    await later(20)
    expect([page.the(COLUMN, '').contains(document.activeElement), name()]).toEqual([true, 'Status'])
    page.the('main', '').focus()
    sized(999)
    await later(20)
    expect(document.activeElement).toBe(page.the('main', ''))
  })
  it('stay open under the sheet of keys, which gives the focus back to them', async () => {
    const page = await narrow()
    await page.click(button(page))
    const had = document.activeElement
    await page.press('F1')
    expect(page.the('dialog', '').contains(document.activeElement)).toBe(true)
    await page.press('Escape')
    await later(20)
    expect([isOpen(page), document.activeElement === had]).toEqual([true, true])
  })
  it('open on it, or on its key, at what is picked, with the dates among them', async () => {
    const page = await narrow('/l/acme/runs?status=failed&started=7d')
    expect(said(button(page))).toBe('Filters 2 onAltF')
    await page.press('Alt+F', document.body)
    expect([isOpen(page), button(page).getAttribute('aria-expanded')]).toEqual([true, 'true'])
    expect(document.activeElement?.closest('label')?.textContent).toContain('failed')
    expect([...panel(page).querySelectorAll('[role=radiogroup]')].map((one) => one.getAttribute('aria-label'))).toEqual(['Status', 'Runs in', 'Module', 'Environment', 'Started from', 'Started'])
    expect(page.all('main [aria-label=Started]')).toHaveLength(1)
  })
  it('stay open while one after the other is picked, and Esc closes them and goes back to the button', async () => {
    const page = await narrow()
    await page.click(button(page))
    await page.click(page.the('.filters-panel label', 'failed'))
    await later(5)
    expect([query(), isOpen(page), said(button(page))]).toEqual(['status=failed', true, 'Filters 1 onAltF'])
    await page.press('Escape')
    expect([isOpen(page), document.activeElement]).toEqual([false, button(page)])
    expect(query()).toBe('status=failed')
  })
  it('open at one of them on that one’s own key, whether they are closed or not', async () => {
    const page = await narrow()
    await page.press('Alt+L', document.body)
    expect([isOpen(page), document.activeElement?.closest('[role=radiogroup]')?.getAttribute('aria-label')]).toEqual([true, 'Module'])
    await page.press('Alt+W')
    expect(document.activeElement?.closest('[role=radiogroup]')?.getAttribute('aria-label')).toBe('Started')
  })
  it('open at boxes to tick on their key, too', async () => {
    const page = await narrow('/l/acme/graph', { '/api/levels/acme/graph': REAL.graph.level })
    expect(isOpen(page)).toBe(false)
    await page.press('Alt+K', document.body)
    expect([isOpen(page), document.activeElement?.closest('[role=group]')?.getAttribute('aria-label')]).toEqual([true, 'Kind'])
  })
  it('close as the focus goes elsewhere, and not at a press between two of them', async () => {
    const page = await narrow()
    await page.click(button(page))
    panel(page).focus()
    expect(isOpen(page)).toBe(true)
    page.the('input[type=search]', 'Filter runs').focus()
    await later(5)
    expect([isOpen(page), document.activeElement?.getAttribute('aria-label')]).toEqual([false, 'Filter runs'])
  })
  it.each(['artifacts', 'knowledge', 'library', 'graph', 'search?q=sync'])('are behind that button on %s too, with the key of each', async (path) => {
    const page = await narrow(`/l/acme/${path}`, {})
    if (path.startsWith('search')) { page.the('input[type=search]', 'Search everything').focus(); await page.fill('Search everything', 'sync'); await later(1000) }
    await page.press('Alt+F', document.body)
    expect([isOpen(page), panel(page).contains(document.activeElement)]).toEqual([true, true])
  })
})

it('the environment of a run is said beside where it ran too, for a table with no room for both', async () => {
  const page = await narrow()
  expect(page.all('tbody tr').map((line) => said(line.children[4] as Element))).toEqual(['main', 'runtime spark, dev'])
})
