// Screen 4: search on a page of its own, with filters, and the operations that match too.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, later, open, refused, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const [FIRST] = REAL.search.artifacts
const hit = (name: string, more = {}) => ({ ...FIRST, id: `ID-${name}`, name, snippet: '', ...more })
const ANSWERS: Answers = { [`${LEVEL}/search`]: REAL.search, [`${LEVEL}/commands`]: { operations: REAL.operations } }
type Page = Awaited<ReturnType<typeof open>>
const search = (text = '', more: Answers = {}, filters = '') => open(`/l/acme/search${filters}`, { ...ANSWERS, ...more }, { text })
const names = (page: Page) => page.all('.result-name').map((e) => e.textContent)
const operations = (page: Page) => page.all('.commands a').map((e) => e.getAttribute('href')?.split('/').pop())
const looked = () => document.querySelector<HTMLInputElement>('main input[type=search]')?.value
const said = (page: Page) => page.the('main [role=status]', '').textContent

describe('the search page', () => {
  it('shows each match with its type, its stage, where it is and why it matched', async () => {
    const page = await search('sales')
    expect(page.of('/search').map((a) => a.query)).toEqual([{ text: 'sales', limit: '200', part: 'true' }]) // once
    const [card] = page.all('.result')
    expect(card?.textContent).toContain('building')
    expect(card?.textContent).toContain('acme')
    expect(card?.querySelector('.snippet')?.textContent).toBe('What the <b>sales</b> reports are made of.')
    expect(page.all('.result b')).toEqual([]) // a description's HTML is text
    expect(page.all('.result mark').map((e) => e.textContent)).toEqual(['sales', 'sales'])
    expect(page.link('sales').getAttribute('href')).toBe('/l/acme/storage/scopes/sales')
    expect(said(page)).toContain('1 of 1 results at acme')
  })
  it('leads to the page made for what it found: a document’s, a task’s, a scope’s', async () => {
    const page = await search('x', { [`${LEVEL}/search`]: { artifacts: ['document', 'task', 'scope'].map((type) => hit(type, { type })), more: false } })
    expect(page.all('.result-name').map((e) => e.getAttribute('href'))).toEqual(['/l/acme/documents/ID-document', '/l/acme/tasks/ID-task', '/l/acme/storage/scopes/scope'])
  })
  it('narrows by a filter, and says how many each other value has', async () => {
    const all = [hit('a'), hit('b', { type: 'lake', stage: null }), hit('c', { type: 'lake', level: 'personal', read_only: true })]
    const page = await search('x', { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: all.filter((one) => !query.type || one.type === query.type), more: false }) })
    expect(names(page)).toEqual(['a', 'b', 'c'])
    await page.click(page.the('[aria-label=Filters] [aria-label=Type] label', 'lake'))
    expect(names(page)).toEqual(['b', 'c'])
    expect(page.the('[aria-label=Filters] [aria-label=Type] label', 'scope').textContent).toContain('1')
    expect(said(page)).toContain('2 of 3 results')
    expect(page.of('/search')).toHaveLength(2) // what matches without it was asked for already
    await page.press('Alt+X')
    expect(names(page)).toEqual(['a', 'b', 'c'])
    expect([location.search, looked()]).toEqual(['', 'x'])
  })
  it('a page that opens with a filter knows what matches without it too', async () => {
    const page = await search('x', { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: query.type ? [hit('b', { type: 'lake' })] : [hit('a'), hit('b', { type: 'lake' })], more: false }) }, '?type=lake')
    expect(said(page)).toContain('1 of 2 results')
  })
  it('says that there are more than it shows', async () => {
    const page = await search('x', { [`${LEVEL}/search`]: { artifacts: [hit('a'), hit('b', { stage: null })], more: true } })
    expect(said(page)).toContain('The best 2 results at acme')
    expect(page.the('[aria-label=Filters] [aria-label=Type] label', 'All').textContent).toContain('2+') // a filter may leave more
    expect(page.the('[aria-label=Filters]', '').textContent).toContain('Counted in the best 2')
  })
  it('has the stages in the order an artifact goes through them', async () => {
    const [first, second] = REAL.words.stages.slice(4) // by name they are the other way round
    const page = await search('x', {
      [`${LEVEL}/search`]: { artifacts: [hit('a', { stage: second }), hit('b', { stage: second }), hit('c', { stage: first })], more: false },
      [`${LEVEL}/artifacts/words`]: REAL.words,
    })
    expect(page.all('[aria-label=Filters] [aria-label=Stage] label').map((e) => e.textContent)).toEqual(['All3', `${first}1`, `${second}2`])
  })
  it('sorts the newest first', async () => {
    const page = await search('x', { [`${LEVEL}/search`]: { artifacts: [hit('old', { updated_at: '2026-01-01T00:00:00.000+00:00' }), hit('new', { updated_at: '2026-12-01T00:00:00.000+00:00' })], more: false } })
    expect(names(page)).toEqual(['old', 'new'])
    await page.click(page.the('[aria-label=Sort] label', 'Newest'))
    expect(names(page)).toEqual(['new', 'old'])
  })
  it('lists the operations beside, those that match once there is a text, and only them after a >', async () => {
    const page = await search()
    expect(operations(page)).toHaveLength(REAL.operations.length)
    expect(page.of('/search')).toEqual([])
    await page.type('Search everything', 'e.trash')
    expect(operations(page)).toEqual(['storage.trash'])
    await page.type('Search everything', '> vault')
    expect(operations(page)).toEqual(['vault.export'])
    expect(names(page)).toEqual([])
    expect(page.of('/search').map((a) => a.query.text)).toEqual(['e.trash'])
  })
  it('goes to the screens whose name matches, as Ctrl+K does', async () => {
    const page = await search('runs')
    const [link, ...others] = page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))
    expect([link?.textContent, link?.getAttribute('href'), others]).toEqual(['Go to Runs and jobsscreen 28 · G R', '/l/acme/runs', []])
    await page.fill('Search everything', '>runs')
    await later(1000)
    expect(page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))).toEqual([])
    await page.fill('Search everything', '')
    await later(1000)
    expect(page.all('.commands a').filter((e) => e.textContent?.startsWith('Go to'))).toEqual([])
  })
  it('an answer that comes late never takes the place of a newer one', async () => {
    const waiting: Record<string, () => void> = {}
    const page = await search('', { [`${LEVEL}/search`]: ({ query }: Asked) => new Promise((done) => {
      waiting[String(query.text)] = () => done({ artifacts: [hit(`${query.text}-found`)], more: false })
    }) })
    await page.type('Search everything', 'or')
    expect(said(page)).toBe('Looking…')
    await page.type('Search everything', 'orders')
    waiting.orders?.()
    await settled()
    waiting.or?.()
    await settled()
    expect(names(page)).toEqual(['orders-found'])
  })
  it('says that nothing matches, and why', async () => {
    const none = { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: query.type ? [] : [hit('a')], more: false }) }
    const page = await search('x', none, '?type=lake')
    expect(page.the('.empty', '').textContent).toContain('Nothing matches with these filters')
    close()
    const other = await search('zzz', { [`${LEVEL}/search`]: { artifacts: [], more: false } })
    await later(1000)
    expect(other.the('.empty', '').textContent).toContain('Nothing at acme contains “zzz”')
  })
  it('says a failure with its fix, not that nothing matches', async () => {
    const page = await search('x', { [`${LEVEL}/search`]: refused(400, 'INVALID_PARAMS', 'no', 'Type less.') })
    expect(page.the('[role=alert]', '').textContent).toContain('Type less.')
    expect(page.all('.empty')).toEqual([])
  })
  it('back gives the results that were there at once', async () => {
    const page = await search('sales')
    await page.click(page.link('sales'))
    page.answers[`${LEVEL}/search`] = () => new Promise(() => undefined)
    await page.press('Alt+ArrowLeft')
    expect(names(page)).toEqual(['sales'])
  })
})

