// Screen 19, Lakes: a level's lakes with their tables, and the page of one table.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { start } from '../src/levels'
import { forgetTyped } from '../src/screens/lakes/contract'
import { forgetFacts } from '../src/screens/lakes/facts'
import { endOf, forgetJobs } from '../src/screens/lakes/jobs'
import type { Answer, Fact, Lake, Last, Summary, Table, Write } from '../src/screens/lakes/shapes'
import type { Form } from '../src/screens/search/form'
import { REAL } from './answers'
import { type Answers, type Asked, callOf, callsTold, close, focused, later, madeBy, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(() => {
  close()
  forgetFacts()
  forgetJobs()
  forgetTyped()
})
const said = REAL.lakes
const AT = '/api/levels/acme'
const all = said.facts.tables
const [LAKE, SPARE, MINE] = said.list.lakes as [Lake, Lake, Lake]
const [, , FACT] = all as [Fact, Fact, Fact]
const [ID] = said.summary.columns as [Summary, Summary]
const factsOf = (tables: Fact[]) => ({ body }: Asked) => {
  const { tables: names, marks } = body as { tables: string[]; marks: string[] }
  return {
    tables: names.flatMap((name, at) => {
      const found = tables.find(({ table }) => table === name)
      return !found ? [] : found.mark === marks[at] ? { table: name, mark: found.mark, same: true } : found
    }),
    left: [],
  }
}
const LIST: Answers = { [`${AT}/lakes`]: said.list, [`POST ${AT}/lakes/facts`]: factsOf(all), [`${AT}/lakes/last`]: said.last }
/** A table of the tenant, whose name is another where the answers were made. */
const own = (name: keyof typeof said.table): Table => ({ ...said.table[name], level: said.table[name].level === 'personal' ? 'personal' : 'acme' })
const ORDERS = own('sales.orders')
const CHECKED = own('sales.checked')
const LOOSE = own('sales.loose')
const BUDGET = said.table['personal:mine.budget']
const pathOf = (name: string) => `${AT}/lakes/table/${encodeURIComponent(name)}`
const addressOf = (name: string) => `/l/acme/lakes/${encodeURIComponent(name)}`
/** A table's page, which answers `same` to who has its mark. */
const pageOf = (table: Table, more: Answers = {}): Answers => ({
  [pathOf(table.table)]: ({ query }: Asked) => (query.mark === table.mark ? { same: true, archived_lakes: table.archived_lakes } : table),
  [`${pathOf(table.table)}/history`]: said.history, [`${pathOf(table.table)}/links`]: said.links, [`${AT}/lakes/last`]: said.last, ...more,
})
const show = (table: Table, more: Answers = {}, query = '') => open(addressOf(table.table) + query, pageOf(table, more))
const textOf = (element: Element | undefined | null) => (element?.textContent ?? '').replace(/\s+/g, ' ').trim()
const rowsOf = (page: ShownPage, table: string) => page.all(`table[aria-label="${table}"] tbody tr`).map(textOf)
/** A write that the contract refused, after every version that the answers have. */
const write = (more: Partial<Write> = {}): Write => ({
  run_id: 'W', operation: 'dataset.write', status: 'failed', started_at: '2030-12-22T14:30:00.000+00:00', finished_at: '2030-12-22T14:30:09.000+00:00',
  opened_by: 'notebook', parent_operation: null, refused: true, contract_id: null, mode: 'append', broken: '1:2', ...more,
})
const lastOf = ({ table_id: id }: Table, one: Write): Last => ({ writes: { [id]: one }, named: {}, checks: {} })
const NEVER: Last = { writes: {}, named: {}, checks: {} }
const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
const rulesOf = (page: ShownPage) => page.all<HTMLInputElement>('.run-form :is(input, textarea)')[0]?.value
const changes = (page: ShownPage) => page.asked.filter(({ method, path }) => method !== 'GET' && !path.endsWith('/lakes/facts') && !path.endsWith('/visit') && path !== '/api/calls/seen')

// -- the list ------------------------------------------------------------------------------------

describe('the list', () => {
  it('shows each lake with its alias, its classification and its tables, each a link to its page and to its artifact', async () => {
    const page = await open('/l/acme/lakes', LIST)
    expect(page.all('.lake h2').map(textOf)).toEqual(['sales', 'spare', 'personal:mine'])
    const [sales] = page.all('.lake')
    expect(textOf(sales?.querySelector('.class-confidential'))).toBe('confidential')
    expect(textOf(sales)).toContain('6 tables · What the reports read.')
    for (const { table, artifact_id: artifact } of said.list.lakes[0]?.tables ?? []) {
      expect(page.link(`The artifact of ${table}`).getAttribute('href')).toBe(`/l/acme/artifacts/${artifact}`)
      expect(page.all('.lake-tables a.mono').map((a) => a.getAttribute('href'))).toContain(addressOf(table))
    }
    expect(page.text).toContain('6 tables in 2 lakes of acme, and 1 of Personal’s lakes, read-only here.')
    expect(page.text).toContain('Reading this page records no run')
  })
  it('says of each table the first sentence of its note, its trust, its last write and its rows', async () => {
    const page = await open('/l/acme/lakes', LIST)
    const orders = rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.orders'))
    expect(orders).toContain('The web shop\'s <b>orders</b>.')
    expect(orders).not.toContain('One row an order')
    for (const part of ['contract kept', '1 rule', 'from a script', '4']) expect(orders).toContain(part)
    expect(rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.loose'))).toContain('No note yet.no contract')
  })
  it('puts first what needs a look, and says how many do', async () => {
    const page = await open('/l/acme/lakes', LIST)
    const rows = rowsOf(page, 'Tables of sales')
    expect(rows[0]).toMatch(/^sales\.checked.*kept, with warnings3 rules · checked /)
    expect(rows.find((row) => row.startsWith('sales.returns'))).toMatch(/not checked yet1 rule[^ ]/)
    expect(rows.slice(0, 3).find((row) => row.startsWith('sales.customers'))).toContain('last write refused1 rule')
    expect(rows.find((row) => row.startsWith('sales.orders'))).toContain('contract kept1 rule · tested as written')
    expect(rows.findIndex((row) => row.startsWith('sales.odd'))).toBeLessThan(rows.findIndex((row) => row.startsWith('sales.loose')))
    expect(rows.find((row) => row.startsWith('sales.odd'))).toContain('written outside toft')
    expect(page.text).toContain('need a look before you use them.')
  })
  it('records no run, however long it is open, and asks again only of what changed', async () => {
    const page = await open('/l/acme/lakes', LIST)
    await later(60_000)
    expect(changes(page)).toEqual([])
    const [first, ...others] = page.of('/lakes/facts', 'POST')
    expect((first?.body as { marks: string[] }).marks).toEqual(all.map(() => ''))
    expect(others.length).toBeGreaterThan(2)
    for (const { body } of others) expect((body as { marks: string[] }).marks).toEqual(all.map(({ mark }) => mark))
    expect(rowsOf(page, 'Tables of sales')[0]).toContain('sales.checked')
  })
  it.each([
    ['is still asked for', () => new Promise(() => undefined), 'looking…'],
    ['can’t be had', refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.'), 'can’t be told now'],
  ])('says of no table that its contract is kept while run history %s', async (_, answer, word) => {
    const page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes/last`]: answer })
    const rows = rowsOf(page, 'Tables of sales')
    expect(rows).toHaveLength(6)
    for (const row of rows) expect(row).toContain(word)
    expect(rows.join()).not.toMatch(/contract kept|no contract|not checked/)
    for (const kind of ['Contract kept', 'Need a look']) expect(textOf(page.button(kind).querySelector('.count'))).toBe('0')
  })
  it('keeps the words while one answer is missing, and takes them back after a minute without', async () => {
    let busy = false
    const page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes/last`]: () => (busy ? refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') : said.last) })
    const orders = () => rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.orders'))
    busy = true
    await later(20_000)
    expect(orders()).toContain('contract kept')
    await later(60_000)
    expect(orders()).toContain('can’t be told now')
    busy = false
    await later(20_000)
    expect(orders()).toContain('contract kept')
  })
  it('says of personal’s table with a contract that Personal knows how it is', async () => {
    const mine = { ...(all.find(({ table }) => table === BUDGET.table) as Fact), contract: ORDERS.contract }
    const page = await open('/l/acme/lakes', { ...LIST, [`POST ${AT}/lakes/facts`]: factsOf([...all.filter(({ table }) => table !== mine.table), mine]) })
    expect(rowsOf(page, `Tables of ${MINE.alias}`)[0]).toContain('told in Personal1 rule')
  })
  it('stops asking when its reader leaves', async () => {
    const page = await open('/l/acme/lakes', LIST)
    await page.click(page.link('Runs and jobs'))
    const asked = page.of('/lakes').length + page.of('/lakes/facts', 'POST').length
    await later(120_000)
    expect(page.of('/lakes').length + page.of('/lakes/facts', 'POST').length).toBe(asked)
  })
  it('finds a table by its name, its note or a column, and says which column', async () => {
    const page = await open('/l/acme/lakes', LIST)
    await page.type('Find a table or a column', 'RETURNS')
    expect(rowsOf(page, 'Tables of sales')).toHaveLength(1)
    expect(page.all('.lake')).toHaveLength(1) // a lake with no answer is not shown
    await page.type('Find a table or a column', 'web shop')
    expect(rowsOf(page, 'Tables of sales')[0]).toContain('sales.orders')
    await page.type('Find a table or a column', 'stat')
    expect(rowsOf(page, 'Tables of sales')).toHaveLength(6)
    expect(rowsOf(page, 'Tables of sales')[0]).toContain('column status')
  })
  it('keeps what is searched for out of the address, and there for a reader who comes back', async () => {
    const page = await open('/l/acme/lakes', LIST)
    await page.type('Find a table or a column', 'returns')
    expect(window.location.href).not.toContain('returns')
    expect(page.asked.map(({ query }) => JSON.stringify(query)).join()).not.toContain('returns')
    await page.click(page.the('.lake-tables a.mono', 'sales.returns'))
    window.history.back()
    await later(100)
    expect(page.the('input[type=search]', 'Find a table')).toHaveProperty('value', 'returns')
    expect(rowsOf(page, 'Tables of sales')).toHaveLength(1)
  })
  it('shows only those of a kind of trust, with the count of each, and Alt+X clears', async () => {
    const page = await open('/l/acme/lakes', LIST)
    expect(page.button('All').textContent).toContain('7')
    await page.click(page.button('No contract'))
    expect(window.location.search).toBe('?show=none')
    expect(page.all('.lake-tables tbody tr').map(textOf).map((row) => row.split(' ')[0])).toEqual(expect.arrayContaining(['personal:mine.budgetNo']))
    await page.type('Find a table or a column', 'nothing at all')
    expect(page.text).toContain('No tables match these filters')
    await page.press('Alt+X')
    expect(window.location.search).toBe('')
    expect(page.all('.lake-tables tbody tr')).toHaveLength(7)
  })
  it('shows 50 tables of a lake, and more when asked', async () => {
    const tables = Array.from({ length: 300 }, (_, at) => ({ ...FACT, table: `big.t${String(at).padStart(3, '0')}`, mark: `${at}` }))
    const lakes = { lakes: [{ ...LAKE, alias: 'big', tables: tables.map(({ table }) => ({ table, artifact_id: 'A' })) }], more: 12 }
    const page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes`]: lakes, [`POST ${AT}/lakes/facts`]: factsOf(tables) })
    expect(page.of('/lakes/facts', 'POST').map(({ body }) => (body as { tables: string[] }).tables.length)).toEqual([200, 100])
    expect(rowsOf(page, 'Tables of big')).toHaveLength(50)
    expect(page.text).toContain('50 of 300 shown')
    await page.click(page.button('More tables of big'))
    expect(rowsOf(page, 'Tables of big')).toHaveLength(250)
    expect(page.text).toContain('12 more tables are not on this page')
  })
  it('asks at once for the tables that an answer had no time for', async () => {
    let first = true
    const page = await open('/l/acme/lakes', {
      ...LIST, [`POST ${AT}/lakes/facts`]: (asked: Asked) => {
        const answer = factsOf(all)(asked)
        if (!first) return answer
        first = false
        return { tables: answer.tables.slice(0, 2), left: all.slice(2).map(({ table }) => table) }
      },
    })
    expect(page.of('/lakes/facts', 'POST')).toHaveLength(2)
    expect(rowsOf(page, 'Tables of sales').join(' ')).not.toContain('…')
  })
  it('asks no more at once when an answer told of no table', async () => {
    const page = await open('/l/acme/lakes', { ...LIST, [`POST ${AT}/lakes/facts`]: { tables: [], left: all.map(({ table }) => table) } })
    expect(page.of('/lakes/facts', 'POST')).toHaveLength(1)
    await later(15_100)
    expect(page.of('/lakes/facts', 'POST')).toHaveLength(2)
  })
  it('knows nothing of a table that went, so one that is made anew by its name is asked for whole', async () => {
    const page = await open('/l/acme/lakes', LIST)
    const marksOf = () => (page.of('/lakes/facts', 'POST').at(-1)?.body as { tables: string[]; marks: string[] })
    page.answers[`${AT}/lakes`] = { ...said.list, lakes: [{ ...LAKE, tables: LAKE.tables.filter(({ table }) => table !== 'sales.orders') }] }
    await later(30_000)
    expect(marksOf().tables).not.toContain('sales.orders')
    page.answers[`${AT}/lakes`] = said.list
    page.answers[`POST ${AT}/lakes/facts`] = () => new Promise(() => undefined)
    await later(30_000)
    expect(marksOf().marks[marksOf().tables.indexOf('sales.orders')]).toBe('')
    expect(rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.orders'))).toMatch(/^sales\.orders…/)
  })
  it('names no writer of a version when the last run is of another write', async () => {
    const page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes/last`]: lastOf(ORDERS, write({ status: 'success', refused: false, broken: null, opened_by: 'notebook' })) })
    expect(rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.orders'))).not.toMatch(/notebook|script/)
  })
  it('shows a table that can’t be read with why, and the others as they are', async () => {
    const broke = { table: 'sales.odd', mark: 'x', problem: { code: 'LOG_BROKEN', message: 'its newest log entry is empty', hint: 'Restore it.' } }
    const page = await open('/l/acme/lakes', { ...LIST, [`POST ${AT}/lakes/facts`]: { tables: [...all.filter(({ table }) => table !== 'sales.odd'), broke], left: [] } })
    expect(rowsOf(page, 'Tables of sales').find((row) => row.startsWith('sales.odd'))).toContain('its newest log entry is emptycan’t be read')
    expect(rowsOf(page, 'Tables of sales')).toHaveLength(6)
  })
  it('says how to make a lake where there is none', async () => {
    const page = await open('/l/acme/lakes')
    expect(page.text).toContain('No lakes in acme yet')
    expect(page.text).toContain('toft --tenant acme storage create NAME --kind lake')
  })
  it('says it too where only personal’s are, and how a lake gets its first table', async () => {
    let page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes`]: { lakes: [MINE], more: 0 } })
    expect(page.text).toContain('No lakes in acme yet')
    expect(page.text).toContain('personal:mine.budget')
    close()
    page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes`]: { lakes: [SPARE, { ...MINE, tables: [] }], more: 0 } })
    expect(page.text).toContain('No tables in spare yet')
    expect(page.text).toContain('s.dataset.write("spare.my_table", value=rows)')
    expect(page.text).toContain('Its first table is written in Personal')
  })
  it('says of a lake whose folder is gone that it is not there, and never that it is new', async () => {
    const problem = { code: 'LAKE_FOLDER_MISSING', message: 'the folder of lake spare (work/spare) is missing', hint: 'Put it back where it was.' }
    const page = await open('/l/acme/lakes', { ...LIST, [`${AT}/lakes`]: { lakes: [{ ...SPARE, problem }, { ...MINE, tables: [], problem }], more: 0 } })
    for (const lake of page.all('.lake').map(textOf)) {
      expect(lake).toContain('Its folder isn’t there')
      expect(lake).toContain('Put it back where it was.')
      expect(lake).not.toMatch(/yet|first table|0 tables|dataset\.write/)
    }
  })
  it('names no command for a lake in an archived tenant', async () => {
    const page = await open('/l/acme/lakes', { '/api/start': archived })
    expect(page.text).toContain('No lakes in acme yet')
    expect(page.text).not.toContain('storage create')
  })
  it('in Global, counts the lakes and tables of each level and names none', async () => {
    const page = await open('/global/lakes', { ...Object.fromEntries(['personal', 'acme', 'borealis'].map((level) => [`/api/levels/${level}/lakes/count`, said.count])) })
    expect(page.text).toContain('Lakes belong to a level')
    expect(page.text).toContain('2 lakes · 6 tables')
  })
})

