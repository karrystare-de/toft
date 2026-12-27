// Ctrl+K looks into more than names: the SQL of the queries, the tasks, the columns of the tables. Each
// answers by itself, after the names, and none of them moves a line that stands.
import { afterEach, describe, expect, it } from 'vitest'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, keptByBrowser, later, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const { elsewhere } = REAL
const first = <One>([one]: readonly One[]): One => {
  if (one === undefined) throw new Error('none')
  return one
}
const query = (name: string, more = {}) => ({ ...first(elsewhere.sql.artifacts), id: `Q-${name}`, name, snippet: 'JOIN sales.**orders** o ON o.id = 1', line: 12, ...more })
const task = (name: string, more = {}, its = {}) => ({ ...first(elsewhere.tasks.artifacts), id: `T-${name}`, name, snippet: 'ask about the **orders**', task: { status: 'open', due: null, late: false, ...its }, ...more })
const table = (name: string, more = {}) => ({ ...first(elsewhere.columns.artifacts), id: `L-${name}`, name, level: 'tenant', read_only: false, columns: [{ name: 'orders_id', type: 'int64' }], more_columns: 0, marks: { name: [], columns: ['orders'] }, ...more })
const found = (...artifacts: object[]) => ({ artifacts, more: false })
const columns = (artifacts: object[], more = {}) => ({ ...found(...artifacts), left: 0, lost: 0, at: '2026-12-22T14:55:00Z', ...more })
const ANSWERS: Answers = {
  [`${LEVEL}/search/sql`]: found(query('late rates')), [`${LEVEL}/search/tasks`]: found(task('Call the shop')), [`${LEVEL}/search/columns`]: columns([table('sales.lines')]),
}
type Page = Awaited<ReturnType<typeof open>>
const said = (elements: Element[]) => elements.map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
/** All but the last line, which is always a new note (`begins.test.ts`). */
const lines = (page: Page) => said(page.all('.palette-list [role=option]'))
const groups = (page: Page) => said(page.all('.palette-group'))
const marked = (page: Page) => said(page.all('.palette [aria-selected=true]')).join()
const at = () => decodeURIComponent(location.pathname)
const asksOf = (page: Page) => ['sql', 'tasks', 'columns'].map((one) => page.of(`/search/${one}`).filter(({ query: { text } }) => text).map(({ query: { text } }) => text).join())
const ALL = 1000 // ms, by when each has answered and been given its time
async function look(page: Page, text: string, ms = ALL): Promise<void> {
  await page.fill('Search and commands', text)
  await later(ms)
}
async function box(answers: Answers = {}, address = '/l/acme/runs'): Promise<Page> {
  const page = await open(address, { ...ANSWERS, ...answers })
  await page.press('Ctrl+K')
  return page
}
/** Answers of these that come when the test says so. */
function held(...ends: string[]) {
  return heldOf(ANSWERS, ...ends)
}
function heldOf(all: Answers, ...ends: string[]) {
  const waiting: [string, () => void][] = []
  const answers: Answers = Object.fromEntries(ends.map((end) => [`${LEVEL}/${end}`, () => new Promise((done) => { waiting.push([end, () => done(all[`${LEVEL}/${end}`] ?? found())]) })]))
  return {
    answers,
    now: async (end: string) => {
      for (const [of, done] of waiting.splice(0)) if (of === end) done(); else waiting.push([of, done])
      await settled()
    },
  }
}

