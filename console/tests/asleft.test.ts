// Screens open as they were left (ticket 135): what was picked on one is kept on the server, by its
// level, and it opens with that. It says so plainly while that hides anything.
import { afterEach, describe, expect, it } from 'vitest'
import { type Answers, close, counts, later, level, open, refused, row, settled, START } from './page'

type Page = Awaited<ReturnType<typeof open>>
const RUNS = '/api/levels/acme/runs'
const COUNTED = counts(40, ['status', 'failed', 2], ['status', 'success', 38], ['module', 'db', 30], ['module', 'etl', 10])
const ANSWERS: Answers = { [RUNS]: { runs: [row('A')], more: false }, [`${RUNS}/counts`]: COUNTED }
const KEPT = '/api/levels/acme/screens/runs'
/** What the page asks to be kept, in order. */
const told = (page: Page, screen = 'runs') => page.of(`/screens/${encodeURIComponent(screen)}`, 'POST').map(({ body }) => (body as { changed: object }).changed)
const asked = (page: Page) => page.of('/acme/runs').map(({ query }) => query)
const line = (page: Page, pane = 'main') => page.all(`${pane} .as-left`).map((e) => e.textContent?.replace(/\s+/g, ' ').trim())
const pick = async (page: Page, name: string) => { await page.click(page.the('label', name).querySelector('input') as HTMLElement) }
/** The console with this kept of Runs. */
const kept = (some: Record<string, string>, more: object = {}): Answers => ({ ...ANSWERS, [KEPT]: { kept: some, names: {}, gone: [], ...more } })

afterEach(close)

describe('a screen that was left with filters', () => {
  it('opens with them, asks for its list once, and says so at its top with a way to see all', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed', started: '7d', children: '1' }))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ status: 'failed', started: '7d', children: '1' })
    expect(asked(page)).toEqual([{ status: 'failed', since: '7d', all: 'true' }])
    expect(line(page)).toEqual(['Opened as you left it: Started Last 7 days · Status failedShow all of themEnter'])
    expect(page.all('main > *')[0]?.className).toBe('as-left')
    await page.click(page.button('Show all of them'))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ children: '1' })
    expect(line(page)).toEqual([])
    await later(1000)
    expect(told(page)).toEqual([{ started: '', status: '', runtime: '', module: '', in_environment: '', opened_by: '' }])
  })
  it('says nothing when only its order or its view was kept', async () => {
    const page = await open('/l/acme/runs', kept({ children: '1' }))
    expect(asked(page)).toEqual([{ all: 'true' }])
    expect(line(page)).toEqual([])
  })
  it('opens so from the menu, by G and a letter, from Ctrl+K and beside the page', async () => {
    const page = await open('/l/acme/vault', kept({ status: 'failed' }))
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(asked(page)).toEqual([{ status: 'failed' }])
    await page.click(page.the('nav a', 'Vault'))
    await page.press('G')
    await page.press('R')
    expect(location.search).toBe('?status=failed')
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'runs')
    await later(500)
    await page.press('Alt+Enter')
    expect(location.pathname).toBe('/l/acme/vault')
    expect(line(page, '.beside-page')).toHaveLength(1)
    await page.click(page.button('Show all of them'))
    expect(line(page, '.beside-page')).toEqual([])
  })
  it('the menu’s link of the screen one is on drops what was typed, and not what is kept', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed' }))
    await page.type('Filter runs', 'orders')
    expect(asked(page).at(-1)).toEqual({ status: 'failed', find: 'orders' })
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(asked(page).at(-1)).toEqual({ status: 'failed' })
  })
})

describe('what is kept', () => {
  it('is what is picked, at once and in one request, and never what is typed', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await page.type('Filter runs', 'secret plan')
    await pick(page, 'failed')
    await pick(page, 'etl')
    expect(told(page)).toEqual([])
    await later(1000)
    expect(told(page)).toEqual([{ started: '', status: 'failed', runtime: '', module: 'etl', in_environment: '', opened_by: '' }])
    expect(JSON.stringify(page.of('', 'POST'))).not.toContain('secret plan')
    await pick(page, 'Show child runs')
    await later(1000)
    expect(told(page).at(-1)).toEqual({ children: '1' })
    expect(line(page)).toEqual([]) // its reader has just picked them
  })
  it('is there again when the screen is opened at once', async () => {
    const page = await open('/l/acme/runs', { [RUNS]: ANSWERS[RUNS] as object, [`${RUNS}/counts`]: COUNTED })
    await pick(page, 'failed')
    await page.click(page.the('nav a', 'Vault'))
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(location.search).toBe('?status=failed')
    expect(line(page)).toHaveLength(1)
    expect(told(page)).toHaveLength(1)
  })
  it('goes out with a page that closes', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await pick(page, 'failed')
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect(told(page)).toHaveLength(1)
    await later(1000)
    expect(told(page)).toHaveLength(1)
  })
  it('is not what a link brought: only what its reader picks is', async () => {
    const page = await open('/l/acme/runs?status=failed', kept({ module: 'db' }))
    expect(asked(page)).toEqual([{ status: 'failed' }])
    expect(line(page)).toEqual([])
    await pick(page, 'etl')
    await later(1000)
    expect(told(page)).toEqual([{ started: '', status: '', runtime: '', module: 'etl', in_environment: '', opened_by: '' }])
    await pick(page, 'succeeded')
    await later(1000)
    expect(told(page).at(-1)).toMatchObject({ status: 'success', module: 'etl' })
  })
  it('is nothing in an archived level, which says no error', async () => {
    const start = { ...START, levels: [...START.levels, level('old', 4, null, { status: 'archived' })] }
    const page = await open('/l/old/runs', { ...ANSWERS, '/api/start': start, '/api/levels/old/runs/counts': COUNTED })
    await pick(page, 'failed')
    await later(1000)
    expect(told(page)).toEqual([])
    expect(page.all('[role=alert]')).toEqual([])
  })
  it('that can’t be kept says no error either', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, [`POST ${KEPT}`]: refused(503, 'CATALOG_BUSY', 'locked', 'Wait.') })
    await pick(page, 'failed')
    await later(1000)
    expect(told(page)).toHaveLength(1)
    expect(page.all('[role=alert]')).toEqual([])
  })
})

