// Screens open as they were left (ticket 135): what was picked on one is kept on the server, by its
// level, and it opens with that. It says so plainly while that hides anything.
import { afterEach, describe, expect, it } from 'vitest'
import { type Answers, close, counts, later, level, open, refused, row, settled, START } from './page'
import { SCHEDULED } from './scheduling'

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
  it('says it until each of those filters was changed by its reader, or taken off', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed', module: 'db' }))
    await pick(page, 'etl')
    expect(line(page)).toEqual(['Opened as you left it: Status failedShow all of themEnter'])
    await pick(page, 'succeeded')
    expect(line(page)).toEqual([])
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
    expect(JSON.stringify(told(page))).not.toContain('secret plan')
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
  it('of a page that is left while its reader still types is not called off by what they typed', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', { ...ANSWERS, '/api/levels/acme/screens/tasks': () => new Promise((done) => { answer = done }) })
    const field = page.the('input[type=search]', 'Filter runs') as HTMLInputElement
    field.value = 'ord'
    field.dispatchEvent(new Event('input', { bubbles: true }))
    page.link('Tasks').click()
    await later(1000) // the field's own pause is over meanwhile
    expect(asked(page)).toEqual([{}])
    answer({ kept: { show: 'list' }, names: {}, gone: [] })
    await settled()
    expect([location.pathname, location.search]).toEqual(['/l/acme/tasks', '?show=list'])
    history.back()
    await settled()
    await page.type('Filter runs', 'orders') // and it is heard again
    expect(asked(page).at(-1)).toEqual({ find: 'orders' })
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
    expect(line(page)).toEqual([])
  })
  it('is said on its own page, though another one is gone to before it shows', async () => {
    const page = await open('/l/acme/vault', { ...GONE, '/api/levels/acme/screens/tasks': { kept: { priority: 'high' }, names: {}, gone: [{ filter: 'initiative', value: 'i1', name: 'Billing', why: 'archived' }] } })
    page.link('Tasks').click()
    page.link('Runs and jobs').click()
    await settled()
    expect(line(page)[0]).not.toContain('Billing')
    await page.click(page.the('nav a', 'Tasks'))
    expect(line(page)[0]).toContain('Initiative Billing is left out: it is archived.')
    await page.click(page.the('nav a', 'Vault'))
    expect(line(page)).toEqual([])
  })
  it('is left out too when it is a value that its page has no more, as an older toft had it', async () => {
    const tasks = '/api/levels/acme/screens/tasks'
    const page = await open('/l/acme/tasks', { [tasks]: { kept: { due: 'chase', priority: 'high', show: 'list' }, names: {}, gone: [] } })
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ priority: 'high', show: 'list' })
    expect(line(page)[0]).toContain('Priority high')
    expect(line(page)[0]).toContain('is left out: this screen has no such filter any more.')
    await later(1000)
    expect(told(page, 'tasks')).toEqual([{ due: '' }])
    close()
    await open('/l/acme/tasks', { [tasks]: { kept: { due: 'late' }, names: {}, gone: [] } })
    expect(location.search).toBe('?due=late')
  })
  it('says so also when nothing else was kept', async () => {
    const page = await open('/l/acme/runs', kept({}, { gone: [{ filter: 'module', value: 'etl', name: 'etl', why: 'gone' }] }))
    expect(line(page)).toEqual(['Module etl is left out: nothing here has it any more.'])
  })
})