// -- a table's page --------------------------------------------------------------------------------

describe('a table', () => {
  it('shows its version, rows, files, bytes, columns and level, and never a value of a file', async () => {
    const page = await show(ORDERS)
    const tiles = page.all('.tile').map(textOf)
    expect(tiles[0]).toBe('Rows4at version 1')
    expect(tiles[2]).toMatch(/^Size2\.0 KiB\d files?$/)
    expect(tiles[3]).toBe('Contract1 rule1 refuses a write')
    expect(rowsOf(page, 'Columns')).toEqual(['idint64', 'statusstring'])
    expect(textOf(page.the('section', 'Links and place'))).toContain('Levelacme')
    expect(page.text).not.toMatch(/min_values|smallest \d|undefined|\bnull\b/)
  })
  it.each(Object.keys(said.table) as (keyof typeof said.table)[])('shows as the server has it: %s', async (name) => {
    const page = await show(own(name))
    expect(textOf(page.the('h1', ''))).toBe(name)
    expect(page.text).not.toMatch(/undefined|\bnull\b|NaN/)
  })
  it('records no run, and asks again with the mark of what it has', async () => {
    const page = await show(ORDERS)
    await later(45_000)
    expect(changes(page)).toEqual([])
    const asked = page.asked.filter(({ path }) => path === pathOf(ORDERS.table))
    expect(asked.length).toBeGreaterThan(3)
    expect(asked.slice(1).map(({ query }) => query.mark)).toEqual(asked.slice(1).map(() => ORDERS.mark))
    expect(textOf(page.all('.tile')[0])).toContain('4')
  })
  it('shows a new version as soon as the write that was running ends', async () => {
    let [now, last] = [ORDERS as Table, lastOf(ORDERS, write({ status: 'running', finished_at: null }))]
    const page = await show(ORDERS, { [pathOf(ORDERS.table)]: () => now, [`${AT}/lakes/last`]: () => last })
    expect(textOf(page.the('section', 'Trust'))).toContain('It is being written now. A write began ')
    expect(textOf(page.the('section', 'Trust'))).toContain('Until it ends you read version 1.')
    now = { ...ORDERS, version: 2, rows: 9, mark: 'new' }
    last = lastOf(ORDERS, write({ status: 'success', refused: false }))
    await later(3100)
    expect(textOf(page.all('.tile')[0])).toBe('Rows9at version 2')
  })
  it('says that the last write was refused, with the error of its run, and that the table is as it was', async () => {
    const error = { code: 'CONTRACT_FAILED', message: 'rule 1 (unique): 2 rows', hint: 'Mend the rows.' }
    const page = await show(ORDERS, { [`${AT}/lakes/last`]: lastOf(ORDERS, write()), [`${AT}/runs/W`]: { result: { errors: [error] } } })
    const trust = textOf(page.the('section', 'Trust'))
    for (const part of ['last write refused', 'The last write was refused', 'The table is as it was before: version 1', error.message, error.hint]) expect(trust).toContain(part)
    expect(page.link('Open the run').getAttribute('href')).toBe('/l/acme/runs/W')
  })
  it('says that a version was made outside toft, and by which run another was', async () => {
    let page = await show(own('sales.odd'))
    expect(textOf(page.the('section', 'Trust'))).toContain('No run made version 1')
    expect(() => page.link('Open the run')).toThrow()
    close()
    page = await show(ORDERS)
    expect(page.link('Open the run').getAttribute('href')).toBe(`/l/acme/runs/${ORDERS.run_id}`)
  })
  it('has what it comes from and what uses it, each a link', async () => {
    const page = await show(ORDERS)
    const side = page.the('section', 'Links and place')
    expect(textOf(side)).toContain('It is linked to nothing.')
    expect(side.querySelector('ul a')?.getAttribute('href')).toBe(`/l/acme/storage/scopes/${said.links.links[0]?.name}`)
    expect(textOf(side)).toContain('scope · depends on')
    expect(page.link(ORDERS.artifact_id ?? '').getAttribute('href')).toBe(`/l/acme/artifacts/${ORDERS.artifact_id}`)
  })
  it('names the pipelines that read or write it, with their steps, and never says none before that is known', async () => {
    let found: (answer: object) => void = () => undefined
    const [uses, USES] = [REAL.pipelines.uses, `${AT}/pipelines/uses`]
    const page = await show(ORDERS, { [USES]: () => new Promise((done) => { found = done }), [`${pathOf(ORDERS.table)}/links`]: { links: [] } })
    const side = page.the('section', 'Links and place')
    expect(textOf(side)).toContain('Looking for the pipelines that use it…')
    expect(textOf(side)).not.toContain('No pipeline')
    expect(textOf(side)).not.toContain('contract') // whether one looks at it is not known yet, which is no answer
    expect(page.of('/pipelines/uses').map(({ query }) => query)).toEqual([{ table: ORDERS.table }])
    const [first] = uses.pipelines
    const through = [{ table: 'sales.facts', steps: ['facts'] }]
    const contracts = [{ table: 'sales.facts', readable: true }, { table: 'sales.bad', readable: false }]
    found({ ...uses, pipelines: [{ ...first, writes: ['store', 'again'] }, { id: 'F', name: 'facts', reads: [], writes: [], through }], may: [{ id: 'S', name: 'spoilt' }], contracts })
    await settled()
    const list = page.the('ul', 'Pipelines that use this table')
    expect(textOf(side)).not.toContain('Nothing is linked')
    expect([...list.children].map((line) => textOf(line))).toEqual(['by_region reads it in step orders, writes it in steps store, again', 'facts writes sales.facts, whose contract looks at it, in step facts', 'spoilt may use it: toft can’t tell'])
    expect(page.link('by_region').getAttribute('href')).toBe('/l/acme/pipelines/by_region')
    const looking = page.the('ul', 'Tables whose contract looks at this table')
    expect([...looking.children].map((line) => textOf(line))).toEqual(['sales.facts its contract looks at it: a write there is refused once it is gone, unless the rule only warns', 'sales.bad its contract may look at it: toft can’t read that'])
    expect(page.link('sales.bad').getAttribute('href')).toBe('/l/acme/lakes/sales.bad')
    const none = { pipelines: [], may: [], contracts: [], queries: [], said: [] }
    const nowSays = async (answer: object) => {
      page.answers[USES] = answer
      document.dispatchEvent(new Event('visibilitychange'))
      await settled()
      return textOf(side)
    }
    expect(await nowSays({ ...none, contracts: contracts.slice(0, 1) })).toContain('No pipeline reads or writes it.sales.facts its contract looks at it') // by hand alone
    expect(textOf(side)).not.toContain('Nothing is linked')
    const reading = REAL.queries.over_lakes.uses
    expect(reading.queries).toEqual([expect.objectContaining({ name: 'of_a_region', unsure: null })])
    const saved = await nowSays({ ...reading, queries: [...reading.queries ?? [], { id: 'A', name: 'any_table', unsure: 'by_value' }, { id: 'G', name: 'gone', unsure: 'no_text' }] })
    expect(saved).toContain('of_a_region reads itany_table may read it: it gives a function a text or a bind that may name any tablegone may read it: its file is missing or was changed by hand')
    expect(saved).not.toContain('Nothing is linked')
    expect(page.link('of_a_region').getAttribute('href')).toBe('/l/acme/queries/of_a_region')
    expect(await nowSays({ ...none, queries: null })).toContain('Whether a saved query reads it is not known here.')
    expect(await nowSays({ ...none, contracts: null })).toContain('Whether the contract of another table looks at it is not known here.')
    expect(await nowSays(none)).toContain('No pipeline reads or writes it.Nothing is linked to it yet.') // one was changed in a terminal meanwhile
    expect(textOf(side)).not.toContain('contract')
    close()
    expect(textOf((await show(ORDERS)).the('section', 'Links and place'))).toContain('No pipeline reads or writes it.')
    close()
    const failed = await show(ORDERS, { [USES]: refused(500, 'CATALOG_CORRUPT', 'it is damaged', 'Restore it.') })
    expect(textOf(failed.the('section', 'Links and place'))).toContain('Which pipelines use it is not known')
    expect(textOf(failed.the('section', 'Links and place'))).not.toContain('No pipeline')
  })
  it('shows the first of many pipelines, then all, and the reader goes on at the first that came', async () => {
    const many = Array.from({ length: 30 }, (_, n) => ({ id: `P${n}`, name: `p${n}`, reads: ['s1'], writes: [], through: [] }))
    const page = await show(ORDERS, { [`${AT}/pipelines/uses`]: { pipelines: many, may: [], contracts: [], queries: [], said: [] } })
    const lines = () => page.all('.used-in li').length
    expect(lines()).toBe(8)
    const more = page.button('Show all 30 pipelines')
    more.focus()
    await page.click(more)
    expect(lines()).toBe(30)
    expect(document.activeElement?.textContent).toBe('p8')
  })
  it('copies its name, or of personal’s, whose bare name is no table of the tenant’s, the call that reads it from here', async () => {
    const copied: string[] = []
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (text: string) => { copied.push(text) } } })
    await (await show(ORDERS)).press('Alt+G')
    close()
    const page = await show(BUDGET)
    expect(page.all('button').map(textOf).join()).not.toContain('Copy name')
    await page.press('Alt+G')
    expect(copied).toEqual(['sales.orders', 's.personal.dataset.fetch_all(table="mine.budget")'])
  })
  it('that is gone says so with the hint, and the way back', async () => {
    const page = await open(addressOf('sales.gone'), { [pathOf('sales.gone')]: refused(404, said.gone.error.code, said.gone.error.message, said.gone.error.hint ?? '') })
    expect(page.text).toContain('lake \'sales\' has no table \'gone\'')
    expect(page.text).toContain('Lake \'sales\' holds: checked')
    expect(page.link('See the lakes of acme').getAttribute('href')).toBe('/l/acme/lakes')
    expect(page.all('.tabs')).toHaveLength(0)
  })
  it('that goes while it shows takes its content away and keeps the note that was typed', async () => {
    let gone = false
    const page = await show(ORDERS, { [pathOf(ORDERS.table)]: () => (gone ? refused(404, 'TABLE_NOT_FOUND', 'it has no such table', 'Restore it: toft dataset restore') : ORDERS) })
    await page.press('Alt+E')
    await page.fill('Note', 'Long and good')
    gone = true
    await later(10_100)
    expect(page.text).toContain('Restore it: toft dataset restore')
    expect(page.all('.tile')).toHaveLength(0)
    expect(page.link('Its artifact page')).toBeTruthy()
    const copied: string[] = []
    Object.defineProperty(navigator, 'clipboard', { configurable: true, value: { writeText: async (text: string) => { copied.push(text) } } })
    await page.click(page.button('Copy it'))
    expect(copied).toEqual(['Long and good'])
  })
  it('stays when the console is busy or gone for a moment', async () => {
    let busy = false
    const page = await show(ORDERS, { [pathOf(ORDERS.table)]: () => (busy ? refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') : ORDERS) })
    busy = true
    await later(10_100)
    expect(page.text).toContain('the level is busy')
    expect(page.all('.tile')).toHaveLength(4)
    busy = false
    await later(20_000)
    expect(page.text).not.toContain('the level is busy')
  })
})

// -- its note --------------------------------------------------------------------------------------

describe('the note', () => {
  const NOTE = `POST ${pathOf(LOOSE.table)}/note`
  /** A table whose note is kept as the server keeps it. */
  function noted(note: string | null) {
    const kept = { note }
    const more: Answers = {
      [pathOf(LOOSE.table)]: () => ({ ...LOOSE, note: kept.note, mark: `m${kept.note}` }),
      [NOTE]: ({ body }: Asked) => {
        const { note: text, was } = body as { note: string; was: string }
        if (was !== (kept.note ?? '')) return refused(409, said.note_conflict.error.code, said.note_conflict.error.message, said.note_conflict.error.hint ?? '')
        const before = kept.note
        kept.note = text.trim() || null
        return { ...said.noted, note: kept.note, ...undoneBy(() => { kept.note = before; return {} }) }
      },
    }
    return { kept, more }
  }
  it('is saved as it is typed, with an Undo that shows the one before', async () => {
    const { kept, more } = noted('Old.')
    const page = await show(LOOSE, more)
    await page.press('Alt+E')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Note')
    await page.fill('Note', '  What nobody asked for.\nYet. ')
    await page.press('Ctrl+Enter')
    expect(kept.note).toBe('What nobody asked for.\nYet.')
    expect(textOf(page.all('.described')[0])).toContain('What nobody asked for. Yet.')
    expect(focused()).toContain('Edit the note')
    expect(notice.value?.text).toBe('Kept the note of sales.loose (dataset.annotate).')
    await page.press('Alt+Z')
    expect(kept.note).toBe('Old.')
    expect(page.of('/note', 'POST').map(({ body }) => ({ ...body as object, draft: undefined }))).toEqual([{ note: '  What nobody asked for.\nYet. ', was: 'Old.' }])
    expect(textOf(page.all('.described')[0])).toBe('Old.')
  })
  it('is cleared by an empty one', async () => {
    const { kept, more } = noted('Old.')
    const page = await show(LOOSE, more)
    await page.press('Alt+E')
    await page.fill('Note', '')
    await page.press('Ctrl+Enter')
    expect(kept.note).toBeNull()
    expect(page.text).toContain('No note yet: say what the table is')
    expect(notice.value?.text).toContain('Cleared the note')
  })
  it('that did not change is not saved again', async () => {
    const page = await show(LOOSE, noted('Old.').more)
    await page.press('Alt+E')
    await page.press('Ctrl+Enter')
    expect(page.of('/note', 'POST')).toHaveLength(0)
    expect(notice.value?.text).toContain('Nothing changed')
  })
  it('changed elsewhere meanwhile keeps what is typed, says so, and is written over only when asked', async () => {
    const { kept, more } = noted('Old.')
    const page = await show(LOOSE, more)
    await page.press('Alt+E')
    await page.fill('Note', 'Mine.')
    kept.note = 'Theirs.'
    await page.press('Ctrl+Enter') // the page has not seen it yet
    expect(kept.note).toBe('Theirs.')
    expect(page.text).toContain('has another note by now')
    expect(page.text).toContain('The note was changed since you began. It says now: Theirs.')
    expect(page.the('textarea', 'Note')).toHaveProperty('value', 'Mine.')
    await later(1000) // one press at a time
    await page.press('Ctrl+Enter')
    expect(page.of('/note', 'POST')).toHaveLength(1) // it is not asked for what it would refuse
    expect(notice.value).toMatchObject({ text: 'The note was changed since you began' })
    expect(kept.note).toBe('Theirs.')
    await page.press('Alt+Y')
    expect(kept.note).toBe('Mine.')
    await page.press('Alt+Z')
    expect(kept.note).toBe('Theirs.')
  })
  it('that is typed is there when its reader comes back', async () => {
    const page = await show(LOOSE, { ...LIST, ...noted('Old.').more })
    await page.press('Alt+E')
    await page.fill('Note', 'Half a')
    await page.click(page.the('.crumbs a', 'Lakes'))
    window.history.back()
    await later(100)
    expect(page.the('.draft-line', '').textContent).toContain('What you typed for the note of sales.loose is not saved: “Half a” Kept')
    expect(page.drafts.row(`dataset.annotate:${LOOSE.delta_id}`)).toMatchObject({ texts: { note: 'Half a' }, was: { note: 'Old.', table: LOOSE.table } })
    await page.press('Alt+E')
    expect(page.the('textarea', 'Note')).toHaveProperty('value', 'Half a')
  })
  it('that is typed goes with the table: another lake with its name is not offered it, and its new name has it', async () => {
    const page = await show(LOOSE, noted(null).more)
    await page.press('Alt+E')
    await page.fill('Note', 'Of this one')
    await later(2000)
    close()
    const drawn = (at: ShownPage) => at.all('.draft-line').map(textOf).join()
    const other = await open(addressOf(LOOSE.table), pageOf({ ...LOOSE, note: null, delta_id: 'another', artifact_id: LOOSE.artifact_id }), {}, page.drafts)
    await later(100)
    expect(drawn(other)).toContain('“Of this one”') // to be copied
    expect(drawn(other)).toContain('It is of another table, which had this name then.')
    await other.press('Alt+E')
    expect((other.the('textarea', '') as HTMLTextAreaElement).value).toBe('')
    close()
    const renamed = { ...LOOSE, table: 'shop.loose', note: null, artifact_id: null }
    const again = await open(addressOf('shop.loose'), pageOf(renamed), {}, page.drafts)
    await later(100)
    expect(drawn(again)).toContain('“Write a note” has it.')
  })
  it('that was typed for a table which is gone is copied, also on a page that never saw the table', async () => {
    const copied: string[] = []
    const copies = () => vi.stubGlobal('navigator', { clipboard: { writeText: (text: string) => { copied.push(text); return Promise.resolve() } } })
    const page = await show(LOOSE, noted(null).more)
    copies()
    await page.press('Alt+E')
    await page.fill('Note', 'Half a note')
    await later(2000)
    const gone = refused(404, 'TABLE_NOT_FOUND', 'there is no such table', 'See: toft dataset tables')
    page.answers[pathOf(LOOSE.table)] = gone
    await later(10_000)
    await page.click(page.button('Copy it'))
    close()
    const anew = await open(addressOf(LOOSE.table), { [pathOf(LOOSE.table)]: gone }, {}, page.drafts)
    await later(100)
    copies()
    expect(anew.text).toContain('No table has this name now.')
    await anew.click(anew.button('Copy it'))
    expect(copied).toEqual(['Half a note', 'Half a note'])
    expect(notice.value?.text).toBe('Copied what you typed for the note of sales.loose.')
  })
  it('that was not kept says why after its reader left', async () => {
    let answer: (said: unknown) => void = () => undefined
    const page = await show(LOOSE, { ...LIST, [NOTE]: () => new Promise((then) => { answer = then }) })
    await page.press('Alt+E')
    await page.fill('Note', 'New')
    await page.press('Ctrl+Enter')
    await page.click(page.the('.crumbs a', 'Lakes'))
    answer(refused(409, 'TABLE_BUSY', 'a write goes on', 'Wait for it.'))
    await settled()
    expect(notice.value).toMatchObject({ failed: true, text: 'The note of sales.loose was not saved: a write goes on' })
  })
  it('is started once by two presses', async () => {
    let answer: (said: unknown) => void = () => undefined
    const page = await show(LOOSE, { [NOTE]: () => new Promise((then) => { answer = then }) })
    await page.press('Alt+E')
    await page.fill('Note', 'New')
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Enter')
    expect(page.of('/note', 'POST')).toHaveLength(1)
    await page.fill('Note', 'New and more') // typed while it is saved
    answer({ note: 'New' })
    await settled()
    expect(page.the('textarea', 'Note')).toHaveProperty('value', 'New and more')
  })
})

// -- its columns, and the summary of them ----------------------------------------------------------

/** Jobs as the console runs them: started, running, and ended with `answer` when `end` is said. */
function jobs(table: string, job: 'summary' | 'check', answer: object, run = 'JOB') {
  let ended = false
  const more: Answers = {
    [`POST ${pathOf(table)}/job/${job}`]: { ...said.begun, started: 'S1' },
    [`${AT}/lakes/answer/S1`]: () => (ended ? answer : { ...said.summary, ended: false, run_id: run, status: undefined, errors: undefined, columns: null }),
    [`${AT}/runs/${run}/log`]: { log: 'reading the table\n', start: 0, end: 18, size: 18, live: true },
  }
  return { more, end: async () => { ended = true; await later(2100) } }
}
describe('the columns', () => {
  it('are summarized by a job, with its log while it runs, then with nulls, distinct, smallest and largest', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', said.summary)
    const page = await show(ORDERS, more)
    await page.press('Alt+S')
    await later(100)
    expect(page.of('/job/summary', 'POST')).toHaveLength(1)
    expect(textOf(page.the('section', 'Job'))).toContain('A job reads version 1 in a runtime')
    expect(page.text).toContain('reading the table')
    expect(page.link('Open its run').getAttribute('href')).toBe('/l/acme/runs/JOB')
    page.answers[`${AT}/runs/JOB`] = { usually_takes: '8m02s' }
    await later(2000)
    expect(textOf(page.the('section', 'Job'))).toContain('It usually takes 8m02s.')
    await page.press('Alt+S') // a second press starts none
    expect(page.of('/job/summary', 'POST')).toHaveLength(1)
    expect(page.of('/job/summary', 'POST')[0]?.body).toMatchObject({ of: ORDERS.version_id }) // nor one of another page
    await end()
    expect(rowsOf(page, 'Columns')).toEqual(['idint640414', 'statusstring3 (75.0%)1openopen'])
    expect(page.text).toContain('Shown here only: run history keeps no values.')
    expect(page.button('Summarize again')).toBeTruthy()
  })
  it('keep their summary for who comes back, by its id: no value is in the address or the browser', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', { ...said.summary, columns: [{ ...ID, min: 'a-value-of-it' }] })
    const page = await show(ORDERS, { ...LIST, ...more })
    await page.press('Alt+S')
    await end()
    expect(page.text).toContain('a-value-of-it')
    const kept = JSON.stringify([{ ...localStorage }, { ...sessionStorage }, window.history.state, window.location.href])
    expect(kept).not.toContain('a-value-of-it')
    await page.click(page.the('.crumbs a', 'Lakes'))
    const asked = page.of('/lakes/answer/S1').length
    await later(10_000)
    expect(page.of('/lakes/answer/S1')).toHaveLength(asked) // nobody asks once it is left
    window.history.back()
    await later(100)
    expect(page.text).toContain('a-value-of-it')
  })
  it('say that a summary is of an earlier version once there is a newer one', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', { ...said.summary, version: 0, version_id: 'before' })
    const page = await show(ORDERS, more)
    await page.press('Alt+S')
    await end()
    expect(page.text).toContain('from version 0. The table is at version 1 now.')
  })
  it('say of an earlier version’s summary which type each column had then, and of nulls that are few that there are some', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', { ...said.summary, version: 0, version_id: 'before', columns: [{ ...ID, rows: 9000, nulls: 2 }] })
    const page = await show({ ...ORDERS, columns: [{ name: 'id', type: 'decimal(38,10)' }] }, more)
    await page.press('Alt+S')
    await end()
    expect(rowsOf(page, 'Columns')[0]).toMatch(/^idBIGINT2 \(<0\.1%\)/)
  })
  it('have a job that no notice tells of, neither while its page asks nor once it showed how it ended', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', said.summary)
    const its = { operation: 'dataset.summary', run_id: 'JOB' }
    const { now, seen, answers } = callsTold(callOf('S1', its))
    const page = await show(ORDERS, { ...more, ...answers })
    await page.press('Alt+S')
    now.calls = [callOf('S1', { ...its, status: 'success' })] // one question may hear it before the other
    await later(8000)
    expect([page.all('.notice'), seen]).toEqual([[], []])
    await end()
    await later(3000)
    expect(seen).toEqual(['S1'])
    await page.click(page.all('nav a').find((one) => one.textContent?.includes('Lakes')) as HTMLElement)
    await later(8000)
    expect(page.all('.notice')).toEqual([])
  })
  it('do not show the answer before as that of the job that is started now', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', said.summary)
    const page = await show(ORDERS, more)
    await page.press('Alt+S')
    await end()
    page.answers[`POST ${pathOf(ORDERS.table)}/job/summary`] = { ...said.begun, started: 'S9' }
    page.answers[`${AT}/lakes/answer/S9`] = () => new Promise(() => undefined)
    await page.press('Alt+S')
    expect(page.text).toContain('A summary of each column is on its way.')
    expect(rowsOf(page, 'Columns')).toEqual(['idint64', 'statusstring'])
    await later(1000)
    await page.press('Alt+S')
    expect(page.of('/job/summary', 'POST')).toHaveLength(2)
  })
  it('have the job of their own level only, though another has a table of the same name', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', said.summary)
    await (await show(ORDERS, more)).press('Alt+S')
    await end()
    close()
    const other = Object.fromEntries(Object.entries(pageOf(ORDERS)).map(([path, answer]) => [path.replace('/acme/', '/borealis/'), answer]))
    const page = await open(addressOf(ORDERS.table).replace('/acme/', '/borealis/'), other)
    expect(textOf(page.the('h1', ''))).toBe('sales.orders')
    expect(page.of('/lakes/answer/S1')).toHaveLength(0)
    expect(page.button('Summarize columns')).toBeTruthy()
  })
  it('say that a summary is of other rows than another version of the same number', async () => {
    const { more, end } = jobs(ORDERS.table, 'summary', said.summary)
    const page = await show(ORDERS, more)
    await page.press('Alt+S')
    await end()
    expect(page.text).toContain('from version 1. Shown here only')
    page.answers[pathOf(ORDERS.table)] = { ...ORDERS, mark: 'another', version_id: 'another' }
    await later(10_000)
    expect(page.text).toContain('from version 1. The table has other rows now.')
  })
  it('say why a summary did not start, was cancelled, failed, or is not known any more', async () => {
    let page = await show(ORDERS, { [`POST ${pathOf(ORDERS.table)}/job/summary`]: refused(409, 'NO_RUNTIME', 'no runtime can be made', 'Install uv.') })
    await page.press('Alt+S')
    expect(page.text).toContain('no runtime can be made')
    close()
    for (const [answer, words] of [
      [{ ...said.summary, status: 'failed', columns: null, errors: [{ code: 'JOB_CANCELLED', message: 'the job was cancelled', hint: 'Run it again.' }] }, 'It was cancelled, and found nothing.'],
      [{ ...said.summary, status: 'failed', columns: null, errors: [{ code: 'X', message: 'the disk is full', hint: 'Free some.' }] }, 'the disk is full'],
    ] as const) {
      const { more, end } = jobs(ORDERS.table, 'summary', answer)
      page = await show(ORDERS, more)
      await page.press('Alt+S')
      await end()
      expect(page.text).toContain(words)
      close()
      forgetJobs()
    }
    page = await show(ORDERS, { [`POST ${pathOf(ORDERS.table)}/job/summary`]: { started: 'S1' }, [`${AT}/lakes/answer/S1`]: refused(404, 'STARTED_NOT_FOUND', 'the console does not know it', 'Start it again.') })
    await page.press('Alt+S')
    expect(page.text).toContain('the console does not know it')
    expect(page.button('Summarize columns').getAttribute('aria-disabled')).toBeNull()
  })
  it('have a job that Cancel ends without a question', async () => {
    const { more } = jobs(ORDERS.table, 'summary', said.summary)
    const page = await show(ORDERS, { ...more, [`POST ${AT}/runs/JOB/cancel`]: {} })
    await page.press('Alt+S')
    await later(100)
    await page.press('Alt+C')
    expect(page.of('/runs/JOB/cancel', 'POST')).toHaveLength(1)
    expect(notice.value?.text).toContain('it only read, so nothing changed')
  })
  it('are summarized once by two presses at once, and say once what the job warns of', async () => {
    const warnings = [{ code: 'STILL_THERE', message: 'the log is long', hint: 'Run gc.' }]
    const { more, end } = jobs(ORDERS.table, 'summary', { ...said.summary, warnings })
    const page = await show(ORDERS, more)
    const button = page.button('Summarize columns')
    button.click()
    button.click()
    await later(100)
    expect(page.of('/job/summary', 'POST')).toHaveLength(1)
    await end()
    expect(page.text.split('the log is long')).toHaveLength(2)
  })
  it('say on the button why an archived tenant can’t summarize them', async () => {
    const page = await show(ORDERS, { '/api/start': archived, [`${pathOf(ORDERS.table)}/job/summary`]: { refused: { code: 'TENANT_ARCHIVED', message: 'it has no runtime', hint: 'Unarchive it.' } } })
    expect(textOf(page.button('Summarize columns'))).toContain('it has no runtime (Unarchive it.)')
    await page.press('Alt+S')
    expect(changes(page)).toEqual([])
  })
  it('of a wide table are a list with a filter, 500 at once', async () => {
    const columns = Array.from({ length: 700 }, (_, at) => ({ name: `c${at}`, type: at % 2 ? 'string' : 'double' }))
    const page = await show({ ...ORDERS, columns, more_columns: 40 })
    expect(page.all('.column-names li')).toHaveLength(500)
    expect(page.text).toContain('The first 500 of 700')
    expect(page.text).toContain('40 more columns are not on this page')
    await page.fill('Filter columns', 'c69')
    expect(page.all('.column-names li').map(textOf)).toEqual(['c69 string', ...Array.from({ length: 10 }, (_, at) => `c69${at} ${at % 2 ? 'string' : 'double'}`)])
    await page.fill('Filter columns', 'zzz')
    expect(page.text).toContain('No column has “zzz”')
    await page.press('Alt+X')
    expect(page.all('.column-names li')).toHaveLength(500)
  })
})

