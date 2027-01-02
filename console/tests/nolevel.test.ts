// A console that has no level yet: the first tenant is made there, whatever the address, and its day opens.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { pageIn } from '../src/levels'
import { beside } from '../src/tabs'
import { REAL } from './answers'
import { type Answers, close, later, level, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const words = (one: Element | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
const NEXT = { number: 2, colour: 'blue' }
const NORTHWIND = { name: 'northwind', display_name: null, status: 'active', created_at: '2026-12-22T08:00:00Z', archived_at: null, personal: false, ...NEXT }
/** A server without a level, on which one may be made. */
function server(more: Answers = {}, start: object = {}) {
  const world = { levels: [] as object[] }
  const made = () => { world.levels = [level('personal', 1, null), level('northwind', 2, 'blue', { current: true })] }
  const answers: Answers = {
    '/api/start': () => ({ ...START, selected: null, levels: world.levels, ...start }),
    '/api/tenants': () => ({ tenants: [], next: NEXT }),
    'POST /api/tenants': () => { made(); return { ...NORTHWIND, already: false, run_id: 'RUN-MADE' } },
    '/api/levels/northwind/today/start': REAL.start_here.empty,
    ...more,
  }
  return { answers, made }
}
const form = (page: ShownPage) => page.all('dialog')[0]

describe('a console without a level', () => {
  it('says what a tenant is and has the form of the first one, whose day opens then', async () => {
    const { answers } = server()
    const page = await open('/', answers)
    expect(page.all('main h1').map(words)).toEqual(['Welcome to toft'])
    expect(words(page.all('main')[0])).toContain('There is no level to open yet.')
    expect(words(page.all('main')[0])).toContain('Your own level, Personal, is made with the first one.')
    await page.press('Alt+N')
    expect(words(form(page))).toContain('Your own level, Personal, is made with this first tenant.')
    expect(words(form(page))).toContain('It gets 2 blue and the key Alt2')
    await page.fill('name', 'northwind')
    await page.press('Ctrl+Enter')
    await settled()
    expect(location.pathname).toBe('/l/northwind/today')
    expect(page.all('main h1').map(words)).toEqual(['Today'])
    expect(words(page.the('.start-card', ''))).toContain('What makes northwind ready for work.')
    expect(document.activeElement).toBe(page.all('main')[0])
    expect(words(page.the('.notice', ''))).toContain('Made northwind: blue, number 2')
    expect(page.the('header button', 'northwind')).toBeTruthy()
  })
  it('is the same at every address, as no page has anything to show', async () => {
    for (const at of ['/', '/l/acme/runs', '/l/personal/tenants', '/global', '/global/tenants', '/nonsense']) {
      const page = await open(at, server().answers)
      expect(page.all('main h1').map(words), at).toEqual(['Welcome to toft'])
      // how a screen was left is asked before anything is known, and what is pinned in the level that the address names
      const early = (path: string) => path.includes('/screens/') || (at.startsWith('/l/') && path === `/api${at.replace(/^\/l/, '/levels').replace(/[^/]+$/, 'pages')}`)
      expect(page.asked.filter(({ path }) => path.startsWith('/api/levels/') && !early(path)), at).toEqual([])
      close()
    }
  })
  it('has no page beside it either, not in Global', async () => {
    const page = await open('/global', server().answers)
    beside.value = { level: 'acme', place: pageIn('acme', 'runs') }
    await settled()
    expect(page.all('.beside-page')).toEqual([])
    expect(page.all('main h1').map(words)).toEqual(['Welcome to toft'])
    beside.value = null
  })
  it('opens the one that a terminal or another window made, but takes no typed name away', async () => {
    const { answers, made } = server()
    await open('/', answers)
    made()
    await later(31_000)
    expect(location.pathname).toBe('/l/northwind/today')
    close()
    const other = server()
    const typed = await open('/', other.answers)
    await typed.press('Alt+N')
    await typed.fill('name', 'south')
    other.made()
    await later(31_000)
    expect((typed.all('dialog input')[0] as HTMLInputElement).value).toBe('south')
    expect(location.pathname).toBe('/')
    await typed.press('Escape')
    await settled()
    expect(location.pathname).toBe('/l/northwind/today')
  })
  it('says at the field why a name was refused, and stays', async () => {
    const page = await open('/', server({ 'POST /api/tenants': refused(400, 'INVALID_NAME', 'no name', 'Names match a rule.') }).answers)
    await page.click(page.the('main button', 'New tenant'))
    await page.fill('name', 'North Wind')
    await page.press('Ctrl+Enter')
    expect(words(form(page))).toContain('INVALID_NAME')
    await page.press('Escape')
    expect(page.all('main h1').map(words)).toEqual(['Welcome to toft'])
    expect(words(document.activeElement ?? undefined)).toContain('New tenant')
  })
  it('stays, and says that it was made, while the list of levels can’t be read', async () => {
    const { answers } = server({ 'POST /api/tenants': { ...NORTHWIND, already: false, run_id: 'RUN-MADE' } })
    const page = await open('/', answers)
    await page.press('Alt+N')
    await page.fill('name', 'northwind')
    page.answers['/api/start'] = refused(503, 'CATALOG_BUSY', 'the tenant list is in use', 'Try again.')
    await page.press('Ctrl+Enter')
    expect(location.pathname).toBe('/')
    expect(words(page.the('.notice', ''))).toContain('Made northwind: blue, number 2')
    expect(page.all('main h1').map(words)).toEqual(['Welcome to toft'])
  })
  it('has the form for who looks for it with Ctrl+K, and takes no capture', async () => {
    const page = await open('/', server().answers)
    const capture = page.the('header button', 'Capture')
    expect(capture.getAttribute('aria-disabled')).toBe('true')
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'new tenant')
    await later(500)
    await page.press('Enter')
    await later(500)
    expect(form(page)?.getAttribute('aria-label') ?? words(form(page))).toContain('New tenant')
    expect(location.pathname).toBe('/')
  })
  it('has the command beside it, whole, as this computer types it', async () => {
    const copied = vi.fn(() => Promise.resolve())
    vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
    const page = await open('/', server({}, { toft: './run.ps1' }).answers)
    expect(words(page.the('main code', ''))).toBe('./run.ps1 tenant create NAME')
    await page.click(page.the('main button', 'Copy the command'))
    expect(copied.mock.calls).toEqual([['./run.ps1 tenant create NAME']])
    vi.unstubAllGlobals()
  })
  it('says which tenant it is held to, when that is not there', async () => {
    const page = await open('/', server({ '/api/tenants': { tenants: [], next: null } }, { held_to: 'northwind' }).answers)
    expect(words(page.all('main')[0])).toContain('TOFT_TENANT holds this console to northwind, and there is no such tenant yet.')
  })
})

it('a level that is not there leads to those that are, and to the page that makes one', async () => {
  const page = await open('/l/acne/runs')
  expect(words(page.all('main')[0])).toContain('There is no level acne')
  expect(page.the('main a', 'Tenants and settings').getAttribute('href')).toBe('/l/personal/tenants')
  expect(page.the('main a', 'acme').getAttribute('href')).toBe('/l/acme/today')
})
