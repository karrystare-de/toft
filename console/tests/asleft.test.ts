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
    expect(line(page)).toEqual(['Opened as you left it: Started Last 7 days · Status failedShow all of themAltX'])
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
    expect(line(page)).toEqual(['Opened as you left it: Status failedShow all of themAltX'])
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
  it('shows all of them also with a word that was typed just before, and not looked for yet', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed' }))
    await page.fill('Filter runs', 'orders')
    await page.press('Alt+X')
    await later(1000)
    expect([line(page), location.search, asked(page).at(-1)]).toEqual([[], '', {}])
    expect((page.the('input[type=search]', 'Filter runs') as HTMLInputElement).value).toBe('')
  })
  it('says it of those that a link on the page itself carries on, and of no other that the link brings', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed', module: 'db' }))
    await page.click(page.the('a.running', ''))
    expect([location.search, line(page)]).toEqual(['?status=running', []])
    await pick(page, 'etl')
    await later(1000)
    expect(told(page).at(-1)).toMatchObject({ status: '', module: 'etl' }) // the link's own is not kept
    close()
    const again = await open('/l/acme/runs', kept({ status: 'running', module: 'db' }))
    await again.click(again.the('a.running', ''))
    expect([location.search, line(again)]).toEqual(['?status=running', ['Opened as you left it: Status runningShow all of themAltX']])
    await pick(again, 'etl')
    await later(1000)
    expect(told(again).at(-1)).toMatchObject({ status: 'running', module: 'etl' })
  })
  it('has the key of “Clear filters” on the side that it is on, and leaves it to the page once it is gone', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed', module: 'db' }))
    const holders = (of = '') => page.all(`${of} [aria-keyshortcuts="Alt+X"]`).map((button) => button.textContent?.replace(/\s+/g, ' ').trim())
    expect(holders()).toEqual(['Show all of themAltX'])
    expect(page.button('Clear filters').querySelector('.keys')?.classList.contains('focused')).toBe(true) // Enter, as any other
    await page.press('Alt+J') // the same page beside it, with its own line
    expect([holders('main'), holders('.beside-page')]).toEqual([['Show all of themAltX'], ['Show all of themAltX']])
    page.the('main', '').focus()
    await page.press('Alt+X')
    expect([line(page), location.search, line(page, '.beside-page')]).toEqual([[], '', [expect.stringContaining('Status failed')]])
    page.the('.beside-page', '').focus()
    await page.press('Alt+X')
    expect(line(page, '.beside-page')).toEqual([])
    page.the('main', '').focus()
    await page.click(page.the('main label', 'etl').querySelector('input') as HTMLElement)
    expect(holders('main')).toEqual(['Clear filtersAltX'])
    await page.press('Alt+X')
    expect(location.search).toBe('')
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

describe('what was picked and the server could not keep', () => {
  const BUSY = refused(500, 'CATALOG_BUSY', 'locked', 'Wait.')
  /** Another screen, and back. */
  const again = async (page: Page) => {
    await page.click(page.the('nav a', 'Vault'))
    await page.click(page.the('nav a', 'Runs and jobs'))
  }
  it.each([['it was refused', BUSY], ['its answer was lost', () => { throw new TypeError('Failed to fetch') }]])('is there all the same as long as the page is open, over what the server says, and goes with what is picked next: %s', async (_how, answer) => {
    const page = await open('/l/acme/runs', { ...kept({ status: 'failed', module: 'db' }), [`POST ${KEPT}`]: answer })
    await page.click(page.button('Show all of them'))
    await later(1000)
    await again(page)
    expect([location.search, line(page)]).toEqual(['', []])
    await later(30_000)
    await again(page)
    expect(told(page)).toHaveLength(1) // not again and again by the clock, nor with each page
    expect([page.all('[role=alert]'), page.all('.notice')]).toEqual([[], []])
    page.answers[`POST ${KEPT}`] = {}
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Ctrl+\\')
    await page.press('Ctrl+\\')
    await later(1000)
    expect(told(page, 'everywhere')).toEqual([{ folded: '' }])
    expect(told(page)).toHaveLength(2)
    expect(told(page).at(-1)).toEqual({ started: '', status: '', runtime: '', module: '', in_environment: '', opened_by: '' })
    page.answers[KEPT] = { kept: { status: 'success' }, names: {}, gone: [] } // as another window picked since
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(location.search).toBe('?status=success')
  })
  it('is nothing that another window, or a later pick here, has changed since', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', { ...ANSWERS, [`POST ${KEPT}`]: () => new Promise((done) => { answer = done }) })
    await pick(page, 'failed')
    await later(1000)
    await pick(page, 'succeeded') // while the first is on its way
    await later(1000)
    expect(told(page)).toHaveLength(1) // one after the other
    answer({})
    await settled()
    expect(told(page).map((one) => (one as { status?: string }).status)).toEqual(['failed', 'success'])
    answer(BUSY) // it has the first, and not the second
    await settled()
    page.answers[KEPT] = { kept: { status: 'failed' }, names: {}, gone: [] }
    await again(page)
    expect(location.search).toBe('?status=success')
  })
  it('is all of an archived level: its page goes by what was picked on it, and by “Show all of them”', async () => {
    const start = { ...START, levels: [...START.levels, level('old', 4, null, { status: 'archived' })] }
    const runs = '/api/levels/old/screens/runs'
    const page = await open('/l/old/runs', { ...ANSWERS, '/api/start': start, '/api/levels/old/runs/counts': COUNTED, [runs]: { kept: {}, names: {}, gone: [] } })
    await pick(page, 'failed')
    await later(1000)
    await again(page)
    expect([location.search, line(page)]).toEqual(['?status=failed', ['Opened as you left it: Status failedShow all of themAltX']])
    page.answers[runs] = { kept: { status: 'failed', children: '1' }, names: {}, gone: [] } // from before it was archived
    await page.click(page.button('Show all of them'))
    await again(page)
    expect([location.search, line(page)]).toEqual(['?children=1', []])
    await page.press('Ctrl+\\') // which Personal keeps
    await later(1000)
    expect(told(page, 'everywhere')).toHaveLength(1)
    expect(told(page)).toEqual([])
  })
  it('stays out of what is said to be gone', async () => {
    const GONE = kept({}, { gone: [{ filter: 'module', value: 'etl', name: 'etl', why: 'gone' }] })
    const page = await open('/l/acme/runs', { ...GONE, [`POST ${KEPT}`]: BUSY })
    expect(line(page)[0]).toContain('Module etl is left out')
    await later(1000)
    await again(page)
    expect(line(page)).toEqual([]) // said once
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
  it('and the line with it: by Back, in a tab and a level that are gone back to, and beside the page', async () => {
    const page = await open('/l/acme/runs', kept({ status: 'failed' }))
    const stands = (pane?: string) => expect(line(page, pane), location.pathname + location.search).toEqual(['Opened as you left it: Status failedShow all of themAltX'])
    stands()
    await page.click(page.the('nav a', 'Vault'))
    expect(line(page)).toEqual([])
    history.back()
    await settled()
    stands()
    await page.press('Alt+A') // the same page in a new tab
    stands()
    await page.click(page.the('nav a', 'Vault'))
    await page.press('Alt+PageUp')
    stands()
    await page.press('Alt+3')
    await page.press('Alt+2')
    stands()
    await page.press('Alt+J')
    await later(500)
    stands('.beside-page')
  })
  it('and no line of what a link brought, wherever it is gone back to', async () => {
    const page = await open('/l/acme/runs?status=failed', ANSWERS)
    await page.press('Alt+A')
    await page.press('Alt+J')
    await later(500)
    await page.press('Alt+3')
    await page.press('Alt+2')
    expect([location.search, page.all('.as-left')]).toEqual(['?status=failed', []])
    await pick(page, 'etl') // and it is still not its reader's
    await later(1000)
    expect(told(page)).toEqual([expect.objectContaining({ status: '', module: 'etl' })])
  })
  it('a page that opened with nothing kept is reloaded as it is, though another window has picked since', async () => {
    await open('/l/acme/runs', ANSWERS)
    const step = history.state as object
    expect(step).not.toHaveProperty('came')
    close()
    const again = await open('/l/acme/runs', kept({ status: 'failed' }), {}, undefined, step)
    expect([location.search, line(again), asked(again)]).toEqual(['', [], [{}]])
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
  it.each([
    ['artifacts', { sort: 'colour', type: 'dataset' }, 'Order colour is left out: this screen has no such order any more.', { type: 'dataset' }],
    ['knowledge', { sort: 'colour', stage: 'polished', tags: 'q3' }, 'Stage polished is left out: this screen has no such filter any more.', { tags: 'q3' }],
    ['designs', { sort: 'colour', stages: 'building,polished', show: 'gantt' }, 'Stage polished is left out', { stages: 'building' }],
    ['designs', { show: 'gantt' }, 'View gantt is left out: this screen has no such view any more.', {}],
    ['graph', { links: 'glues,explains', level: 'team' }, 'Link type glues is left out', { links: 'explains' }],
    ['runs', { status: 'melted', opened_by: 'robot' }, 'Status melted is left out', {}],
    ['storage', { classification: 'secretish', kind: 'lake' }, 'Classification secretish is left out', { kind: 'lake' }],
  ])('of %s never opens a page that the server refuses: %o', async (screen, kept, words, rest) => {
    const page = await open(`/l/acme/${screen}`, { [`/api/levels/acme/screens/${screen}`]: { kept, names: {}, gone: [] } })
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual(rest)
    expect(line(page)[0]).toContain(words)
    await later(1000)
    const changed = Object.fromEntries(Object.entries(kept).filter(([name, value]) => (rest as Record<string, string>)[name] !== value).map(([name]) => [name, (rest as Record<string, string>)[name] ?? '']))
    expect(told(page, screen)).toEqual([changed])
  })
  it('is no matter of an address that somebody typed: that goes as it is', async () => {
    const page = await open('/l/acme/artifacts?sort=colour&stage=polished', {})
    expect([location.search, line(page)]).toEqual(['?sort=colour&stage=polished', []])
    expect(page.of('/acme/artifacts').at(0)?.query).toMatchObject({ sort: 'colour', stage: 'polished' })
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
    expect(line(page)).toEqual(['Opened as you left it: Type datasetShow all of themAltX'])
    await page.click(page.button('Clear filters'))
    expect(Object.fromEntries(new URLSearchParams(location.search))).toEqual({ sort: 'name', columns: 'type' })
    expect(page.all('main button').map((e) => e.textContent)).not.toContain('Clear filters')
  })
  it('“Clear filters” takes back all that hides something, and leaves where in the screen one is, and what is looked for', async () => {
    const page = await open('/l/acme/graph?near=01J&depth=2&kinds=note&linked=true', {})
    await page.press('Alt+X')
    expect(location.search).toBe('?near=01J&depth=2')
    close()
    const search = await open('/l/acme/search?type=query&kind=note&tags=q3&level=tenant&stage=building&since=7d&unsorted=true&sort=newest', {}, { text: 'orders' })
    await search.press('Alt+X')
    expect([location.search, history.state.typed]).toEqual(['?sort=newest', { text: 'orders' }])
    close()
    const left = await open('/l/acme/search', { '/api/levels/acme/screens/search': { kept: { type: 'query', sort: 'newest' }, names: {}, gone: [] } })
    await left.type('Search', 'orders')
    expect(line(left)).toHaveLength(1)
    await left.press('Alt+X') // the line's: all that has the word
    expect([line(left), location.search, history.state.typed]).toEqual([[], '?sort=newest', { text: 'orders' }])
  })
  it('keeps the view and the filters that a saved view shows once it is pressed, and what its reader opens from Ctrl+K not', async () => {
    const view = { name: 'Mine', filter: { type: 'query', text: 'orders' }, columns: ['name', 'type'], sort: 'name', pinned: true, artifacts: 1 }
    const page = await open('/l/acme/artifacts', { '/api/levels/acme/views': { views: [view] } })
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
    expect(line(page)).toEqual(['Opened as you left it: Initiative Migrate billingShow all of themAltX'])
    expect(JSON.stringify(history.state)).not.toContain('billing')
    const step = history.state as object
    close()
    const again = await open('/l/acme/tasks?initiative=i1&show=list', answers, {}, undefined, step)
    expect(line(again)).toEqual(['Opened as you left it: Initiative Migrate billingShow all of themAltX'])
    close()
    const other = await open('/l/acme/tasks?initiative=i1&show=list', {}, {}, undefined, step) // it is kept no more, and still hides
    expect(line(other)).toEqual(['Opened as you left it: Initiative pickedShow all of themAltX'])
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
  it('comes back with the groups its reader opened, and the lists they closed, before anything shows', async () => {
    const page = await open('/l/acme/runs', { '/api/levels/acme/screens/menu': { kept: { Home: 'open', Recent: 'shut' }, everywhere: {}, pages: { pins: [], recent: [], opened: 0 } } })
    expect(isOpen(page, 'Home', 'Build', 'Pinned', 'Recent')).toEqual([true, false, true, false])
    expect(page.of('/screens/menu')).toHaveLength(1)
    await later(5) // Vue takes no event of the very moment in which a page opened
    await turn(page, 'Home')
    await turn(page, 'Recent')
    expect(isOpen(page, 'Home', 'Recent')).toEqual([false, true])
    await later(1000)
    expect(told(page, 'menu')).toEqual([{ Home: '', Recent: '' }]) // as they are by default
    await page.click(page.the('nav a', 'Vault'))
    expect(page.of('/screens/menu')).toHaveLength(1)
  })
  it('that is told late comes when it is told, and is asked for no more', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', { ...ANSWERS, '/api/levels/borealis/screens/menu': () => new Promise((done) => { answer = done }) })
    await page.press('Alt+3')
    await later(1600)
    expect([location.pathname, isOpen(page, 'Work', 'Build')]).toEqual(['/l/borealis/runs', [false, false]])
    answer({ kept: { Work: 'open' }, everywhere: {} })
    await settled()
    expect(isOpen(page, 'Work', 'Build')).toEqual([true, false])
    await page.click(page.the('nav a', 'Vault'))
    expect(page.of('/borealis/screens/menu')).toHaveLength(1)
  })
  it('stays as it is once its reader has turned a group, whatever is told late', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', { ...ANSWERS, '/api/levels/borealis/screens/menu': () => new Promise((done) => { answer = done }) })
    await page.press('Alt+3')
    await later(1600)
    await turn(page, 'Build')
    await later(1000)
    expect(told(page, 'menu')).toEqual([{ Build: 'open' }])
    answer({ kept: { Work: 'open' }, everywhere: { folded: 'yes' } })
    await settled()
    expect(isOpen(page, 'Work', 'Build')).toEqual([false, true]) // nothing opens under its reader's hand
  })
  it('stays folded though the menu of a level, asked for before, says that it was not', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', { ...ANSWERS, '/api/levels/borealis/screens/menu': () => new Promise((done) => { answer = done }) })
    await page.press('Alt+3')
    await page.press('Ctrl+\\')
    await later(1000)
    expect(told(page, 'everywhere')).toEqual([{ folded: 'yes' }])
    answer({ kept: {}, everywhere: {} })
    await settled()
    expect([location.pathname, page.all('nav')]).toEqual(['/l/borealis/runs', []])
  })
  it('of a console that can’t say is as it is by default, and is not asked for with each page', async () => {
    const page = await open('/l/acme/runs', { ...ANSWERS, '/api/levels/acme/screens/menu': refused(500, 'INTERNAL', 'no', 'Look.') })
    expect(isOpen(page, 'Home', 'Operations', 'Recent')).toEqual([false, true, true])
    await page.click(page.the('nav a', 'Vault'))
    await page.click(page.the('nav a', 'Runs and jobs'))
    expect(isOpen(page, 'Home', 'Operations', 'Recent')).toEqual([false, true, true])
    expect(page.of('/screens/menu')).toHaveLength(1)
  })
  it('of a level is its own, and Global’s has nothing to leave', async () => {
    const page = await open('/l/acme/runs', {})
    await turn(page, 'Home')
    await page.press('Alt+3')
    expect(isOpen(page, 'Home')).toEqual([false])
    await turn(page, 'Build')
    await page.press('Alt+0')
    expect(page.all('nav details')).toEqual([])
    await later(1000)
    const sent = page.asked.filter(({ method, path }) => method === 'POST' && path.includes('/screens/')).map(({ path, body }) => [path.replace('/api/levels/', ''), body])
    expect(sent).toEqual([['acme/screens/menu', { changed: { Home: 'open' } }], ['borealis/screens/menu', { changed: { Build: 'open' } }]])
    await page.press('Alt+2')
    expect(isOpen(page, 'Home', 'Build')).toEqual([true, false])
  })
  // an older toft kept what was closed, as its groups were open by default
  it.each([{ 'Safety and admin': 'shut' }, {}])('has the group of the screen one is on open, unless its reader closes it there: left as %j', async (left) => {
    const page = await open('/l/acme/vault', { '/api/levels/acme/screens/menu': { kept: left, everywhere: {} } })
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
    await page.click(page.button('Menu'))
    expect(page.all('nav')).toHaveLength(1)
    page.the('nav a', 'Vault').focus()
    await page.click(page.button('Fold the menu'))
    expect(document.activeElement).toBe(page.the('main', ''))
    await later(1000)
    expect(page.of('/personal/screens/everywhere', 'POST').at(-1)?.body).toEqual({ changed: { folded: 'yes' } })
  })
  it('is folded from the first moment when it was left so', async () => {
    for (const [address, menu] of [['/l/borealis/runs', 'borealis/screens/menu'], ['/global', 'personal/screens/everywhere']] as const) {
      const folded = { folded: 'yes' }
      const page = await open(address, { [`/api/levels/${menu}`]: address === '/global' ? { kept: folded, names: {}, gone: [] } : { kept: {}, everywhere: folded } })
      expect(page.all('nav')).toEqual([])
      close()
    }
  })
})