describe('looks into more than names', () => {
  const { sql: inSql, tasks, columns: inColumns, closest } = REAL.elsewhere
  const sql = { ...inSql, artifacts: inSql.artifacts.map((one) => ({ ...one, id: `Q-${one.id}` })) } // each answer counts its ids from 0
  const columns = { ...inColumns, artifacts: inColumns.artifacts.map((one) => ({ ...one, id: `personal:L-${one.id}` })) }
  const DEEP: Answers = {
    [`${LEVEL}/search`]: { artifacts: [hit('sales'), hit('rates', { id: sql.artifacts[1]?.id, type: 'query' })], more: false }, [`${LEVEL}/search/sql`]: { ...sql, more: false },
    [`${LEVEL}/search/tasks`]: { ...tasks, more: false }, [`${LEVEL}/search/columns`]: columns,
  }
  const heads = (page: Page) => page.all('.with-aside h2').map((e) => e.textContent).slice(0, -1) // the last one is of the operations
  const choices = (page: Page, name: string) => page.all(`[aria-label=Filters] [aria-label=${name}] label`).map((e) => e.textContent)

  it('the SQL of queries, tasks and the columns of tables, each with where it matched, under what is called so', async () => {
    const page = await search('id', DEEP)
    await later(1000)
    expect(page.asked.filter(({ path }) => path.includes('/search')).map(({ path }) => path.split('/').pop())).toEqual(['search', 'sql', 'tasks', 'columns']) // the names first
    expect(page.of('/search/sql').map(({ query }) => query)).toEqual([{ text: 'id', limit: '200', part: 'true' }])
    expect(heads(page)).toEqual(['Results', 'In the SQL of queries', 'Tasks', 'Tables with such a column'].map((name) => expect.stringContaining(name)))
    expect(names(page)).toEqual(['sales', 'rates', 'invoices', 'refunds', ...tasks.artifacts.map(({ name }) => name), ...columns.artifacts.map(({ name }) => name)])
    expect(page.all('.result').map((e) => e.querySelector('.snippet')?.textContent)).toContain('Line 1: SELECT 1')
    expect(page.the('.result', 'Reply about').textContent).toContain('to chase since Tue 1 Dec')
    expect(page.the('.result', 'personal:diary.days').textContent).toContain('id int64')
    expect(page.link('personal:diary.days').getAttribute('href')).toBe('/l/acme/lakes/personal%3Adiary.days')
    expect(said(page)).toContain('10 of 10 results')
    expect(choices(page, 'Type')).toEqual(['All10', 'lake_table3', 'query3', 'scope1', 'task3'])
  })
  it('and narrows those by the same filters, each of which says what it can’t be of', async () => {
    const page = await search('id', DEEP)
    await later(1000)
    await page.click(page.the('[aria-label=Filters] [aria-label=Type] label', 'task'))
    await later(1000)
    expect(page.of('/search/tasks').map(({ query }) => query)).toContainEqual({ text: 'id', limit: '200', part: 'true', type: 'task' })
    expect(choices(page, 'Type')).toEqual(['All10', 'lake_table3', 'query3', 'scope1', 'task3'])
    close()
    const kind = await search('id', DEEP, '?kind=note')
    await later(1000)
    expect(kind.text).toContain('A query, a task and a table have no kind and no stage')
  })
  it('says of each number at a filter that it may leave more, when one of the three has more', async () => {
    const page = await search('id', { ...DEEP, [`${LEVEL}/search/tasks`]: { ...tasks, more: true } }, '?type=task')
    await later(1000)
    expect(choices(page, 'Type')).toEqual(['All10+', 'lake_table3+', 'query3+', 'scope1+', 'task3+'])
    expect(page.the('[aria-label=Filters]', '').textContent).toContain('Counted in the best 10')
    expect(said(page)).not.toContain(' of 10')
  })
  it('says why a table that toft did not write is gone once a tag or a day is picked', async () => {
    const [one] = columns.artifacts
    const found = ({ query }: Asked) => ({ ...columns, artifacts: query.since ? [] : [{ ...one, id: null, name: 'lake.orders' }] })
    const page = await search('id', { ...DEEP, [`${LEVEL}/search/columns`]: found }, '?since=7d')
    await later(1000)
    expect(names(page)).not.toContain('lake.orders')
    expect(page.text).toContain('1 table that toft did not write has no tags and no day here')
    await page.press('Alt+X')
    await later(1000)
    expect(names(page)).toContain('lake.orders')
    expect(page.text).not.toContain('did not write')
  })
  it('says which it is still looking into, and which it can’t', async () => {
    const page = await search('id', { ...DEEP, [`${LEVEL}/search/sql`]: () => new Promise(() => undefined), [`${LEVEL}/search/tasks`]: refused(500, 'CATALOG_DAMAGED', 'the catalog is damaged', 'Run: toft doctor') })
    await later(1000)
    expect(said(page)).toContain('still looking in the SQL of the queries')
    expect(page.the('main .warnings', '').textContent).toContain('the tasks can’t be looked into: the catalog is damaged')
    expect(names(page)).toContain('personal:diary.days')
  })
  it('offers what is called nearly so when nothing matches', async () => {
    const page = await search('slaes', { [`${LEVEL}/search`]: { artifacts: [], more: false }, [`${LEVEL}/search/closest`]: closest })
    await later(1000)
    expect(page.the('.empty', '').textContent).toContain('Nothing at acme contains “slaes”')
    expect(page.the('.empty', '').textContent).toContain('Called nearly so')
    expect(page.the('.empty a', 'sales').getAttribute('href')).toBe('/l/acme/storage/scopes/sales')
  })
  it('back gives all of it at once', async () => {
    const page = await search('id', DEEP)
    await later(1000)
    const all = names(page)
    await page.click(page.link('invoices'))
    for (const one of ['', '/sql', '/tasks', '/columns']) page.answers[`${LEVEL}/search${one}`] = () => new Promise(() => undefined)
    await page.press('Alt+ArrowLeft')
    expect(names(page)).toEqual(all)
  })
})

