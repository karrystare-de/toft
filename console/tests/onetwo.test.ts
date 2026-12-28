// Two pages in a window that has room for one, under 1,000 px: the second opens in a tab, and of two that
// were open beside each other one shows at a time.
import { afterEach, describe, expect, it } from 'vitest'
import { shownTabs } from '../src/tabs'
import { close, counts, later, open, row, settled, type ShownPage } from './page'
import { widen } from './width'

afterEach(close)
const ANSWERS = { '/api/levels/acme/runs': { runs: ['A', 'B'].map((id) => row(id)), more: false }, '/api/levels/acme/runs/counts': counts(2) }
const side = (page: ShownPage) => page.all('.beside-page')[0]
const isInert = (one?: Element) => one?.hasAttribute('inert') ?? null
const SAYS = 'Two pages do not fit beside each other here.'

describe('a page beside, asked for in a narrow window', () => {
  it('opens in a tab, which says why, and has the focus', async () => {
    widen(999)
    const page = await open('/l/acme/runs', ANSWERS)
    page.the('input[type=search]', 'Filter runs').focus()
    await page.press('ArrowDown')
    await page.press('Alt+Enter')
    await later(20)
    expect([page.all('.beside-page').length, shownTabs.value.length, location.pathname]).toEqual([0, 2, '/l/acme/runs/A'])
    expect(page.the('.notice', '').textContent).toContain(SAYS)
    expect(page.the('.notice', '').textContent).toContain('it opens in a tab')
    expect(page.the('main', '').contains(document.activeElement)).toBe(true)
  })
  it('is this page in a tab too, by the button and its key', async () => {
    widen(700)
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Alt+J', document.body)
    await later(20)
    expect([page.all('.beside-page').length, shownTabs.value.length, location.pathname]).toEqual([0, 2, '/l/acme/runs'])
  })
  it('stays beside where the window has 1,000 px', async () => {
    widen(1000)
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Alt+J', document.body)
    await later(20)
    expect([page.all('.beside-page').length, shownTabs.value.length, page.all('.notice').length]).toEqual([1, 1, 0])
  })
})

describe('two pages beside each other, in a window that gets narrow', () => {
  async function pair(): Promise<ShownPage> {
    widen(1400)
    const page = await open('/l/acme/runs', ANSWERS)
    await page.press('Alt+J', document.body)
    await later(20)
    return page
  }
  const shown = (page: ShownPage) => [isInert(page.the('main', '')), isInert(side(page))]
  it('show the one with the focus, and both again with the room', async () => {
    const page = await pair()
    expect([shown(page), side(page)?.contains(document.activeElement)]).toEqual([[false, false], true])
    widen(900)
    await settled()
    expect(shown(page)).toEqual([true, false])
    widen(1400)
    await settled()
    expect(shown(page)).toEqual([false, false])
    page.the('main', '').focus()
    widen(900)
    await settled()
    expect(shown(page)).toEqual([false, true])
  })
  it('change places on Alt+V, with the focus and the keys', async () => {
    const page = await pair()
    widen(900)
    await settled()
    await page.press('Alt+V')
    await later(20)
    expect([shown(page), page.the('main', '').contains(document.activeElement)]).toEqual([[false, true], true])
    await page.press('Alt+V')
    await later(20)
    expect([shown(page), side(page)?.contains(document.activeElement)]).toEqual([[true, false], true])
    ;(document.activeElement as HTMLElement).blur() // the header or nothing has it: the page that shows has the keys
    await page.press('Alt+Q', document.body)
    expect(side(page)?.contains(document.activeElement)).toBe(true)
  })
  it('have the link that skips the menu lead to the one that shows', async () => {
    const page = await pair()
    widen(900)
    await settled()
    page.link('Skip to the page').focus()
    await page.click(page.link('Skip to the page'))
    expect(document.activeElement).toBe(side(page))
    await page.press('Alt+V')
    await later(20)
    page.link('Skip to the page').focus()
    await page.click(page.link('Skip to the page'))
    expect(document.activeElement).toBe(page.the('main', ''))
  })
  it('show what the menu opened, not what lies over it', async () => {
    const page = await pair()
    widen(900)
    await settled()
    await page.press('Ctrl+\\')
    await page.click(page.the('[role=dialog] a', 'Artifacts'))
    await later(20)
    expect([location.pathname, shown(page)]).toEqual(['/l/acme/artifacts', [false, true]])
    expect(page.the('main', '').contains(document.activeElement)).toBe(true)
  })
})