describe('every other screen', () => {
  const tasks = '/api/levels/acme/screens/tasks'
  it('comes back with its view and its order, which “Clear filters” leaves', async () => {
    const page = await open('/l/acme/artifacts', {
      '/api/levels/acme/screens/artifacts': { kept: { type: 'dataset', sort: 'name', columns: 'type' }, names: {}, gone: [] },
    })
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ type: 'dataset', sort: 'name', columns: 'type' })
    expect(line(page)).toEqual(['Opened as you left it: Type datasetShow all of themEnter'])
    await page.click(page.button('Clear filters'))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ sort: 'name', columns: 'type' })
    expect(page.all('main button').map((e) => e.textContent)).not.toContain('Clear filters')
  })
  it('keeps the view and the filters that a saved view shows once it is pressed, and what its reader opens from Ctrl+K not', async () => {
    const view = { name: 'Mine', filter: { type: 'query', text: 'orders' }, columns: ['name', 'type'], sort: 'name', pinned: true, artifacts: 1 }
    const page = await open('/l/acme/artifacts', { '/api/levels/acme/views': { views: [view], pins: [], recent: [] } })
    await page.click(page.button('Mine'))
    await later(1000)
    expect(told(page, 'artifacts')).toEqual([expect.objectContaining({ type: 'query', level: 'tenant', sort: 'name', columns: 'type' })])
    expect(JSON.stringify(told(page, 'artifacts'))).not.toContain('orders')
    await page.click(page.button('All'))
    expect(location.search).toBe('')
    await page.press('Ctrl+K')
    await later(500)
    await page.click(page.the('[role=option]', 'Mine'))
    await later(1000)
    expect(location.search).toContain('type=query')
    expect(told(page, 'artifacts')).toHaveLength(2)
  })
  it('says what an id is the id of, also when the page is reloaded', async () => {
    const answers = { [tasks]: { kept: { initiative: 'i1', show: 'list' }, names: { initiative: 'Migrate billing' }, gone: [] } }
    const page = await open('/l/acme/tasks', answers)
    expect(line(page)).toEqual(['Opened as you left it: Initiative Migrate billingShow all of themEnter'])
    expect(JSON.stringify(history.state)).not.toContain('billing')
    const step = history.state as object
    close()
    const again = await open('/l/acme/tasks?initiative=i1&show=list', answers, {}, undefined, step)
    expect(line(again)).toEqual(['Opened as you left it: Initiative Migrate billingShow all of themEnter'])
    close()
    const other = await open('/l/acme/tasks?initiative=i1&show=list', {}, {}, undefined, step) // it is kept no more, and still hides
    expect(line(other)).toEqual(['Opened as you left it: Initiative pickedShow all of themEnter'])
  })
  it('shows all of a library that files were added to, whatever it was left with', async () => {
    const page = await open('/l/acme/library', { '/api/levels/acme/screens/library': { kept: { type: 'pdf' }, names: {}, gone: [] } })
    expect(location.search).toBe('?type=pdf')
    await page.click(page.button('Show all of them'))
    expect(location.search).toBe('')
  })
  it('says of the Inbox and the Review queue what they show, and all of it comes with one press', async () => {
    for (const [screen, kept, words] of [['inbox', { kind: 'idea' }, 'Captured as idea'], ['review-queue', { why: 'questions' }, 'Why it is here Open questions']] as const) {
      const page = await open(`/l/acme/${screen}`, { [`/api/levels/acme/screens/${screen}`]: { kept, names: {}, gone: [] } })
      expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual(kept)
      expect(line(page)[0]).toContain(`Opened as you left it: ${words}`)
      await page.click(page.button('Show all of them'))
      expect([location.search, line(page)]).toEqual(['', []])
      close()
    }
  })
  it('opens the schedule with the month of today, and never with the one it was left at', async () => {
    const at = '/api/levels/acme/screens/schedule'
    const page = await open('/l/acme/schedule', SCHEDULED)
    await page.press('Alt+B')
    await page.press('Alt+F')
    expect(location.search).toBe('?when=2027-01&show=month')
    await later(1000)
    expect(told(page, 'schedule')).toEqual([expect.objectContaining({ show: 'month' })])
    expect(JSON.stringify(told(page, 'schedule'))).not.toContain('2027')
    close()
    const again = await open('/l/acme/schedule', { ...SCHEDULED, [at]: { kept: { show: 'month', personal: 'no' }, names: {}, gone: [] } })
    expect([location.search, again.the('h2', '').textContent?.trim()]).toEqual(['?personal=no&show=month', 'December 2026'])
    expect(line(again)[0]).toContain('Personal’s left out')
    close()
    const linked = await open('/l/acme/schedule?when=2026-12-28', { ...SCHEDULED, [at]: { kept: { show: 'month', personal: 'no' }, names: {}, gone: [] } })
    expect([location.search, line(linked)]).toEqual(['?when=2026-12-28', []]) // its address says what is shown
  })
  it('keeps Global’s trends in Personal, as it is no level, and no month of them', async () => {
    const page = await open('/global', { '/api/levels/personal/screens/global': { kept: { by: 'week' }, names: {}, gone: [] } })
    expect(location.pathname + location.search).toBe('/global?by=week')
    expect(line(page)).toEqual([]) // it hides nothing
  })
  it('of one thing keeps nothing: it opens at its first tab', async () => {
    const page = await open('/l/acme/runs/01K0', {})
    expect(page.of('/screens/runs')).toEqual([])
  })
})