describe('what is searched', () => {
  const WORDS = 'zebra crossing'
  afterEach(() => { vi.restoreAllMocks() })
  const FOUND = { [`${LEVEL}/search`]: ({ query }: Asked) => ({ artifacts: query.text ? [hit(`of ${query.text}`), hit('b', { type: 'lake' })] : [], more: false }) }

  it('is in no address, whichever way it is searched', async () => {
    const page = await search('', FOUND)
    const all = addressesSeen()
    await page.type('Search everything', WORDS)
    expect(names(page)).toEqual([`of ${WORDS}`, 'b'])
    await page.click(page.the('[aria-label=Filters] [aria-label=Type] label', 'lake'))
    expect([location.search, looked()]).toEqual(['?type=lake', WORDS])
    await page.press('Alt+A') // in a tab of its own
    expect([location.search, looked()]).toEqual(['?type=lake', WORDS])
    await page.press('Alt+J') // and beside it
    expect(page.all<HTMLInputElement>('input[type=search]').map((e) => e.value)).toEqual([WORDS, WORDS])
    await page.click(page.button('Swap sides'))
    expect(page.all<HTMLInputElement>('input[type=search]').map((e) => e.value)).toEqual([WORDS, WORDS])
    await page.press('Alt+J')
    await page.press('Ctrl+K')
    await page.fill('Search and commands', `${WORDS}s`)
    await later(1000)
    await page.press('Alt+S') // all results
    expect([location.pathname, looked(), page.all('.palette')]).toEqual(['/l/acme/search', `${WORDS}s`, []])
    await page.click(page.link('Global'))
    await page.click(page.the('nav a', 'Search and commands'))
    await page.type('Search every level', WORDS)
    await page.click(page.the('.level', 'borealis'))
    expect([location.pathname, looked()]).toEqual(['/l/borealis/search', WORDS])
    expect(all()).not.toMatch(/zebra|crossing/)
  })
  it('is there again after back, forward and a reload', async () => {
    const page = await search('', FOUND)
    await page.type('Search everything', 'orders')
    await page.click(page.the('[aria-label=Filters] [aria-label=Type] label', 'lake'))
    await page.press('Alt+ArrowLeft')
    expect([location.search, looked()]).toEqual(['', 'orders'])
    await page.press('Alt+ArrowLeft')
    expect([looked(), names(page)]).toEqual(['', []])
    await page.press('Alt+ArrowRight')
    expect([looked(), names(page)]).toEqual(['orders', ['of orders', 'b']])
    const { state } = window.history
    close()
    const again = await open(location.pathname, { ...ANSWERS, ...FOUND }, state.typed)
    expect([looked(), names(again)]).toEqual(['orders', ['of orders', 'b']])
  })
  it('stays when a filter is cleared, and goes when it is cleared itself', async () => {
    const page = await search('x', FOUND, '?type=lake')
    await page.press('Alt+X')
    expect([location.search, looked()]).toEqual(['', 'x'])
    await page.type('Search everything', '')
    expect([looked(), names(page), window.history.state.typed]).toEqual(['', [], {}])
  })
})