describe('what wins over what was kept', () => {
  it('is Back, Forward, a reload and a tab that is gone back to', async () => {
    const page = await open('/l/acme/runs', ANSWERS)
    await pick(page, 'failed')
    await later(1000)
    history.back()
    await settled()
    expect(location.search).toBe('')
    expect(asked(page).at(-1)).toEqual({})
    await page.press('Alt+A') // the page in a new tab: it is as it is
    expect(location.search).toBe('')
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Alt+PageUp')
    expect([location.pathname, location.search]).toEqual(['/l/acme/runs', ''])
    const step = history.state as object
    close()
    const again = await open('/l/acme/runs', kept({ status: 'failed' }), {}, undefined, step)
    expect(asked(again)).toEqual([{}])
    expect(line(again)).toEqual([])
  })
  it('a page that is reloaded still says that it was opened with what was left', async () => {
    await open('/l/acme/runs', kept({ status: 'failed' }))
    const step = history.state as object
    close()
    const again = await open('/l/acme/runs?status=failed', kept({ status: 'failed' }), {}, undefined, step)
    expect(line(again)).toHaveLength(1)
  })
  it('an open page stays when another one picks', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed' }))
    page.answers[KEPT] = { kept: { status: 'success' }, names: {}, gone: [] }
    await later(20_000)
    expect(location.search).toBe('?status=failed')
  })
})

describe('the first moment', () => {
  it('waits for a console that is slow only so long, and an answer that comes late changes nothing', async () => {
    let answer: (said: object) => void = () => undefined
    const slow = () => new Promise((done) => { answer = done })
    const page = await open('/l/acme/vault', { ...ANSWERS, [KEPT]: slow })
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(location.pathname).toBe('/l/acme/vault')
    await later(1600)
    expect([location.pathname, asked(page)]).toEqual(['/l/acme/runs', [{}]])
    answer({ kept: { status: 'failed' }, names: {}, gone: [] })
    await later(400)
    expect(location.search).toBe('')
    await pick(page, 'etl') // now this page knows how it was left itself
    await page.click(page.the('nav a', 'Vault'))
    await page.click(page.the('nav a', 'Runs and jobs'))
    await later(400)
    expect(location.search).toBe('?module=etl')
  })
  it('one that is left meanwhile does not come back', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/vault', { ...ANSWERS, [KEPT]: () => new Promise((done) => { answer = done }) })
    page.link('Runs and jobs').click()
    await settled()
    await page.click(page.the('nav a', 'Promote'))
    answer({ kept: { status: 'failed' }, names: {}, gone: [] })
    await later(400)
    expect(location.pathname).toBe('/l/acme/promote')
  })
  it('opens as by default when the console can’t say', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, [KEPT]: refused(500, 'INTERNAL', 'no', 'Look.') })
    expect(asked(page)).toEqual([{}])
    expect(page.all('[role=alert]')).toEqual([])
  })
})

describe('what is gone since', () => {
  const GONE = kept({ status: 'failed' }, { gone: [{ filter: 'module', value: 'etl', name: 'etl', why: 'gone' }] })
  it('is left out and said once, and is kept no more', async () => {
    const page = await open('/l/acme/runs', GONE)
    expect(asked(page)).toEqual([{ status: 'failed' }])
    expect(line(page)[0]).toContain('Module etl is left out: nothing here has it any more.')
    await later(1000)
    expect(told(page)).toEqual([{ module: '' }])
    await pick(page, 'succeeded')
    expect(line(page)[0]).not.toContain('left out')
  })
  it('says so also when nothing else was kept', async () => {
    const page = await open('/l/acme/runs', kept({}, { gone: [{ filter: 'module', value: 'etl', name: 'etl', why: 'gone' }] }))
    expect(line(page)).toEqual(['Module etl is left out: nothing here has it any more.'])
  })
})