it('shows the line of the SQL, how far a task is and what a column holds, with what matched, and opens each', async () => {
  const page = await box()
  await look(page, 'orders')
  expect(groups(page)).toEqual(['In the SQL of queries', 'Tasks', 'Tables in the lakes as of 15:55'].map((name) => expect.stringContaining(name.split(' as of')[0] ?? '')))
  expect(lines(page)).toEqual([
    expect.stringMatching(/^late rates ?Line 12: JOIN sales\.orders o ON o\.id = 1 ?query$/),
    expect.stringMatching(/^Call the shop ?ask about the orders ?task$/),
    expect.stringMatching(/^sales\.lines ?orders_id int64 ?table$/),
  ])
  expect(said(page.all('.palette mark'))).toEqual(['orders', 'orders', 'orders'])
  expect(marked(page)).toContain('late rates')
  for (const [step, address] of [[0, '/l/acme/queries/late rates'], [1, '/l/acme/tasks/T-Call the shop'], [2, '/l/acme/lakes/sales.lines']] as const) {
    if (step) {
      await page.press('Ctrl+K')
      await look(page, 'orders')
    }
    for (let i = 0; i < step; i += 1) await page.press('ArrowDown')
    await page.press('Enter')
    expect(at()).toBe(address)
  }
})
it('says when a task is due, that one is over, and what a table has besides', async () => {
  const page = await box({
    [`${LEVEL}/search/tasks`]: found(task('A', {}, { due: '2026-12-19', late: true }), task('B', {}, { due: '2026-12-23' }), task('C', { snippet: '' }, { status: 'waiting' }), task('D', {}, { status: 'done', due: '2026-12-01' })),
    [`${LEVEL}/search/columns`]: columns([table('sales.lines', { more_columns: 2 }), table('raw.orders', { id: null, columns: [{ name: 'orders', type: 'string' }, { name: 'orders_at', type: 'timestamp' }] })], { left: 0, lost: 1 }),
  })
  await look(page, 'orders')
  expect(said(page.all('.palette-list .palette-hint'))).toEqual(['query', 'task · 3 days late', 'task · tomorrow', 'task · waiting', 'task · done', 'table', 'table · no artifact'])
  expect(lines(page).at(-2)).toContain('orders_id int64 and 2 more')
  expect(lines(page).at(-1)).toContain('orders string · orders_at timestamp')
  expect(groups(page).at(-1)).toContain('1 table can’t be read')
  while (!marked(page).includes('raw.orders')) await page.press('ArrowUp')
  await page.press('Enter')
  expect(at()).toBe('/l/acme/lakes/raw.orders') // no artifact, but a table
})
it('says of a table that toft did not write what it has, that it has no artifact, and leads to its page', async () => {
  const odd = table('raw.orders', { id: null, snippet: '', columns: [{ name: 'id', type: 'int64' }, { name: 'day', type: 'date' }], more_columns: 3 })
  const none = { [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([odd]) }
  const page = await box(none)
  await look(page, 'raw.orders')
  expect(groups(page)).toEqual([expect.stringMatching(/^Tables in the lakes/)])
  expect(lines(page)).toEqual([expect.stringMatching(/^raw\.orders ?id int64 · day date and 3 more ?table · no artifact$/)])
  await page.press('Enter')
  expect(at()).toBe('/l/acme/lakes/raw.orders')
  close()
  const other = await open('/l/acme/search', { ...ANSWERS, ...none }, { text: 'raw.orders' })
  await later(1500)
  expect(said(other.all('main .result'))).toEqual([expect.stringMatching(/^raw\.orders ?lake_table ?no artifact.*id int64 · day date and 3 more$/)])
})
it('marks what was found of a word that was pasted with its signs', async () => {
  const its = { marks: { name: ['sales'], columns: ['orders_id'] } }
  const page = await box({ [`${LEVEL}/search/sql`]: found(query('orders_id by hand', { snippet: '' })), [`${LEVEL}/search/columns`]: columns([table('sales.lines', its)]) })
  await look(page, '"orders_id",')
  expect(said(page.all('.palette mark')).filter((one) => one === 'orders_id')).toHaveLength(2) // the query’s name, and the column
  await look(page, '"sales"."orders_id"')
  expect(said(page.all('.palette mark'))).toEqual(expect.arrayContaining(['sales', 'orders_id']))
})
it('marks in a table what the server found it by, and no letter of an alias', async () => {
  const its = { columns: [{ name: 'customer_id', type: 'int64' }, { name: 'order_day', type: 'date' }], marks: { name: [], columns: ['customer_id'] } }
  const answers = { [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([table('sales.orders', its)]) }
  for (const isBox of [true, false]) {
    const page = isBox ? await box(answers) : await open('/l/acme/search', { ...ANSWERS, ...answers }, { text: 'o.customer_id' })
    if (isBox) await page.fill('Search and commands', 'o.customer_id')
    await later(1500)
    expect(said(page.all(isBox ? '.palette mark' : 'main .result mark'))).toEqual(['customer_id'])
    close()
  }
})
it('marks personal’s, which open as personal’s', async () => {
  const theirs = { level: 'personal', read_only: true }
  const page = await box({
    [`${LEVEL}/search/sql`]: found(query('personal:late rates', { ...theirs, id: 'personal:Q' })), [`${LEVEL}/search/tasks`]: found(task('personal:Call', { ...theirs, id: 'personal:T' })),
    [`${LEVEL}/search/columns`]: columns([table('personal:mine.budget', { ...theirs, id: null })]),
  })
  for (const [step, address] of [[1, '/l/acme/queries/personal:late rates'], [2, '/l/acme/tasks/personal:T'], [3, '/l/acme/lakes/personal:mine.budget']] as const) {
    if (step > 1) await page.press('Ctrl+K')
    await look(page, 'orders')
    expect(lines(page).filter((line) => line.startsWith('personal:'))).toHaveLength(3)
    for (let i = 1; i < step; i += 1) await page.press('ArrowDown')
    await page.press('Enter')
    expect(at()).toBe(address)
  }
})
it('does not show again what was found by its name', async () => {
  const page = await box({ [`${LEVEL}/search`]: found({ ...first(REAL.search.artifacts), id: 'Q-late rates', type: 'query', name: 'late rates', snippet: 'late rates' }) })
  await look(page, 'rates')
  expect(lines(page).filter((line) => line.startsWith('late rates'))).toHaveLength(1)
  expect(groups(page)).not.toContain('In the SQL of queries')
})

describe('asks', () => {
  it('for the names first, as fast as ever, and for the rest once a text stands', async () => {
    const { answers, now } = held('search')
    const page = await box(answers)
    await page.fill('Search and commands', 'ord')
    await later(80)
    expect([page.of('/search').length, asksOf(page)]).toEqual([1, ['', '', '']])
    await later(400)
    expect(asksOf(page)).toEqual(['', '', '']) // the names are still looked for
    await now('search')
    await later(10)
    expect(asksOf(page)).toEqual(['ord', 'ord', 'ord'])
  })
  it('for the rest of none that is typed on, and of the last one once', async () => {
    const page = await box()
    for (const text of ['or', 'ord', 'orde', 'orders']) await look(page, text, 200)
    expect(asksOf(page)).toEqual(['', '', ''])
    await later(ALL)
    expect(asksOf(page)).toEqual(['orders', 'orders', 'orders'])
    expect(page.of('/search/sql').map(({ query: asked }) => asked)).toEqual([{ text: 'orders', part: 'true', limit: '4' }])
  })
  it('for the rest too when the names take long, or can’t be looked for', async () => {
    const { answers } = held('search')
    const page = await box(answers)
    await look(page, 'orders', 2000)
    expect(lines(page)).toHaveLength(3)
    expect(marked(page)).toBe('') // a name may still come above them
    close()
    const broken = await box({ [`${LEVEL}/search`]: refused(503, 'LEVEL_BUSY', 'another call runs', 'Wait.') })
    await look(broken, 'orders')
    expect(lines(broken)).toHaveLength(3)
    expect(marked(broken)).toContain('late rates')
  })
  it('for none of it after one letter, after a >, or in Global', async () => {
    const page = await box()
    for (const text of ['o', '> orders', ' o ']) await look(page, text)
    expect(asksOf(page)).toEqual(['', '', ''])
    close()
    const across = await box({}, '/global')
    await look(across, 'orders')
    expect(across.asked.filter(({ path }) => /search\/(sql|tasks|columns|closest)$/.test(path))).toEqual([])
  })
  it('for the columns as it opens, so that they are known by the time a word is typed, and no more once it is', async () => {
    let left = 100
    const page = await box({ [`${LEVEL}/search/columns`]: () => { left -= 10; return columns([], { left }) } })
    expect(page.of('/search/columns')[0]?.query).toEqual({}) // with no text it only looks
    await later(400)
    const { length } = page.of('/search/columns')
    expect(length).toBeGreaterThan(2)
    await page.fill('Search and commands', 'vaul')
    await later(100)
    expect(page.of('/search/columns')).toHaveLength(length)
  })
  it('in no address, and in no step of the browser’s history', async () => {
    const seen = addressesSeen()
    const page = await box()
    await look(page, 'orders of the merger')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/queries/late rates')
    expect(seen() + keptByBrowser()).not.toContain('merger')
  })
})

describe('one that is slow', () => {
  it('waits a moment for the others, so that they stand in one order whichever came first', async () => {
    const { answers, now } = held('search/sql', 'search/tasks', 'search/columns')
    const page = await box(answers)
    await now('search/columns') // as it opened
    await look(page, 'orders', 300)
    await now('search/columns')
    await now('search/tasks')
    expect(lines(page)).toEqual([])
    expect(marked(page)).toBe('')
    await now('search/sql')
    expect(lines(page).map((line) => line.split(' ')[0])).toEqual(['late', 'Call', 'sales.linesorders_id'].map((name) => expect.stringContaining(name.slice(0, 4))))
    expect(marked(page)).toContain('late rates')
  })
  it('holds nobody up, stands under what was there, and moves nothing', async () => {
    const { answers, now } = held('search/sql')
    const page = await box(answers)
    await look(page, 'orders')
    expect(lines(page)).toHaveLength(2)
    expect(marked(page)).toContain('Call the shop')
    expect(page.the('.palette', '').textContent).toContain('Still looking in the SQL of the queries')
    await now('search/sql')
    expect(lines(page).map((line) => line.slice(0, 4))).toEqual(['Call', 'sale', 'late'])
    expect(marked(page)).toContain('Call the shop')
    expect(page.the('.palette', '').textContent).not.toContain('Still looking')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/tasks/T-Call the shop')
  })
  it('leaves nothing of an earlier text', async () => {
    const { answers, now } = held('search/sql')
    const page = await box(answers)
    await look(page, 'orders')
    await look(page, 'orders x', 0)
    expect(lines(page)).toEqual([]) // nor do the old ones wait for the new
    await now('search/sql')
    await later(100)
    expect(lines(page).join()).not.toContain('late rates')
  })
  it('of which some is known grows under itself while it is last, and moves nobody', async () => {
    const { answers: slow, now } = held('search/sql')
    let left = 3
    const page = await box({ ...slow, [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: () => {
      left = Math.max(0, left - 1)
      return columns([table('a.last'), ...(left < 2 ? [table('a.first')] : [])].reverse(), { left })
    } })
    left = 3
    await look(page, 'orders', 200)
    left = 3
    await later(400)
    const [one] = lines(page)
    expect(one).toContain('a.last')
    await later(ALL)
    expect(lines(page).map((line) => line.slice(0, 6))).toEqual(['a.last', 'a.firs'])
    expect(marked(page)).toContain('a.last')
    await now('search/sql')
    expect(lines(page).map((line) => line.slice(0, 4))).toEqual(['a.la', 'a.fi', 'late'])
  })
  /** The columns as the server tells of them, look by look: of each, the tables known by then and how many are left. */
  const looks = (...told: [string[], number | null][]) => {
    let at = 0
    return ({ query: { text } }: Asked) => {
      const [names, left] = told[text ? Math.min(at++, told.length - 1) : told.length - 1] ?? [[], 0]
      return columns(text ? names.map((name) => table(name)) : [], { left, at: null })
    }
  }
  it('is asked again until the server says that it is done, though another page is the one that looks', async () => {
    const page = await box({ [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: looks([[], null], [[], 5], [[], 5], [[], 5], [['a.first'], 2], [['a.first', 'a.last'], 0]) })
    await look(page, 'orders', 500)
    expect(page.the('.palette', '').textContent).toContain('Still looking in the tables’ columns')
    expect(page.the('.palette', '').textContent).not.toMatch(/Nothing matches|Called nearly so/)
    await page.press('Enter') // which waits for the first that comes
    await later(1200)
    expect(at()).toBe('/l/acme/lakes/a.first')
    close()
    const again = await box({ [`${LEVEL}/search/columns`]: looks([[], null], [[], 5], [[], 5], [[], 5], [['a.first'], 2], [['a.first', 'a.last'], 0]) })
    await look(again, 'orders', 2000)
    expect(lines(again).map((line) => line.slice(0, 6))).toEqual(['late r', 'Call t', 'a.firs', 'a.last'])
    expect(again.the('.palette', '').textContent).not.toContain('Still looking')
  })
  it('says that nothing matches once every table was looked into, and not before they are listed', async () => {
    const none = { [`${LEVEL}/search`]: found(), [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found() }
    const all = () => looks(...Array.from({ length: 8 }, (): [string[], null] => [[], null]), [[], 0])
    for (const isBox of [true, false]) {
      const answers = { ...none, [`${LEVEL}/search/columns`]: all() }
      const page = isBox ? await box(answers) : await open('/l/acme/search', { ...ANSWERS, ...answers }, { text: 'zzz' })
      const where = isBox ? '.palette' : 'main'
      if (isBox) await page.fill('Search and commands', 'zzz')
      await later(500)
      expect(page.the(where, '').textContent).toMatch(/[Ss]till looking in the tables’ columns/)
      expect(page.the(where, '').textContent).not.toContain('Nothing')
      await later(1500)
      expect(page.the(where, '').textContent).toMatch(/Nothing (matches|at acme contains)/)
      close()
    }
  })
  it('that knew a part of the tables shows the rest under what came meanwhile, and moves no line', async () => {
    const told: Parameters<typeof looks> = [...[9, 8, 7, 6, 5, 4].map((left): [string[], number] => [['a.1', 'a.2'], left]), [['a.0', 'a.1', 'a.3'], 3], [['a.0', 'a.1', 'a.3', 'a.4'], 0]]
    for (const isBox of [true, false]) {
      const { answers: slow, now } = held('search/tasks')
      const answers = { ...slow, [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/columns`]: looks(...told) }
      const page = isBox ? await box(answers) : await open('/l/acme/search', { ...ANSWERS, ...answers }, { text: 'orders' })
      const names = () => said(page.all(isBox ? '.palette-list [role=option]' : 'main .result')).map((line) => /^a\.\d|^Call/.exec(line)?.[0]).filter(Boolean)
      if (isBox) await page.fill('Search and commands', 'orders')
      for (let i = 0; i < 40 && names().length < 2; i += 1) await later(20)
      expect(names()).toEqual(['a.1', 'a.2'])
      await now('search/tasks')
      expect(names()).toEqual(['a.1', 'a.2', 'Call'])
      await later(1500)
      // four of a kind in the box: a better one that comes later pushes none away
      expect(names()).toEqual(['a.1', 'a.2', 'Call', ...(isBox ? ['a.0', 'a.3'] : ['a.0', 'a.3', 'a.4'])])
      const heads = said(isBox ? page.all('.palette-group') : page.all('main h2'))
      expect(heads.filter((head) => /in the lakes/.test(head))).toEqual([expect.stringMatching(/^Tables/), expect.stringMatching(/^More tables/)])
      close()
    }
  })
  it('says what it does while nothing else is there, and Enter then opens the first that comes', async () => {
    const { answers, now } = held('search/sql', 'search/tasks', 'search/columns')
    const page = await box(answers)
    await look(page, 'orders')
    expect(page.the('.palette', '').textContent).toContain('Still looking in the SQL of the queries, the tasks and the tables’ columns')
    expect(page.the('.palette', '').textContent).not.toContain('Nothing matches')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/runs')
    await now('search/tasks')
    expect(at()).toBe('/l/acme/tasks/T-Call the shop')
  })
})

describe('an Enter from before all is there', () => {
  const none = { [`${LEVEL}/search`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([]) }
  it('opens what is found in the SQL alone, though the names had not answered yet', async () => {
    const { answers, now } = heldOf({ ...ANSWERS, ...none }, 'search', 'search/sql')
    const page = await box({ ...none, ...answers })
    await look(page, 'orders', 100)
    await page.press('Enter')
    await now('search') // there is nothing called so, and the rest is still to come
    await later(500)
    expect(at()).toBe('/l/acme/runs')
    await now('search/sql')
    expect(at()).toBe('/l/acme/queries/late rates')
  })
  it('opens nothing once something else is typed', async () => {
    const { answers, now } = heldOf({ [`${LEVEL}/search`]: { ...REAL.search, more: false } }, 'search')
    const page = await box(answers)
    await look(page, 'sal', 100)
    await page.press('Enter')
    await look(page, 'sales', 200)
    await now('search')
    await later(ALL)
    expect([at(), page.all('dialog.palette').length]).toEqual(['/l/acme/runs', 1])
    expect(marked(page)).toContain('sales') // which the next Enter opens
  })
})

describe('one that fails', () => {
  it('is named, with its fix, and the others show', async () => {
    const page = await box({ [`${LEVEL}/search/tasks`]: refused(500, 'CATALOG_DAMAGED', 'the catalog of work is damaged', 'Run: toft doctor') })
    await look(page, 'orders')
    expect(lines(page).map((line) => line.slice(0, 4))).toEqual(['late', 'sale'])
    expect(marked(page)).toContain('late rates')
    const besides = page.the('.palette-besides', '').textContent
    expect(besides).toContain('the tasks can’t be looked into: the catalog of work is damaged')
    expect(besides).toContain('Run: toft doctor')
    await look(page, '')
    expect(page.all('.palette-besides')).toEqual([])
  })
  it('makes no “nothing matches” of what could not be looked into, there and on the page', async () => {
    const none = { artifacts: [], more: false }
    const stale = refused(500, 'SEARCH_INDEX_STALE', 'the search index of queries is damaged', 'Run: toft query doctor --repair')
    const answers: Answers = { [`${LEVEL}/search`]: none, [`${LEVEL}/search/tasks`]: none, [`${LEVEL}/search/columns`]: { ...none, left: 0 }, [`${LEVEL}/search/sql`]: stale }
    const page = await box(answers)
    await look(page, 'zzz')
    expect(page.the('.palette-none', '').textContent).toContain('Nothing that could be looked into matches “zzz”')
    expect(page.the('.palette-besides', '').textContent).toContain('Run: toft query doctor --repair')
    close()
    const other = await open('/l/acme/search', answers, { text: 'zzz' })
    await later(1500)
    expect(other.the('main', '').textContent).toContain('Nothing that could be looked into at acme contains “zzz”')
    expect(other.the('main', '').textContent).toContain('Run: toft query doctor --repair')
    const less = { ...none, warnings: [{ code: 'SEARCH_INDEX_STALE', message: 'this list is without the documents', hint: 'Run: toft docs doctor --repair', category: 'resource' }] }
    for (const [names, says] of [[none, true], [less, false]] as const) {
      close()
      const page = await open('/l/acme/search', { ...ANSWERS, [`${LEVEL}/search`]: names }, { text: 'orders' })
      await later(1500)
      expect(page.the('main', '').textContent).toContain('late rates')
      expect(page.the('main', '').textContent?.includes('Nothing is called so, and no document says it')).toBe(says)
    }
    close()
    const whole = await box({ ...answers, [`${LEVEL}/search/sql`]: none })
    await look(whole, 'zzz')
    expect(whole.the('.palette-none', '').textContent).toContain('Nothing matches “zzz”')
  })
  it('is named too when only Personal’s is left out of it, in the box and on the page', async () => {
    const warnings = [{ code: 'SEARCH_INDEX_STALE', message: 'personal’s queries are left out: the search index of queries is damaged', hint: 'Run: toft --tenant personal query doctor --repair', category: 'resource' }]
    const answers: Answers = { [`${LEVEL}/search/sql`]: { ...found(query('late rates')), warnings } }
    const page = await box(answers)
    await look(page, 'orders')
    expect(lines(page).join()).toContain('late rates')
    expect(page.the('.palette-besides', '').textContent).toMatch(/personal’s queries are left out.*Run: toft --tenant personal query doctor --repair/)
    await look(page, 'orders x') // which says the same, once
    expect(page.all('.palette-besides li, .palette-besides .warning').length).toBeLessThan(2)
    close()
    const other = await open('/l/acme/search', { ...ANSWERS, ...answers }, { text: 'orders' })
    await later(1500)
    expect(other.the('main', '').textContent).toContain('personal’s queries are left out')
  })
  it('is said by the page, and not by the page under it', async () => {
    const page = await box({ [`${LEVEL}/search/sql`]: refused(500, 'X', 'x', 'y') })
    await look(page, 'orders')
    expect(page.all('main [role=alert]')).toEqual([])
  })
})

describe('nothing found', () => {
  const NONE = { [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([]) }
  const CLOSE = { [`${LEVEL}/search/closest`]: elsewhere.closest }
  it('lets no arrow reach the new note, or what is called nearly so, as long as it still looks', async () => {
    const nearly = { artifacts: [{ ...first(REAL.search.artifacts), id: 'Q-n', type: 'query', name: 'oreders' }] }
    const { answers, now } = heldOf({ ...ANSWERS, [`${LEVEL}/search/closest`]: nearly }, 'search', 'search/sql', 'search/tasks', 'search/columns', 'search/closest')
    for (const key of ['ArrowDown', 'ArrowUp'] as const) {
      const page = await box(answers)
      await look(page, 'orders', 100)
      await page.press(key)
      expect(marked(page)).toBe('')
      await now('search')
      await later(400)
      await page.press(key)
      expect(marked(page)).toBe('')
      await now('search/sql')
      await later(400)
      expect(marked(page)).toContain('late rates') // as if no arrow had been pressed
      for (let i = 0; i < 3; i += 1) await page.press(key)
      expect(marked(page)).toContain('late rates') // the only one there is
      for (const end of ['search/tasks', 'search/columns']) await now(end)
      await page.press('ArrowUp')
      if (key === 'ArrowUp') await page.press('ArrowUp') // past the first
      expect(marked(page)).toMatch(key === 'ArrowUp' ? /^sales\.lines/ : /^New note/)
      close()
    }
    const none = heldOf({ [`${LEVEL}/search/closest`]: nearly }, 'search/closest')
    const page = await box({ [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([]), ...none.answers })
    await look(page, 'orders')
    await page.press('ArrowDown')
    expect(marked(page)).toBe('')
    await none.now('search/closest')
    await page.press('ArrowDown')
    expect(marked(page)).toContain('oreders')
    await page.press('ArrowDown')
    expect(marked(page)).toContain('New note')
  })
  it('says as of when the tables are known, there and on the page, where no head says it and that is a while ago', async () => {
    const some = columns([table('sales.lines')])
    for (const [answer, says] of [
      [columns([], { at: '2026-12-22T14:59:50Z' }), true], [columns([], { at: '2026-12-22T14:59:59Z' }), false],
      [columns([], { at: null }), false], [some, false],
    ] as const) {
      for (const isBox of [true, false]) {
        const answers = { ...NONE, [`${LEVEL}/search/columns`]: answer, ...(says && isBox ? { [`${LEVEL}/search/tasks`]: found(task('Call the shop')) } : {}) }
        const page = isBox ? await box(answers) : await open('/l/acme/search', { ...ANSWERS, ...answers }, { text: 'orders' })
        if (isBox) await page.fill('Search and commands', 'orders')
        await later(1500)
        const { textContent } = page.the(isBox ? '.palette' : 'main', '')
        if (says) expect(textContent).toMatch(/The tables are known as of today \d\d:59: one that was written since is not found yet/)
        else expect(textContent).not.toContain('The tables are known')
        close()
      }
    }
  })
  it('offers what is called nearly so, which only the arrows mark', async () => {
    const page = await box({ ...NONE, ...CLOSE })
    await look(page, 'slaes')
    expect(page.the('.palette', '').textContent).toContain('Nothing matches “slaes”')
    expect(groups(page)).toEqual(['Called nearly so'])
    expect(lines(page)).toEqual([expect.stringContaining('sales')])
    expect(marked(page)).toBe('')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/runs')
    await page.press('ArrowDown')
    expect(marked(page)).toContain('sales')
    await page.press('Enter')
    expect(at()).toBe('/l/acme/storage/scopes/sales')
  })
  it('opens none of these for an Enter that came before', async () => {
    const page = await box({ ...NONE, ...CLOSE })
    await look(page, 'slaes', 0)
    await page.press('Enter')
    await later(ALL)
    expect(lines(page)).toEqual([expect.stringContaining('sales')])
    expect(at()).toBe('/l/acme/runs')
  })
  it('asks for them only then', async () => {
    const page = await box(CLOSE)
    await look(page, 'orders')
    expect(page.of('/search/closest')).toEqual([])
    const { answers, now } = heldOf(NONE, 'search/sql')
    Object.assign(page.answers, { ...NONE, ...answers })
    await look(page, 'orderz')
    expect(page.of('/search/closest')).toEqual([])
    await now('search/sql')
    await later(10)
    expect(page.of('/search/closest').map(({ query: asked }) => asked)).toEqual([{ text: 'orderz' }])
    await look(page, 'vaul')
    expect(page.of('/search/closest')).toHaveLength(1)
  })
  it('says no more when it can’t offer them', async () => {
    const page = await box({ ...NONE, [`${LEVEL}/search/closest`]: refused(500, 'X', 'x', 'y') })
    await look(page, 'slaes')
    expect(page.the('.palette', '').textContent).toContain('Nothing matches “slaes”')
    expect(page.all('[role=alert]')).toEqual([])
  })
})

it('takes no click on what is called nearly so, when that only now came to stand there', async () => {
  const nearly = { artifacts: [{ ...first(REAL.search.artifacts), id: 'Q-n', type: 'query', name: 'late rates' }] }
  const none = { [`${LEVEL}/search`]: found(), [`${LEVEL}/search/sql`]: found(), [`${LEVEL}/search/tasks`]: found(), [`${LEVEL}/search/columns`]: columns([]) }
  const { answers, now } = heldOf({ [`${LEVEL}/search/closest`]: nearly }, 'search/closest')
  const page = await box({ ...none, ...answers })
  await look(page, 'zzyzx')
  await now('search/closest')
  await page.click(page.the('.palette-list [role=option]', 'late rates'))
  expect([at(), page.all('dialog.palette').length]).toEqual(['/l/acme/runs', 1])
  expect(marked(page)).toContain('late rates')
  await later(400)
  await page.click(page.the('.palette-list [role=option]', 'late rates'))
  expect(at()).toBe('/l/acme/queries/late rates')
})
it('takes no click on a line that only now came to stand there', async () => {
  const { answers, now } = held('search/sql')
  const page = await box({ ...answers, [`${LEVEL}/search/tasks`]: ({ query: { text } }: Asked) => (text ? found(task('Call the shop')) : found()) })
  await look(page, 'orders')
  await now('search/sql')
  await page.click(first(page.all('.palette-list [role=option]').slice(-1)))
  expect(at()).toBe('/l/acme/runs')
  expect(marked(page)).toContain('late rates') // it is marked, and says what a further click opens
  await later(500)
  await page.click(first(page.all('.palette-list [role=option]').slice(-1)))
  expect(at()).toBe('/l/acme/queries/late rates')
})