// -- its contract ----------------------------------------------------------------------------------

describe('the contract', () => {
  const COMMAND = `${AT}/commands/dataset.contract`
  const form = said.contract_form as unknown as Form
  const contractOf = (table: string) => `POST ${pathOf(table)}/contract`
  /** It asks first, as it does of who has no Undo. */
  const starts = ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { problems: [], asks: [], started: 'S2' } : { problems: [], asks: ['They are lost.'], started: null })
  it('shows each rule in words with its level, and the last check beside it', async () => {
    const { more, end } = jobs(CHECKED.table, 'check', { ...said.checked, version: 0 })
    const page = await show(CHECKED, { ...more, [`${AT}/lakes/last`]: NEVER }, '?tab=contract')
    expect(rowsOf(page, 'Rules')[0]).toBe('1uniqueone row an orderid: no value twiceerrornot checked yet')
    expect(rowsOf(page, 'Rules')[2]).toBe('3row_countat most 2 rowswarnnot checked yet')
    await page.press('Alt+K')
    await end()
    expect(rowsOf(page, 'Rules')[0]).toContain('kept')
    expect(rowsOf(page, 'Rules')[2]).toContain('1 violation3 rows, max 2')
    expect(page.the('section[aria-label^=Rows]', 'rule 3').querySelector('[role=grid]')).toBeTruthy()
    expect(page.text).toContain('run history keeps the counts, never the rows')
    await page.click(page.button('The rows that break it are below'))
    expect(textOf(document.activeElement)).toBe('Rows that break rule 3 1')
  })
  it('says how many of the rows that break a rule it shows', async () => {
    const of = said.checked.verdicts?.[2]
    const { more, end } = jobs(CHECKED.table, 'check', { ...said.checked, verdicts: [{ ...of, violations: 1200 }] })
    const page = await show(CHECKED, more, '?tab=contract')
    await page.press('Alt+K')
    await end()
    expect(textOf(page.the('section[aria-label^=Rows] h2', ''))).toBe(`Rows that break rule 3 the first ${of?.sample.rows.length} of 1,200`)
  })
  it.each([
    ['its rules are others', { id: 'NEW', checked_as: `NEW@0.${CHECKED.version_id}` }],
    ['its version is another of the same number', { checked_as: `${CHECKED.contract.id}@0.another` }],
  ])('no longer shows how its rules went once %s', async (_, other) => {
    const { more, end } = jobs(CHECKED.table, 'check', said.checked)
    const page = await show(CHECKED, more, '?tab=contract')
    await page.press('Alt+K')
    await end()
    expect(rowsOf(page, 'Rules')[2]).toContain('1 violation')
    page.answers[pathOf(CHECKED.table)] = { ...CHECKED, mark: 'another', contract: { ...CHECKED.contract, ...other } }
    await later(10_000)
    expect(rowsOf(page, 'Rules')[2]).toBe('3row_countat most 2 rowswarnnot checked yet')
    expect(page.text).toContain('was of another version or of other rules')
    expect(textOf(page.the('section', 'Trust'))).toContain('not checked yet')
  })
  it('shows how each rule went the last time also after a reload, from what history keeps', async () => {
    const page = await show(CHECKED, {}, '?tab=contract')
    expect(rowsOf(page, 'Rules')[0]).toMatch(/errorkept$/)
    expect(rowsOf(page, 'Rules')[2]).toMatch(/warn1 violation$/)
    expect(page.all('table[aria-label=Rules] th').map(textOf).at(-1)).toBe('Last check')
    expect(textOf(page.the('section', 'Trust'))).toContain('kept, with warningsIts contract is kept, with warnings. Its rows break rule 3 (row_count): 1 violation.')
    expect(page.link('Open the run').getAttribute('href')).toBe(`/l/acme/runs/${said.checked.run_id}`)
  })
  it('shows what a refused write broke, and what the write of the rows did, and which it is', async () => {
    const last = (contract_id: string | null) => ({ [`${AT}/lakes/last`]: lastOf(ORDERS, write({ contract_id, broken: '1:7' })), [`${AT}/runs/W`]: said.broken.refused })
    let page = await show(ORDERS, last(ORDERS.contract.id ?? ''), '?tab=contract')
    expect(textOf(page.the('section', 'Trust'))).toContain('How to fix: Nothing was written. Check the table as it is now: toft dataset check sales.customers.') // and nothing of a report
    expect([page.all('table[aria-label=Rules] th').map(textOf).at(-1), rowsOf(page, 'Rules')[0]]).toEqual([`The write of version ${ORDERS.version}`, expect.stringMatching(/error7 violationskept$/)])
    expect(page.all('table[aria-label=Rules] th').map(textOf).at(-2)).toBe('The refused write')
    close()
    page = await show(ORDERS, last('of other rules'), '?tab=contract')
    expect([page.all('table[aria-label=Rules] th').map(textOf).at(-1), rowsOf(page, 'Rules')[0]]).toEqual(['The last write', expect.stringMatching(/errorkept$/)])
    close()
    page = await show({ ...ORDERS, contract: { ...ORDERS.contract, broken: '1:-' } }, {}, '?tab=contract')
    expect(rowsOf(page, 'Rules')[0]).toMatch(/errorcould not run$/)
    expect(textOf(page.the('section', 'Trust'))).toContain('not checkedNot every rule of its contract was tested. It could not run on the table: rule 1 (unique).')
  })
  it('says as of when it is kept, when its rules look into another table or at the time', async () => {
    const now = '2026-12-22T15:00:00+00:00' // as `open` begins
    let page = await show({ ...ORDERS, at: now, contract: { ...ORDERS.contract, others: ['sales.customers'], fresh_for_s: 3600 } }, { [`${AT}/lakes/last`]: NEVER })
    expect(textOf(page.the('section', 'Trust'))).toMatch(/That is as of [^:]+:\d\d(:\d\d)?: it looks into sales\.customers, which may have changed since, and it says how old the newest rows may be\./)
    close()
    page = await show({ ...ORDERS, at: '2026-12-01T00:00:00+00:00', contract: { ...ORDERS.contract, fresh_for_s: 3600 } }, { [`${AT}/lakes/last`]: NEVER })
    expect(textOf(page.the('section', 'Trust'))).toContain('not checked yetIts rows may be too old for its contract.')
    expect(page.button('Check now')).toBeTruthy()
  })
  it('tells who does not see it that a job ended, and that the trust word is another', async () => {
    const heard = (page: ShownPage) => page.all('.page > [role=status]').map(textOf)
    const table = own('sales.returns')
    const { more, end } = jobs(table.table, 'check', { ...said.checked, verdicts: said.checked.verdicts?.slice(0, 1) })
    const page = await show(table, { ...more, [`${AT}/lakes/last`]: NEVER }, '?tab=contract')
    expect(heard(page)).toEqual(['']) // it is there before it says something, or nobody hears it
    await page.press('Alt+K')
    expect(heard(page)).toEqual([''])
    await end()
    expect(heard(page)).toEqual(['The check has ended: every rule is kept.'])
    page.answers[`${AT}/lakes/last`] = lastOf(table, write())
    await later(15_100)
    expect(heard(page)).toEqual(['sales.returns: last write refused.'])
  })
  it.each([
    ['The check has ended: 2 rules are not kept.', { verdicts: [{ passed: false }, { passed: true }, { passed: false }] }],
    ['The check was cancelled.', { errors: [{ code: 'JOB_CANCELLED' }] }],
    ['The check did not end well.', { errors: [{ code: 'NO_RUNTIME' }] }],
  ])('says how a check ended: %s', (says, how) => {
    expect(endOf('check', { verdicts: null, columns: null, ...how } as unknown as Answer)).toBe(says)
  })
  it('a check that finds a broken rule is what it found, and no error of the job', async () => {
    const failed = { ...said.checked, status: 'failed', errors: [{ code: 'RULE_FAILED', message: 'one failed', hint: 'Look.' }] }
    const { more, end } = jobs(CHECKED.table, 'check', failed)
    const page = await show(CHECKED, more, '?tab=contract')
    await page.press('Alt+K')
    await end()
    expect(page.text).not.toContain('It did not end well')
    expect(rowsOf(page, 'Rules')[2]).toContain('1 violation')
    expect(page.of('/lakes/last').length).toBeGreaterThan(1) // the trust is asked for again
  })
  it('is checked from the trust card too, which takes its reader to the rules', async () => {
    const { more } = jobs(CHECKED.table, 'check', said.checked)
    const page = await show(own('sales.returns'), { ...jobs('sales.returns', 'check', said.checked).more, ...more })
    expect(textOf(page.the('section', 'Trust'))).toContain('not checked yetNobody has tested its rows by its contract.')
    await page.press('Alt+K')
    expect(page.of('/job/check', 'POST')).toHaveLength(1)
    expect(window.location.search).toBe('?tab=contract')
    expect(textOf(page.the('section', 'Job'))).toContain('A job checks version 0')
  })
  it('is set in a form that holds the rules there are, in the place of those only, with an Undo', async () => {
    const page = await show(ORDERS, {
      [COMMAND]: form, [`${AT}/started/S2`]: { ...said.set, ...madeBy('SET') }, [`POST ${COMMAND}/start`]: starts,
      [`POST ${AT}/changes/SET/undo`]: { started: 'S3' }, [`${AT}/started/S3`]: said.set,
    }, '?tab=contract')
    await page.press('Alt+S')
    expect(page.text).toContain('Contract of sales.orders')
    expect(page.the('textarea', '')).toHaveProperty('value', ORDERS.contract.text)
    await page.fill('rules', '[{"type": "unique", "columns": ["id"]}]')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.of('/commands/dataset.contract/start', 'POST').map(({ body }) => (body as { confirmed?: string[] }).confirmed)).toEqual([undefined, ['They are lost.']])
    expect((page.of('/commands/dataset.contract/start', 'POST')[1]?.body as { params: object }).params).toEqual({
      table: 'sales.orders', replaces: ORDERS.contract.id, rules: '[{"type": "unique", "columns": ["id"]}]',
    })
    expect(page.all('dialog, [role=dialog]')).toHaveLength(0)
    expect(notice.value?.text).toBe('Set the contract of sales.orders: 1 rule (dataset.contract).')
    await page.press('Alt+Z')
    await later(1000)
    expect(page.of('/changes/SET/undo', 'POST')).toHaveLength(1)
    expect(notice.value?.text).toBe('Undone: Set the contract of sales.orders: 1 rule (dataset.contract).')
  })
  it('that is refused says why with the hint, and keeps what was typed', async () => {
    const page = await show(LOOSE, { [COMMAND]: form, [`POST ${COMMAND}/start`]: { problems: [], asks: [], started: 'S2' }, [`${AT}/started/S2`]: said.refused }, '?tab=contract')
    expect(page.text).toContain('sales.loose has no contract')
    await page.press('Alt+S')
    await page.fill('rules', '[{"type": "uniqe", "columns": ["id"]}]')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect((page.of('/commands/dataset.contract/start', 'POST')[0]?.body as { params: object }).params).toMatchObject({ replaces: '' })
    expect(page.text).toContain(said.refused.errors?.[0]?.message)
    expect(page.text).toContain('Did you mean `unique`?')
    expect(page.all<HTMLInputElement>('.run-form input')[0]?.value).toContain('uniqe')
    expect(notice.value).toBeNull()
  })
  it('is cleared with an Undo that brings its rules back', async () => {
    const page = await show(ORDERS, {
      [contractOf(ORDERS.table)]: { started: 'S3' }, [`${AT}/started/S3`]: { ...said.set, report: { cleared: true }, ...madeBy('CLEARED') }, [`POST ${AT}/changes/CLEARED/undo`]: {},
    }, '?tab=contract')
    await page.press('Delete')
    await later(1000)
    expect(page.of('/contract', 'POST')[0]?.body).toMatchObject({ clear: true, replaces: ORDERS.contract.id })
    expect(notice.value?.text).toBe('Cleared the contract of sales.orders (dataset.contract).')
    await page.press('Alt+Z')
    await later(1000)
    expect(page.of('/changes/CLEARED/undo', 'POST')).toHaveLength(1)
  })
  it('has the focus on the button that sets another, once the one that had it is gone', async () => {
    const page = await show(ORDERS, { [contractOf(ORDERS.table)]: { started: 'S3' }, [`${AT}/started/S3`]: { ...said.set, report: { cleared: true } } }, '?tab=contract')
    page.button('Clear it').focus()
    page.answers[pathOf(ORDERS.table)] = { ...ORDERS, mark: 'another', contract: { count: 0 } }
    await page.press('Delete')
    await later(1000)
    expect(page.text).toContain('sales.orders has no contract')
    expect(document.activeElement).toBe(page.button('Set a contract'))
  })
  it('that was not cleared says why', async () => {
    const error = { code: 'TABLE_BUSY', message: 'a write goes on', hint: 'Wait for it.' }
    const page = await show(ORDERS, { [contractOf(ORDERS.table)]: { started: 'S3' }, [`${AT}/started/S3`]: { ...said.set, errors: [error] } }, '?tab=contract')
    await page.press('Delete')
    await later(1000)
    expect(page.text).toContain('a write goes on')
    expect(notice.value?.undo).toBeUndefined()
  })
  it('that can’t be read says so, and can be set again', async () => {
    const page = await show({ ...ORDERS, contract: { unreadable: true } }, {}, '?tab=contract')
    expect(page.text).toContain('so every write to the table is refused')
    expect(textOf(page.button('Check now'))).toContain('Its contract can’t be read')
    page.answers[COMMAND] = form
    page.answers[`POST ${COMMAND}/start`] = starts
    await page.press('Alt+S')
    await page.fill('rules', '[]')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('They are lost.') // no Undo brings back what nobody can read
    expect(textOf(page.the('[role=alertdialog]', 'They are lost.'))).toContain('sales.orders') // whose
  })
  it('is set by one call, however often it is pressed while that goes on', async () => {
    const page = await show(LOOSE, { [COMMAND]: form, [`POST ${COMMAND}/start`]: { problems: [], asks: [], started: 'S2' }, [`${AT}/started/S2`]: { ...said.set, ended: false } }, '?tab=contract')
    await page.press('Alt+S')
    await page.fill('rules', '[{"type": "unique", "columns": ["id"]}]')
    await page.press('Ctrl+Enter')
    await later(1500)
    await page.press('Ctrl+Enter')
    expect(page.of('/commands/dataset.contract/start', 'POST')).toHaveLength(1)
  })
  it('that can’t be read is cleared only after a yes, as no Undo brings it back', async () => {
    const page = await show({ ...ORDERS, contract: { unreadable: true } }, { [contractOf(ORDERS.table)]: { started: 'S3' }, [`${AT}/started/S3`]: { ...said.set, report: { cleared: true }, ...madeBy('CLEARED', { undoable: false }) } }, '?tab=contract')
    await page.press('Delete')
    expect(page.text).toContain('no Undo brings them back')
    await later(600)
    await page.press('Escape')
    expect(changes(page)).toEqual([])
    await page.press('Delete')
    await later(600)
    await page.press('Enter')
    await later(1000)
    expect(changes(page).map(({ body }) => body)).toMatchObject([{ clear: true, replaces: '' }])
    expect(notice.value?.undo).toBeUndefined()
  })
  it('keeps the rules that were typed and not run, over an Escape and another screen, and asks before a reload loses them', async () => {
    const leaving = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented }
    const page = await show(ORDERS, { [COMMAND]: form, [`${AT}/started/S2`]: said.set, [`POST ${COMMAND}/start`]: starts, ...LIST }, '?tab=contract')
    await page.press('Alt+S')
    await page.press('Escape')
    expect(leaving()).toBe(false) // nothing was typed
    await page.press('Alt+S')
    await page.fill('rules', '[{"type": "un')
    await page.press('Escape')
    expect(page.all('textarea')).toHaveLength(0)
    expect(page.text).toContain('The rules you typed are kept')
    expect(leaving()).toBe(true)
    await page.click(page.all('.crumbs a')[0] as HTMLElement)
    window.history.back()
    await later(100)
    await page.press('Alt+S')
    expect(rulesOf(page)).toBe('[{"type": "un')
    expect(page.text).toContain('Filled in as you left it')
    await page.click(page.button('Start over'))
    expect(rulesOf(page)).toBe(ORDERS.contract.text)
    expect(leaving()).toBe(false)
    await page.fill('rules', '[{"type": "unique", "columns": ["id"]}]')
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(notice.value?.text).toContain('Set the contract')
    expect(leaving()).toBe(false)
    expect(page.text).not.toContain('The rules you typed are kept')
  })
  it('says that it was changed since the rules were typed, which then take the place of what is there now', async () => {
    const page = await show(ORDERS, { [COMMAND]: form, [`POST ${COMMAND}/start`]: starts }, '?tab=contract')
    await page.press('Alt+S')
    await page.fill('rules', '[]')
    expect(page.text).not.toContain('changed since')
    await page.press('Escape')
    page.answers[pathOf(ORDERS.table)] = { ...ORDERS, mark: 'another', contract: { ...ORDERS.contract, id: 'NEW', text: '[ ]' } }
    await later(10_100)
    await page.press('Alt+S')
    expect(rulesOf(page)).toBe('[]')
    expect(page.text).toContain('The contract was changed since you typed these')
    await later(500)
    await page.press('Ctrl+Enter')
    expect((page.of('/commands/dataset.contract/start', 'POST')[0]?.body as { params: object }).params).toMatchObject({ replaces: 'NEW' })
  })
})