describe('the menu', () => {
  const group = (page: Page, name: string) => page.all('nav details').find((e) => e.querySelector('summary')?.textContent?.startsWith(name)) as HTMLDetailsElement
  const turn = (page: Page, name: string) => page.click(group(page, name).querySelector('summary') as HTMLElement)
  const isOpen = (page: Page, ...names: string[]) => names.map((name) => group(page, name).open)
  it('comes back with the groups its reader opened and closed, before anything shows', async () => {
    const page = await open('/l/acme/runs', { '/api/levels/acme/screens/menu': { kept: { Home: 'open', Build: 'shut' }, everywhere: {} } })
    expect(isOpen(page, 'Home', 'Build')).toEqual([true, false])
    expect(page.of('/screens/menu')).toHaveLength(1)
    await turn(page, 'Home')
    await turn(page, 'Build')
    expect(isOpen(page, 'Home', 'Build')).toEqual([false, true])
    await later(1000)
    expect(told(page, 'menu')).toEqual([{ Home: '', Build: '' }]) // as they are by default
    await page.click(page.the('nav a', 'Vault'))
    expect(page.of('/screens/menu')).toHaveLength(1)
  })
  it('of a level is its own, and Global’s is another', async () => {
    const page = await open('/l/acme/runs', {})
    await turn(page, 'Home')
    await page.press('Alt+3')
    expect(isOpen(page, 'Home')).toEqual([false])
    await turn(page, 'Build')
    await page.press('Alt+0')
    expect(isOpen(page, 'Home', 'Build')).toEqual([false, true])
    await turn(page, 'Build')
    await later(1000)
    const sent = page.asked.filter(({ method, path }) => method === 'POST' && path.includes('/screens/')).map(({ path, body }) => [path.replace('/api/levels/', ''), body])
    expect(sent).toEqual([
      ['acme/screens/menu', { changed: { Home: 'open' } }], ['borealis/screens/menu', { changed: { Build: 'shut' } }],
      ['personal/screens/global-menu', { changed: { Build: 'shut' } }],
    ])
    await page.press('Alt+2')
    expect(isOpen(page, 'Home', 'Build')).toEqual([true, true])
  })
  it('has the group of the screen one is on open, unless its reader closes it there', async () => {
    const page = await open('/l/acme/vault', { '/api/levels/acme/screens/menu': { kept: { 'Safety and admin': 'shut' }, everywhere: {} } })
    const [vaults, tools] = [page.the('nav a', 'Vault').closest('details') as HTMLDetailsElement, page.the('nav a', 'Tools').closest('details') as HTMLDetailsElement]
    expect(vaults.open).toBe(true)
    await page.click(vaults.querySelector('summary') as HTMLElement)
    expect(vaults.open).toBe(false)
    await page.press('G')
    await page.press('O') // Tools
    expect(tools.open).toBe(true)
    for (const key of ['G', 'S', 'V']) await page.press(key)
    expect(vaults.open).toBe(true) // the menu says where its reader is
  })
  it('of an archived level opens and closes as it is told, and nothing is kept of it', async () => {
    const page = await open('/l/old/runs', { '/api/start': { ...START, levels: [...START.levels, level('old', 4, null, { status: 'archived' })] } })
    await turn(page, 'Home')
    expect(isOpen(page, 'Home')).toEqual([true])
    await later(1000)
    expect(page.asked.filter(({ method }) => method === 'POST')).toEqual([])
  })
  it('folds by a button and a key, also inside a text, for every level', async () => {
    const page = await open('/l/acme/runs', {})
    const field = page.the('input', 'Filter runs')
    field.focus()
    await page.press('Ctrl+\\')
    expect(page.all('nav')).toEqual([])
    expect(document.activeElement).toBe(field)
    await page.press('Alt+3')
    expect(page.all('nav')).toEqual([])
    await later(1000)
    expect(page.of('/personal/screens/everywhere', 'POST').map(({ body }) => body)).toEqual([{ changed: { folded: 'yes' } }])
    await page.click(page.button('Open the menu'))
    expect(page.all('nav')).toHaveLength(1)
    page.the('nav a', 'Vault').focus()
    await page.click(page.button('Fold the menu'))
    expect(document.activeElement).toBe(page.the('main', ''))
    await later(1000)
    expect(page.of('/personal/screens/everywhere', 'POST').at(-1)?.body).toEqual({ changed: { folded: 'yes' } })
  })
  it('is folded from the first moment when it was left so', async () => {
    for (const [address, menu] of [['/l/borealis/runs', 'borealis/screens/menu'], ['/global', 'personal/screens/global-menu']] as const) {
      const page = await open(address, { [`/api/levels/${menu}`]: { kept: {}, everywhere: { folded: 'yes' } } })
      expect(page.all('nav')).toEqual([])
      close()
    }
  })
})
