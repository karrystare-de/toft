// "All of them": everything that was opened lately in a level, by day, to find again, to pin and to forget
// (`src/screens/recent/RecentPage.vue`).
import { afterEach, describe, expect, it, vi } from 'vitest'
import { type Answers, close, later, level as aLevel, open as opened, refused, settled, type ShownPage, START } from './page'
import { kept, Level } from './pinned'

afterEach(close)
const AT = '/l/acme/recent'
const open = async (answers: Answers, at = AT): Promise<ShownPage> => {
  const page = await opened(at, answers)
  await vi.dynamicImportSettled()
  await later(5) // Vue takes no event of the very moment in which a page opened
  return page
}
const plain = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const notice = (page: ShownPage) => page.all('.notice').map(plain).join()
const rows = (page: ShownPage) => page.all('main .opened-line')
const names = (page: ShownPage) => page.all('main .opened-name').map(plain)
const row = (page: ShownPage, name: string) => rows(page).find((one) => plain(one).includes(name)) as HTMLElement
const pin = (page: ShownPage, name: string) => row(page, name).querySelector('button') as HTMLButtonElement
const chips = (page: ShownPage) => page.all('main [aria-label=Kind] button').map((one) => plain(one).replace('Enter', ''))
// the tests' clock stands on 2026-12-22
const TODAY = '2026-12-22T11:30:00+00:00'
const YESTERDAY = '2026-12-21T08:05:00+00:00'
const some = () => new Level({
  pins: [kept('queries', 'Queries')],
  recent: [
    kept('document:DOC1', 'Kế hoạch quý', { at: TODAY }), kept('runs?status=failed', 'Runs and jobs: Status failed', { at: TODAY }), kept('queries', 'Queries', { at: TODAY }),
    kept('query:Q1', 'sales_by_day', { at: YESTERDAY }), kept('document:DOC1', 'Kế hoạch quý', { at: YESTERDAY }), kept('runs/R1', 'dataset.write sales', { at: '2026-12-16T09:00:00+00:00' }),
  ],
})