// -- its history -----------------------------------------------------------------------------------

describe('the history', () => {
  it('lists each version newest first with when, how, the rows it added and its run', async () => {
    const versions = [
      { version: 2, at: '2026-12-22T14:00:00Z', operation: 'WRITE', rows: 1200, run_id: null, maker: null, readable: true },
      { version: 1, at: '2026-12-21T14:00:00Z', operation: 'MERGE', rows: null, run_id: 'R1', maker: null, readable: true },
    ]
    const page = await show({ ...ORDERS, version: 2 }, { [`${pathOf(ORDERS.table)}/history`]: { versions, more: false } }, '?tab=history')
    const rows = rowsOf(page, 'Versions')
    expect(rows[0]).toMatch(/^2 now.*WRITE1,200outside toft: no run made it$/)
    expect(rows[1]).toMatch(/^1.*MERGE–R1/)
    expect(page.link('R1').getAttribute('href')).toBe('/l/acme/runs/R1')
    await page.press('Alt+O') // of the run that the trust card is about
    expect(window.location.pathname).toBe(`/l/acme/runs/${ORDERS.run_id}`)
    window.history.back()
    await later(100)
    expect(rowsOf(page, 'Versions')).toEqual([rows[0], expect.stringMatching(/^1.*MERGE–R1Read these rows/)])
    expect(changes(page)).toEqual([])
  })
  it.each([
    ['pipeline orders_daily', { parent_operation: 'pipeline.run', parent_about: 'orders_daily', opened_by: 'cli' }],
    ['dataset.fetch_all', { parent_operation: 'dataset.fetch_all', parent_about: 'sales.orders', opened_by: 'cli' }],
    ['notebook sales.ipynb', { opened_by: 'notebook', notebook: 'sales.ipynb' }],
    ['the CLI', { opened_by: 'cli' }],
    ['', {}],
  ])('says who made a version, beside its run: %s', async (who, made) => {
    const maker = { opened_by: null, notebook: null, parent_operation: null, parent_about: null, ...made }
    const versions = [{ version: 1, at: null, operation: 'WRITE', rows: 1, run_id: 'R1', maker, readable: true }]
    const page = await show(ORDERS, { [`${pathOf(ORDERS.table)}/history`]: { versions, more: false } }, '?tab=history')
    expect(page.all('.versions th').map(textOf).slice(-3)).toEqual(['Rows written', 'Made by', 'Its rows'])
    expect(textOf(page.all('.versions td').at(-2))).toBe(`${who} R1`.trim())
  })
  it('has older ones a press away, and a new one as soon as the page knows of it', async () => {
    let version = 3
    const history = ({ query }: Asked) => ({ versions: Array.from({ length: Math.min(Number(query.limit), 400) }, (_, at) => ({ version: version + 397 - at, at: null, operation: 'WRITE', rows: 1, run_id: 'R', maker: null, readable: true })), more: Number(query.limit) < 400 })
    const page = await show(ORDERS, { [pathOf(ORDERS.table)]: () => ({ ...ORDERS, version, mark: `${version}` }), [`${pathOf(ORDERS.table)}/history`]: history }, '?tab=history')
    const first = rowsOf(page, 'Versions').length
    await page.press('Alt+M')
    expect(rowsOf(page, 'Versions').length).toBeGreaterThan(first)
    version = 4
    await later(10_100)
    expect(rowsOf(page, 'Versions')[0]).toMatch(/^401/)
  })
})