it('in Global says how many match in each level, never which', async () => {
  const page = await open('/global/search', {
    '/api/levels/personal/search/matches': { artifacts: 1, more: false }, [`${LEVEL}/search/matches`]: { artifacts: 100, more: true },
    '/api/levels/borealis/search/matches': { artifacts: 0, more: false },
  })
  const levels = () => page.all('.level').map((e) => e.textContent)
  expect(levels()).toEqual(['PersonalSearch there', 'acmeSearch there', 'borealisSearch there'])
  await page.type('Search every level', 'orders')
  expect(levels()).toEqual(['Personal1 match', 'acme100 or more matches', 'borealis0 matches'])
  expect(page.of('/search')).toEqual([])
  expect(page.the('.level', 'acme').getAttribute('href')).toBe('/l/acme/search')
  await page.click(page.the('.level', 'acme'))
  expect([location.pathname, looked()]).toEqual(['/l/acme/search', 'orders'])
})

it('nothing of one level shows in another right after it is left', async () => {
  const page = await search('sales')
  await later(100)
  page.answers['/api/levels/borealis/search'] = () => new Promise(() => undefined)
  await page.press('Alt+3')
  expect(location.pathname).toBe('/l/borealis/search')
  await page.press('Ctrl+K')
  await page.fill('Search and commands', 'sales')
  await later(200)
  expect(page.all('.result, .palette-pick').map((e) => e.textContent).join()).not.toMatch(/scope|acme/)
})