describe('everything that was opened lately', () => {
  it('stands by day, each once a day, with its time, what it is, and whether it is pinned', async () => {
    const page = await open(some().answers)
    expect(page.all('main h1').map(plain)).toEqual(['Recent: all of them'])
    expect(page.the('main', '').textContent).toContain('The last 6 that were opened in acme, each once a day.')
    expect(page.all('main h2').map(plain)).toEqual(['Today 3', 'Yesterday 2', 'Wed 16 Dec 1'])
    expect(names(page)).toEqual(['Kế hoạch quý', 'Runs and jobs: Status failed', 'Queries', 'sales_by_day', 'Kế hoạch quý', 'dataset.write sales'])
    expect(plain(row(page, 'sales_by_day'))).toMatch(/^\d\d:\d\d sales_by_day query/)
    expect(rows(page).map((one) => one.querySelector('button')?.getAttribute('aria-label'))).toEqual(['Pin Kế hoạch quý', 'Pin Runs and jobs: Status failed', 'Take the pin of Queries off', 'Pin sales_by_day', 'Pin Kế hoạch quý', 'Pin dataset.write sales'])
    expect(page.of('/pages').at(-1)?.query).toMatchObject({ by_day: 'true' })
    expect(rows(page)[1]?.querySelector('a')?.getAttribute('href')).toBe('/l/acme/runs?status=failed')
  })
  it('is what “All of them” in the menu leads to, which is marked there', async () => {
    const page = await open(some().answers, '/l/acme/today')
    await page.click(page.the('nav .quick-all', ''))
    await vi.dynamicImportSettled()
    await settled()
    expect(location.pathname).toBe(AT)
    expect(page.the('nav .quick-all', '').getAttribute('aria-current')).toBe('page')
  })
  it('is found by a part of a name, without its accents, at once', async () => {
    const page = await open(some().answers)
    await page.press('Alt+Q')
    await page.fill('Filter what was opened', 'ke hoach')
    await later(400)
    expect(names(page)).toEqual(['Kế hoạch quý', 'Kế hoạch quý'])
    expect(location.search).toBe('') // what is typed is in no address
    await page.press('Alt+X')
    expect(names(page)).toHaveLength(6)
  })
  it('shows one kind, each with how many there are', async () => {
    const page = await open(some().answers)
    expect(chips(page)).toEqual(['All 6', 'Pages 1', 'Filtered lists 1', 'Documents 2', 'Queries 1', 'Runs 1'])
    await page.click(page.all('main [aria-label=Kind] button')[3] as HTMLElement)
    expect(names(page)).toEqual(['Kế hoạch quý', 'Kế hoạch quý'])
    window.history.back()
    await later(300)
    expect(names(page)).toHaveLength(6)
  })
  it('says what to do where nothing fits, and on the first day', async () => {
    const page = await open(some().answers)
    await page.fill('Filter what was opened', 'zzz')
    await later(400)
    expect(plain(page.the('main .empty', ''))).toContain('Nothing opened lately has that name.')
    await close()
    const other = await open(new Level().answers)
    expect(plain(other.the('main .empty', ''))).toBe('Nothing is here yetA page stands here once it was open for two seconds.')
    expect(other.all('main input')).toEqual([])
  })
  it('has the keys of a row: Alt+. pins it where it stands, and takes the pin off', async () => {
    const its = some()
    const page = await open(its.answers)
    await page.press('Alt+Q')
    await page.press('ArrowDown')
    await page.press('ArrowDown')
    await page.press('Alt+.')
    expect(its.sent).toEqual([['pin', { page: 'runs?status=failed', title: 'Runs and jobs: Status failed' }]])
    expect([pin(page, 'Status failed').getAttribute('aria-label'), names(page)[1]]).toEqual(['Take the pin of Runs and jobs: Status failed off', 'Runs and jobs: Status failed'])
    expect(plain(document.activeElement)).toContain('Status failed')
    await later(1000)
    await page.press('Alt+.')
    expect(its.sent.at(-1)).toEqual(['unpin', { page: 'runs?status=failed' }])
    expect(pin(page, 'Status failed').getAttribute('aria-label')).toBe('Pin Runs and jobs: Status failed')
  })
  it('pins by the mouse, on every day that it stands on', async () => {
    const its = some()
    const page = await open(its.answers)
    await page.click(pin(page, 'Kế hoạch'))
    expect(its.sent).toEqual([['pin', { id: 'DOC1' }]])
    expect(rows(page).filter((one) => one.querySelector('.is-pinned')).map((one) => plain(one.querySelector('.opened-name')))).toEqual(['Kế hoạch quý', 'Queries', 'Kế hoạch quý'])
  })
  it('says with no row in hand that this page itself can’t be pinned', async () => {
    const its = some()
    const page = await open(its.answers)
    await page.press('Alt+.')
    expect([its.sent, notice(page)]).toEqual([[], expect.stringContaining('This page can’t be pinned.')])
  })
  it('is forgotten without a question, which has an Undo; what is pinned stays', async () => {
    const its = some()
    const page = await open(its.answers)
    await page.click(page.button('Forget recent'))
    expect(its.sent).toEqual([['forget', {}]])
    expect([rows(page), notice(page)]).toEqual([[], expect.stringContaining('Recent of acme is empty. What is pinned stays.')])
    expect(page.button('Forget recent').getAttribute('aria-disabled')).toBe('true')
    expect(its.pins).toHaveLength(1)
    await page.press('Ctrl+Z')
    expect(rows(page)).toHaveLength(6)
  })
  it('changes nothing in a level that is archived', async () => {
    const its = some()
    const page = await open({ ...its.answers, '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one)) } })
    expect(rows(page)).toHaveLength(6)
    expect(page.button('Forget recent').getAttribute('aria-disabled')).toBe('true')
    await page.click(pin(page, 'sales_by_day'))
    expect([its.sent, pin(page, 'sales_by_day').getAttribute('aria-disabled')]).toEqual([[], 'true'])
  })
  it('says why it is not known', async () => {
    const page = await open({ '/api/levels/acme/pages': refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.') })
    expect([rows(page), page.the('main', '').textContent]).toEqual([[], expect.stringContaining('another process has it')])
  })
  it('is told of in no list of what was opened', async () => {
    const page = await open(some().answers)
    await later(3000)
    expect(page.of('/pages/visit', 'POST')).toEqual([])
  })
})