// -- its rows ----------------------------------------------------------------------------------------

describe('the rows', () => {
  const ROWS = `POST ${pathOf(ORDERS.table)}/rows`
  const CURSOR = `${AT}/cursors/C`
  const begun = { problems: [], asks: [], started: 'C' }
  const opened = { ...REAL.queries.rows.opened, idle_s: 480 }
  const served: Answers = { [ROWS]: begun, [CURSOR]: opened, [`POST ${CURSOR}/end`]: {}, [`POST ${CURSOR}/next`]: {} }
  it('are read only when asked for, as a run', async () => {
    const page = await show(ORDERS, served, '?tab=rows')
    await later(20_000)
    expect(changes(page)).toEqual([])
    expect(page.text).toContain('Reading them is a run, which keeps none of them')
    await page.press('Ctrl+Enter')
    await later(100)
    expect(page.of('/rows', 'POST')).toHaveLength(1)
    expect(page.the('[role=grid]', 'sales.orders').textContent).toContain('9007199254740993')
  })
  it('that take long say nothing of a runtime, as reading a table needs none', async () => {
    const page = await show(ORDERS, { ...served, [CURSOR]: () => new Promise(() => undefined) }, '?tab=rows')
    await page.press('Ctrl+Enter')
    await later(10_000)
    expect(page.text).toContain('Reading the first 50 rows from sales.orders.')
    expect(page.text).not.toContain('makes its runtime')
  })
  it('stay while its reader looks at another tab, where their keys do nothing, and end with the page', async () => {
    const page = await show(ORDERS, { ...LIST, ...served }, '?tab=rows')
    await page.press('Ctrl+Enter')
    await later(100)
    await page.click(page.link('Contract'))
    await page.press('Alt+M')
    expect(page.of('/cursors/C/next', 'POST')).toHaveLength(0)
    await page.click(page.link('Rows'))
    expect(page.the('[role=grid]', 'sales.orders')).toBeTruthy()
    expect(page.of('/rows', 'POST')).toHaveLength(1)
    await page.click(page.the('.crumbs a', 'Lakes'))
    expect(page.of('/cursors/C/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'left' }])
    expect(notice.value?.text).toBe('You left sales.orders: its cursor was closed.')
  })
  it('all go to a file with the form of dataset.download, and one refused for its level says what to do', async () => {
    const start = `POST ${AT}/commands/dataset.download/start`
    let ended: object = said.not_saved
    const page = await show(ORDERS, { ...served, [`${AT}/commands/dataset.download`]: said.save_form, [start]: { problems: [], asks: [], started: 'S' }, [`${AT}/started/S`]: () => ended }, '?tab=rows')
    await page.press('Ctrl+Enter')
    await later(100)
    await page.press('Alt+S')
    const box = page.the('dialog', 'Save all rows of sales.orders')
    expect(box.textContent).toContain('The table is read anew: the file gets every row, not only the 3 rows that came')
    expect(box.querySelector('pre')).toBeNull()
    await page.fill('to_scope', 'reports')
    await page.press('Ctrl+Enter')
    await later(1000)
    const params = { table: 'sales.orders', to_scope: 'reports', to_name: 'orders_{date}.parquet', format: 'parquet' }
    expect(page.of('/dataset.download/start', 'POST').map(({ body }) => (body as { params: object }).params)).toEqual([params])
    expect(notice.value).toMatchObject({ failed: true, text: 'dataset.download failed: the data is confidential; scope \'reports\' holds data up to internal' })
    ended = said.all_saved
    await page.press('Alt+S')
    await later(1000)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(notice.value?.text).toBe('Saved 4 rows as orders.csv in reports.')
  })
  it('of a table of personal’s go to a file in Personal alone', async () => {
    const page = await show(BUDGET, { ...served, [`POST ${pathOf(BUDGET.table)}/rows`]: begun }, '?tab=rows')
    await page.press('Ctrl+Enter')
    await later(100)
    expect(textOf(page.button('Save all rows…'))).toContain('Personal’s table goes to a file of Personal’s: open it there')
    await page.press('Alt+S')
    expect(page.all('dialog')).toEqual([])
  })
  it('that could not be read say why', async () => {
    const page = await show(ORDERS, { [ROWS]: refused(409, 'TABLE_LOG_BROKEN', 'its newest entry is empty', 'Restore it.') }, '?tab=rows')
    await page.press('Ctrl+Enter')
    expect(page.text).toContain('its newest entry is empty')
    expect(textOf(page.button('Read the first 50 rows'))).not.toContain('being started')
  })
  it('that came stay when the table goes, and their cursor is closed', async () => {
    let gone = false
    const page = await show(ORDERS, { ...served, [pathOf(ORDERS.table)]: () => (gone ? refused(404, 'TABLE_NOT_FOUND', 'it has no such table', 'Look.') : ORDERS) }, '?tab=rows')
    await page.press('Ctrl+Enter')
    await later(100)
    gone = true
    await later(10_100)
    expect(page.of('/cursors/C/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'closed' }])
    expect(page.the('[role=grid]', 'sales.orders')).toBeTruthy()
    expect(page.all('button').map(textOf).join()).not.toContain('Read them again')
  })
})

// -- from a tenant, and an archived one --------------------------------------------------------------

describe('personal’s, from a tenant', () => {
  it('is read-only: no edit is offered, and its page opens in Personal', async () => {
    const page = await show(BUDGET)
    expect(page.text).toContain('Personal · read-only in acme.')
    expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/lakes/mine.budget')
    expect(textOf(page.button('Write a note'))).toContain('Personal’s is read-only in acme')
    await page.press('Alt+E')
    expect(page.all('textarea')).toHaveLength(0)
    expect(page.draftsAsked).toEqual([]) // nor is there a draft of it here
    close()
    const contract = await show(BUDGET, {}, '?tab=contract')
    await contract.press('Alt+S')
    expect(contract.all('.run-form')).toHaveLength(0)
    expect(changes(contract)).toEqual([])
  })
  it('has no job here, and says that it runs in Personal', async () => {
    const page = await show(BUDGET, { '/api/start': archived })
    expect(textOf(page.button('Summarize columns'))).toContain('A job that reads Personal’s runs in Personal')
    await page.press('Alt+S')
    expect(changes(page)).toEqual([])
    expect(page.of('/job/summary')).toEqual([]) // its runtime is not this tenant's
  })
  it('has its runs in Personal, and its artifact under its name here', async () => {
    const page = await show(BUDGET, {}, '?tab=history')
    expect(page.link('Open the run').getAttribute('href')).toBe(`/l/personal/runs/${BUDGET.run_id}`)
    expect(page.text).toContain('s.personal.dataset.fetch_all(table="mine.budget@0")') // its name alone is no table of acme's
    expect(page.all('.versions a')[0]?.getAttribute('href')).toMatch(/^\/l\/personal\/runs\//)
    expect(page.all('dd a').map((a) => a.getAttribute('href'))).toContain(`/l/acme/artifacts/personal%3A${BUDGET.artifact_id}`)
    expect(page.the('section', 'Links and place').querySelector('ul a')?.getAttribute('href')).toBe(`/l/acme/storage/scopes/personal%3A${said.links.links[0]?.name}`)
  })
  it('an archived tenant’s own is read-only too, and is not called personal’s', async () => {
    const page = await show(ORDERS, { '/api/start': archived }, '?tab=contract')
    expect(page.text).not.toContain('Personal · read-only')
    for (const name of ['Edit the note', 'Set other rules', 'Clear it']) expect(page.button(name).getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+S')
    await page.press('Delete')
    expect(changes(page)).toEqual([])
  })
})

it('one tab takes the place of another in the address, and the focus stays where it can be', async () => {
  const page = await show(CHECKED)
  await page.click(page.link('Contract'))
  expect(window.location.search).toBe('?tab=contract')
  page.button('Set other rules').focus()
  await page.click(page.link('History'))
  expect(document.activeElement).toBe(page.link('History'))
  expect(start.value?.levels).toHaveLength(3)
})
