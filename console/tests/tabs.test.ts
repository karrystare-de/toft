// Pages in tabs, and two of them side by side ("Console QoL").
import { afterEach, describe, expect, it } from 'vitest'
import { artifactOf, REAL } from './answers'
import { type Answers, close, later, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
// the other end of its links is a notebook here, and what took its place too: that opens on its artifact page, as it has no other
const linked = { ...artifactOf('linked'), links: artifactOf('linked').links.map((link) => (link.name === 'old' ? { ...link, end_type: 'notebook' } : link)) }
const superseded = { ...artifactOf('superseded'), superseded_by: { ...REAL.artifact.superseded.superseded_by, id: linked.artifact.id, name: 'sales', type: 'notebook', status: 'active', kind: null } }
const [SALES, OLD] = [linked.artifact.id, superseded.artifact.id]
const ANSWERS: Answers = {
  [`${LEVEL}/views`]: { views: [], pins: [], recent: [{ id: OLD, name: 'old', type: 'notebook', status: 'superseded', kind: null, at: '' }] },
  [`${LEVEL}/artifacts`]: REAL.artifacts, [`${LEVEL}/artifacts/words`]: REAL.words,
  [`${LEVEL}/artifacts/${SALES}`]: linked, [`${LEVEL}/artifacts/${OLD}`]: superseded,
}
type Page = Awaited<ReturnType<typeof open>>
const tabs = (page: Page) => page.all('.open-tab-name').map((e) => e.textContent)
const on = (page: Page) => page.all('.open-tab.on').map((e) => e.querySelector('.open-tab-name')?.textContent)
const at = () => location.pathname

describe('tabs', () => {
  it('open from the palette, show once there are two, and are named by their page', async () => {
    const page = await open(`/l/acme/artifacts/${SALES}`, ANSWERS)
    expect(tabs(page)).toEqual([])
    await page.press('Ctrl+K')
    await page.press('Ctrl+Enter')
    expect(tabs(page)).toEqual(['sales', 'old'])
    expect(on(page)).toEqual(['old'])
    expect(at()).toBe(`/l/acme/artifacts/${OLD}`)
    await page.press('Alt+PageUp')
    expect([at(), on(page)]).toEqual([`/l/acme/artifacts/${SALES}`, ['sales']])
    await page.press('Alt+PageUp') // around the end
    expect(on(page)).toEqual(['old'])
    await page.press('Alt+End')
    expect([tabs(page), at()]).toEqual([[], `/l/acme/artifacts/${SALES}`])
  })
  it('the one after a tab that is closed opens, and for the last one the one before', async () => {
    const page = await open('/l/acme/artifacts', ANSWERS)
    await page.press('Alt+A')
    await page.click(page.the('nav a', 'Runs and jobs'))
    await page.press('Alt+A')
    await page.click(page.the('nav a', 'Vault'))
    expect(tabs(page)).toEqual(['Artifacts', 'Runs and jobs', 'Vault'])
    await page.press('Alt+PageUp')
    expect(on(page)).toEqual(['Runs and jobs'])
    await page.press('Alt+End')
    expect([tabs(page), on(page)]).toEqual([['Artifacts', 'Vault'], ['Vault']])
    await page.press('Alt+End')
    expect([tabs(page), at()]).toEqual([[], '/l/acme/artifacts'])
  })
  it('a page that is gone back to shows at once what it held', async () => {
    const page = await open('/l/acme/artifacts', ANSWERS)
    await page.press('Alt+A')
    expect(tabs(page)).toHaveLength(2)
    await page.click(page.link('old'))
    page.answers[`${LEVEL}/artifacts`] = () => new Promise(() => undefined) // no answer comes
    await page.press('Alt+PageUp')
    expect(page.all('.artifacts tbody tr')).toHaveLength(REAL.artifacts.artifacts.length)
  })
  it('the browser’s back goes to the tab the page was in', async () => {
    const page = await open(`/l/acme/artifacts/${SALES}`, ANSWERS)
    await page.press('Alt+A')
    await page.click(page.the('.links:last-child .link a', 'old'))
    history.go(-2)
    await settled()
    expect([at(), tabs(page), page.all('.open-tab')[0]?.classList.contains('on')])
      .toEqual([`/l/acme/artifacts/${SALES}`, ['sales', 'old'], true])
  })
  it('of one level show nothing in another, and are there when it is back', async () => {
    const page = await open(`/l/acme/artifacts/${SALES}`, ANSWERS)
    await page.press('Alt+A')
    await page.press('Alt+3')
    expect(at()).toBe('/l/borealis/artifacts')
    expect(tabs(page)).toEqual([])
    expect(page.shown).not.toContain('sales')
    history.back()
    await settled()
    expect(tabs(page)).toHaveLength(2)
  })
  it('are in no storage of the browser', async () => {
    const page = await open(`/l/acme/artifacts/${SALES}`, ANSWERS)
    await page.press('Alt+A')
    await page.press('Alt+J')
    expect([localStorage.length, sessionStorage.length]).toEqual([0, 0])
    expect(JSON.stringify(history.state)).not.toContain('sales')
  })
})

describe('two pages side by side', () => {
  const side = (page: Page) => page.all('.beside-page')[0]
  async function both(): Promise<Page> {
    const page = await open(`/l/acme/artifacts/${SALES}`, ANSWERS)
    await page.press('Ctrl+K')
    await page.press('Alt+Enter')
    return page
  }
  it('open from the palette, each with its own page, and the address stays', async () => {
    const page = await both()
    expect(page.all('h1').map((e) => e.textContent)).toEqual(['sales', 'old'])
    expect(at()).toBe(`/l/acme/artifacts/${SALES}`)
    expect(document.activeElement).toBe(side(page))
    expect(document.title).toContain('sales')
  })
  it('have the same keys, and the one with the focus takes them', async () => {
    const page = await both()
    await page.press('Alt+L')
    expect(side(page)?.querySelectorAll('.form-row')).toHaveLength(1)
    expect(page.all('main .form-row')).toHaveLength(0)
    await page.press('Escape')
    await page.press('Alt+V') // the other side
    expect(document.activeElement?.id).toBe('main')
    await page.press('Alt+L')
    expect(page.all('main .form-row')).toHaveLength(1)
    expect(side(page)?.querySelectorAll('.form-row')).toHaveLength(0)
  })
  it('go their own way: a link on one side opens there, and its back too', async () => {
    const page = await both()
    const link = page.the('.beside-page dl a', 'sales')
    link.focus()
    await page.click(link)
    expect(side(page)?.querySelector('h1')?.textContent).toBe('sales')
    expect(side(page)?.contains(document.activeElement)).toBe(true) // so its keys are still those of this side
    expect(at()).toBe(`/l/acme/artifacts/${SALES}`)
    await page.press('Alt+ArrowLeft')
    expect(side(page)?.querySelector('h1')?.textContent).toBe('old')
    expect(document.activeElement).toBe(page.the('.beside-page dl a', 'sales'))
  })
  it('change sides, and close with their key', async () => {
    const page = await both()
    await page.click(page.button('Swap sides'))
    expect(page.all('h1').map((e) => e.textContent)).toEqual(['old', 'sales'])
    await page.press('Alt+J')
    expect(side(page)).toBeUndefined()
    expect(document.activeElement?.id).toBe('main')
  })
  it('the one beside goes when the level is left', async () => {
    const page = await both()
    await page.press('Alt+3')
    expect(side(page)).toBeUndefined()
    expect(page.all('a[href*="/acme/"]')).toEqual([])
  })
  it('one that fails breaks only itself', async () => {
    const page = await both()
    page.answers[`${LEVEL}/artifacts/${OLD}`] = refused(500, 'INTERNAL', 'it broke', 'Look.')
    await later(20_000)
    expect(side(page)?.textContent).toContain('INTERNAL')
    expect(page.the('main h1', '').textContent).toBe('sales')
    expect(page.all('main [role=alert]')).toEqual([])
  })
})
