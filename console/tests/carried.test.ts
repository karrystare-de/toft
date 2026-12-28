// A statement that a lake's table carries to the Scratch page (ticket 124): "Query it", and the rows of
// an older version. What stood in the box stays there, whatever it is, and what runs is that statement.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, ref, shallowRef } from 'vue'
import { createMemoryHistory, createRouter } from 'vue-router'
import { notice } from '../src/notices'
import ContractTab from '../src/screens/lakes/ContractTab.vue'
import { forgetFacts } from '../src/screens/lakes/facts'
import { forgetJobs, type OneJob } from '../src/screens/lakes/jobs'
import type { Rule, Table, Version } from '../src/screens/lakes/shapes'
import { finds, inSql } from '../src/screens/lakes/statement'
import type { Judged } from '../src/screens/lakes/trust'
import { carriedTo, carry } from '../src/screens/queries/carried'
import { forgetGiven } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import { onlyOf, place, put } from '../src/screens/queries/puts'
import type { Remembered } from '../src/screens/queries/shapes'
import { REAL } from './answers'
import { addressesSeen, type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(() => {
  forgetKeepers()
  forgetGiven()
  forgetFacts()
  forgetJobs()
  close()
})
const { lakes: LAKES, queries: QUERIES, scratch: SCRATCH } = REAL
const AT = '/api/levels/acme'
const ORDERS = { ...LAKES.table['sales.orders'], level: 'acme', version: 3 } as Table
const BUDGET = LAKES.table['personal:mine.budget']
const pathOf = (name: string) => `${AT}/lakes/table/${encodeURIComponent(name)}`
const versionOf = (version: number, more: Partial<Version> = {}): Version =>
  ({ version, at: '2026-12-18T14:02:00Z', operation: 'WRITE', rows: 2, run_id: null, maker: null, readable: true, ...more })
const VERSIONS = [versionOf(3), versionOf(2), versionOf(1, { readable: false }), versionOf(0, { readable: null, at: null })]

/** The pages of a table and the Scratch page, whose box held `sql` before. */
function server(sql: string | null = null, { run = null, table = ORDERS, more = {} }: { run?: Remembered | null; table?: Table; more?: Answers } = {}): Answers {
  let typed = { ...QUERIES.typed.none.typed, of: 'scratch', name: null, status: null, engine: null, sql, run, edit: sql === null ? 0 : 1 }
  const takes = ({ body }: Asked) => {
    typed = { ...typed, sql: (body as { sql: string }).sql || null, edit: typed.edit + 1 }
    return { of: 'scratch', kept: true, draft: !!typed.sql, edit: typed.edit, typed_at: '2026-12-22T15:00:00Z', left_out: null }
  }
  return {
    [pathOf(table.table)]: table, [`${pathOf(table.table)}/history`]: { versions: VERSIONS, more: false }, [`${pathOf(table.table)}/links`]: LAKES.links, [`${AT}/lakes/last`]: LAKES.last,
    [`${AT}/queries`]: { ...QUERIES.library, own: 2, personal: 1 }, [`${AT}/queries/scratch/typed`]: () => ({ typed }),
    [`POST ${AT}/queries/scratch/draft`]: takes, [`POST ${AT}/queries/scratch/left`]: takes, [`POST ${AT}/queries/scratch/remember`]: ({ body }) => ({ of: 'scratch', run: body }),
    [`${AT}/scratch`]: SCRATCH.page, [`${AT}/scratch/ran`]: { texts: [] }, [`POST ${AT}/scratch/binds`]: { binds: [] },
    [`POST ${AT}/scratch/rows`]: { ...SCRATCH.begun, started: 'C', profile: null }, [`${AT}/cursors/C`]: QUERIES.rows.opened, [`POST ${AT}/cursors/C/end`]: {}, ...more,
  }
}
const show = (answers: Answers, query = '', table = ORDERS) => open(`/l/acme/lakes/${encodeURIComponent(table.table)}${query}`, answers)
async function box(page: ShownPage): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all('.sql').at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  await later(300)
  return found() as EditorView
}
const textIn = async (page: ShownPage) => (await box(page)).state.doc.toString()
// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does afterwards
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
const runs = (page: ShownPage) => page.of('/scratch/rows', 'POST').map(({ body }) => body as { sql: string; profile: string | null })
const runsOn = (page: ShownPage) => (page.the('select', 'Run on') as HTMLSelectElement).value
const FIRST = 'select * from sales.orders'
const OLDER = 'select * from sales."orders@2"'

describe('Query it', () => {
  it('opens the Scratch page with a first statement on the lakes, which never runs by itself', async () => {
    const seen = addressesSeen()
    const page = await show(server(null, { run: { profile: 'erp', size: 50, kinds: {} } }))
    await page.press('Alt+N')
    expect(await textIn(page)).toBe(FIRST)
    expect(window.location.pathname).toBe('/l/acme/scratch')
    expect(runsOn(page)).toBe('@lakes')
    await later(2000)
    expect(runs(page)).toEqual([])
    expect(notice.value?.text).toBe('Put at the end of the box')
    expect(notice.value?.hint).toBe('It is from the page of sales.orders. The box is on the lakes now, and no more on erp. Run it when you are ready.')
    expect(seen()).not.toMatch(/select/i) // in no address, and in no step of the browser's history
    expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }])).not.toMatch(/select/i)
    await page.press('Ctrl+Enter')
    await later(200)
    expect(runs(page)).toMatchObject([{ sql: FIRST, profile: null }])
  })
  it('is an act of the page for Ctrl+K, by the word that its reader types', async () => {
    const page = await show(server())
    await page.press('Ctrl+K')
    const field = page.the('input', 'Search') as HTMLInputElement
    field.value = 'sql'
    field.dispatchEvent(new Event('input', { bubbles: true }))
    await later(600)
    const line = page.all('[role=option]').find((one) => one.textContent?.includes('Query it in SQL')) as HTMLElement
    expect(line.textContent).toContain('Alt+N')
    await page.click(line)
    expect(await textIn(page)).toBe(FIRST)
    expect(runs(page)).toEqual([])
  })
  it('puts it below what stands there, and Undo takes away it alone, with what the box was on', async () => {
    const page = await show(server('select 9 -- nine', { run: { profile: 'erp', size: 50, kinds: {} } }))
    await page.click(page.button('Query it'))
    expect(await textIn(page)).toBe(`select 9; -- nine\n\n${FIRST}`)
    expect((await box(page)).state.selection.main.head).toBe('select 9; -- nine\n\n'.length)
    await page.press('Alt+Z')
    expect([await textIn(page), runsOn(page)]).toEqual(['select 9 -- nine', 'erp'])
  })
  it('has an Undo that never writes over what was typed since, and says so', async () => {
    const page = await show(server('select 9'))
    await page.click(page.button('Query it'))
    const held = await box(page)
    held.dispatch({ changes: { from: held.state.doc.length, insert: ' where id = 7' } })
    await settled()
    await page.press('Alt+Z')
    await settled()
    expect(await textIn(page)).toBe(`select 9;\n\n${FIRST} where id = 7`)
    expect(JSON.stringify(notice.value)).toContain('the Scratch page was typed on since')
    expect(runsOn(page)).toBe('@lakes')
  })
  it('has an Undo that leaves the profile that was picked since', async () => {
    const page = await show(server('select 9', { run: { profile: 'erp', size: 50, kinds: {} } }))
    await page.click(page.button('Query it'))
    await box(page)
    await page.fill('Run on', 'erp-prod')
    await page.press('Alt+Z')
    expect([await textIn(page), runsOn(page)]).toEqual(['select 9', 'erp-prod'])
  })
  it('goes to the statement when it is there already', async () => {
    const page = await show(server(`${FIRST};\nselect 8`, { run: { profile: null, size: 50, kinds: {} } }))
    await page.click(page.button('Query it'))
    expect(await textIn(page)).toBe(`${FIRST};\nselect 8`)
    expect([(await box(page)).state.selection.main.head, notice.value?.text]).toEqual([0, 'It is in the box already: the cursor is at it'])
    expect(notice.value?.hint).not.toContain('no more on')
  })
  it('waits until it is known what was typed there, and writes over nothing', async () => {
    let answers = false
    const all = server('select 9')
    const typed = all[`${AT}/queries/scratch/typed`] as () => unknown
    const page = await show({ ...all, [`${AT}/queries/scratch/typed`]: () => (answers ? typed() : refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait a moment.')) })
    await page.click(page.button('Query it'))
    await later(1000)
    expect(await textIn(page)).toBe('')
    expect(page.text).toContain('The statement from the page of sales.orders waits:')
    expect(page.of('/scratch/draft', 'POST')).toEqual([])
    answers = true
    await later(12_000)
    expect(await textIn(page)).toBe(`select 9;\n\n${FIRST}`)
    expect(page.text).not.toContain('waits:')
  })
  it('puts it below what another tab typed meanwhile', async () => {
    const all = server('select 9')
    const page = await show(all)
    await page.click(page.link('Queries')) // the Scratch page, which knows the text then
    await textIn(page)
    window.history.back()
    await later(300)
    await (all[`POST ${AT}/queries/scratch/draft`] as (asked: unknown) => unknown)({ body: { sql: 'select 10' } })
    await page.click(page.button('Query it'))
    expect(await textIn(page)).toBe(`select 10;\n\n${FIRST}`)
  })
  it('is put there once: who comes back later finds what was left', async () => {
    const page = await show(server())
    await page.click(page.button('Query it'))
    await textIn(page)
    window.history.back()
    await later(300)
    await page.click(page.link('Queries'))
    expect(await textIn(page)).toBe(FIRST)
  })
  it('stays on the page alone in an archived tenant, which keeps no draft', async () => {
    const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
    const page = await show(server(null, { more: { '/api/start': archived } }))
    await page.click(page.button('Query it'))
    expect(await textIn(page)).toBe(FIRST)
    await later(3000)
    expect(page.of('/scratch/draft', 'POST')).toEqual([])
  })
  it('is not for a table of personal’s in a tenant, and says where it is', async () => {
    const page = await show(server(null, { table: BUDGET }), '', BUDGET)
    expect(page.button('Query it').textContent).toContain('A statement here reads the lakes of acme, and none of Personal’s: open the table in Personal')
    await page.press('Alt+P')
    expect(window.location.pathname).toContain('/lakes/')
  })
})

describe('Read these rows', () => {
  const offers = (page: ShownPage) => page.all('.versions tbody tr').map((row) => row.lastElementChild?.textContent?.replace(/Enter$/, ''))
  it('is beside each older version, but for one whose files are gone', async () => {
    const page = await show(server(), '?tab=history')
    expect(offers(page)).toEqual(['', 'Read these rows', 'its files are gone', 'Read these rows'])
  })
  it('shows the rows of that version, and its statement says which', async () => {
    const page = await show(server('select 9'), '?tab=history')
    await page.click(page.all('.versions button')[0] as HTMLElement)
    expect(await textIn(page)).toMatch(new RegExp(`^select 9;\\n\\n-- sales.orders as it was: version 2, 2026-12-18 \\d\\d:02:00\\n${OLDER.replace('*', '\\*')}$`))
    await later(300)
    expect(runs(page)).toMatchObject([{ sql: OLDER, profile: null }])
    expect(page.the('.scratch-ran', OLDER).textContent).toContain('Statement 2 on the lakes')
    await later(2500)
    expect(page.of('/scratch/draft', 'POST').at(-1)?.body).toMatchObject({ sql: await textIn(page) })
  })
  it.each([
    ['is empty', null], ['holds spaces only', '  \n '], ['holds a comment only', '-- mine'], ['holds it under a comment', `-- mine\n${OLDER}`],
  ])('shows them too where the box %s', async (_, before) => {
    const page = await show(server(before), '?tab=history')
    await page.click(page.all('.versions button')[0] as HTMLElement)
    const text = await textIn(page)
    expect(text.trimStart().startsWith(before?.trim() ?? '')).toBe(true)
    await later(300)
    expect(runs(page).map(({ sql }) => onlyOf(sql, 'duckdb'))).toEqual([OLDER])
    expect(notice.value?.hint).not.toContain('did not run')
  })
  it('says over the rows which version of each table they are of', async () => {
    const read = 'sales.orders@3 (the newest then), sales.orders@2'
    const page = await show(server(null, { more: { [`${AT}/cursors/C`]: { ...QUERIES.rows.opened, read } } }), '?tab=history')
    await page.click(page.all('.versions button')[0] as HTMLElement)
    await later(300)
    expect(page.the('section[aria-label=Rows] .row', 'from').textContent).toMatch(/ read today \d\d:\d\d: sales\.orders@3 \(the newest then\), sales\.orders@2/)
  })
  it('shows them in an archived tenant, whose box is always empty', async () => {
    const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
    const page = await show(server(null, { more: { '/api/start': archived } }), '?tab=history')
    await page.click(page.all('.versions button')[0] as HTMLElement)
    expect(await textIn(page)).toContain(OLDER)
    await later(300)
    expect(runs(page).map(({ sql }) => onlyOf(sql, 'duckdb'))).toEqual([OLDER])
  })
  it('of one that was read before runs that statement again, and puts nothing more there', async () => {
    const there = `${OLDER};\nselect 8`
    const page = await show(server(there), '?tab=history')
    await page.click(page.all('.versions button')[0] as HTMLElement)
    expect(await textIn(page)).toBe(there)
    await later(300)
    expect(runs(page)).toMatchObject([{ sql: OLDER }])
  })
  it('runs no other statement where the box ends in a quote or a comment that never ends', async () => {
    for (const open of ['select 1 /* a note', "select 'abc", 'select 1; -- one\nselect "id']) {
      const page = await show(server(open), '?tab=history')
      await page.click(page.all('.versions button')[0] as HTMLElement)
      const text = await textIn(page)
      expect([text.endsWith(`${OLDER};\n\n${open}`), notice.value?.text]).toEqual([true, 'Put at the start of the box, as a quote or a comment there never ends'])
      await later(300)
      expect(runs(page)).toMatchObject([{ sql: OLDER }])
      forgetKeepers()
      forgetGiven()
      close()
    }
  })
  it('stands on the keyboard’s way through the list', async () => {
    const page = await show(server(), '?tab=history')
    await page.press('Alt+Q')
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(page.all('.versions tbody tr')[1])
  })
  it('is not for personal’s in a tenant, where a notebook reads them', async () => {
    const page = await show(server(null, { table: BUDGET }), '?tab=history', BUDGET)
    expect(page.all('.versions button')).toEqual([])
    expect(page.text).toContain('in a notebook')
  })
})

describe('Query them', () => {
  const CHECKED = { ...LAKES.table['sales.checked'], level: 'acme' } as Table
  const AS_IT_IS = CHECKED.contract.checked_as ?? ''
  const ran = (broken: string) => ({ ...LAKES.last, checks: { [AS_IT_IS]: { ...Object.values(LAKES.last.checks)[0], broken } } })
  const contract = async (last: object, table: Table = CHECKED, more: Answers = {}) =>
    show(server(null, { table, more: { [`${AT}/lakes/last`]: last, [`${pathOf(table.table)}/rule`]: LAKES.rule_query, ...more } } as Parameters<typeof server>[1]), '?tab=contract', table)
  const offered = (page: ShownPage) => page.all('.rules tbody tr').map((row) => !!row.querySelector('button'))

  it('is beside each rule that rows of the table break: none of the table as a whole, none that could not run', async () => {
    expect(offered(await contract(ran('2:2 3:1')))).toEqual([false, true, false])
    close()
    expect(offered(await contract(ran('2:- 3:1')))).toEqual([false, false, false])
  })
  it('puts the statement that finds them in the box, and does not run it', async () => {
    const page = await contract(ran('2:2 3:1'))
    const seen = addressesSeen()
    await page.click(page.button('Query them'))
    expect(page.of('/rule').map(({ query }) => query)).toEqual([{ place: '2', version: String(CHECKED.version), checked_as: AS_IT_IS }])
    expect(await textIn(page)).toBe(`-- sales.checked, version 0: the rows that break rule 2 (accepted_values)\n${LAKES.rule_query.sql}`)
    await later(1000)
    expect([runs(page), runsOn(page)]).toEqual([[], '@lakes'])
    expect(seen()).not.toMatch(/select/i)
  })
  it('is asked for once, however often it is pressed', async () => {
    let answer: (said: unknown) => void = () => undefined
    const page = await contract(ran('2:2'), CHECKED, { [`${pathOf(CHECKED.table)}/rule`]: () => new Promise((resolve) => { answer = resolve }) })
    const button = page.button('Query them')
    await page.click(button)
    await page.click(button)
    expect(page.of('/rule')).toHaveLength(1)
    answer(LAKES.rule_query)
    expect((await textIn(page)).split('the rows that break rule 2')).toHaveLength(2)
  })
  it('says why there is none, and stays', async () => {
    const page = await contract(ran('2:2'), CHECKED, { [`${pathOf(CHECKED.table)}/rule`]: refused(409, 'CONTRACT_REPLACED', 'the contract is another by now', 'Check it again.') })
    await page.click(page.button('Query them'))
    expect(page.the('.error', 'CONTRACT_REPLACED').textContent).toContain('Check it again.')
    expect(window.location.pathname).toContain('/lakes/')
  })
  it('asks for the contract at once when it is another by now, so that no old rule stands there', async () => {
    let now: Table = CHECKED
    const at = pathOf(CHECKED.table)
    const page = await contract(ran('2:2'), CHECKED, {
      [at]: () => now, [`${at}/rule`]: refused(409, 'CONTRACT_REPLACED', 'the contract is another by now', 'Look at its rules.'),
    })
    const another: Rule = { place: 1, type: 'not_null', name: null, level: 'error', holds: 'ship_to is never null', to: null }
    now = { ...CHECKED, contract: { ...CHECKED.contract, checked_as: 'another', rules: [another] } }
    await page.click(page.button('Query them'))
    await settled()
    expect(page.all('.rules tbody tr').map((row) => row.textContent)).toEqual([expect.stringContaining('ship_to')])
    expect(offered(page)).toEqual([false])
    expect(page.the('.error', 'CONTRACT_REPLACED').textContent).toContain('Look at its rules.')
  })
  it('takes nobody away who went elsewhere while it was written', async () => {
    let answer: (said: unknown) => void = () => undefined
    const page = await contract(ran('2:2'), CHECKED, { [`${pathOf(CHECKED.table)}/rule`]: () => new Promise((resolve) => { answer = resolve }) })
    await page.click(page.button('Query them'))
    await page.click(page.link('Tasks'))
    answer(LAKES.rule_query)
    await later(500)
    expect(window.location.pathname).toBe('/l/acme/tasks')
  })
  describe('after a refused write', () => {
    const refusedOne = (mode: string | null, checks: object = {}) => contract({
      ...LAKES.last, checks,
      writes: { [CHECKED.table_id]: { ...Object.values(LAKES.last.writes)[0], status: 'failed', refused: true, mode, contract_id: CHECKED.contract.id, broken: '2:17', started_at: '2031-01-01T00:00:00Z', finished_at: '2031-01-01T00:00:01Z', run_id: 'W' } },
    })
    const cells = (page: ShownPage) => page.all('.rules tbody tr').map((row) => [...row.querySelectorAll('td')].slice(4).map((cell) => cell.textContent?.replace(/Enter$/, '')))
    const heads = (page: ShownPage) => page.all('.rules th').slice(4).map((head) => head.textContent)
    it.each(['append', 'merge', null])('that was to be an %s, says of its count that rows of the table are in it, and offers the check that tells them', async (mode) => {
      const page = await refusedOne(mode)
      expect(heads(page)).toEqual(['The refused write', 'Last check'])
      expect(cells(page)).toEqual([['kept', 'not checked yet'], ['17 violations', 'not checked yet'], ['kept', 'not checked yet']])
      expect(page.text).toContain('The refused write was tested with the rows of version 0, as it would have left the table.')
      expect(page.text).toContain('Which of the rows that broke a rule are in the table, nobody has checked: “Check now” says it. The others were kept nowhere: what wrote them has them.')
      expect(page.text).not.toContain('in no table')
    })
    it('has those of the table after a check, also when the page starts anew', async () => {
      const page = await refusedOne('append', ran('2:15').checks) // the check is older or newer than that write: it is of these rows
      expect(heads(page)).toEqual(['The refused write', 'Last check'])
      expect(cells(page)).toEqual([['kept', 'kept'], ['17 violations', '15 violationsQuery them'], ['kept', 'kept']])
      expect(page.text).toContain('Those of version 0 that break a rule are counted beside it, and “Query them” finds them. The others were kept nowhere')
      expect(page.text).toMatch(/Checked .* at version 0\. The rows that break a rule show here only right after a check\./)
      await page.click(page.button('Query them'))
      expect(await textIn(page)).toContain(LAKES.rule_query.sql)
    })
    it('says so where the check found none in the table: all of them are that write’s own', async () => {
      const page = await refusedOne('append', ran('').checks)
      expect(offered(page)).toEqual([false, false, false])
      expect(page.text).toContain('Version 0 itself keeps every rule, so the rows that broke one are those that it brought. They were kept nowhere')
    })
    it('that was to replace the table, has its rows in no table', async () => {
      const page = await refusedOne('overwrite', ran('2:15').checks)
      expect(cells(page)[1]).toEqual(['17 violations', '15 violationsQuery them'])
      expect(page.text).toContain('The refused write was to replace the table, so it was tested by its own rows alone. They are in no table, as nothing of it was kept: what wrote them has them.')
    })
  })
  it('is not for a rule that looks into an archived lake, which no statement reads, and says so', async () => {
    const [first, second, third] = CHECKED.contract.rules as [Rule, Rule, Rule]
    const looks = { ...CHECKED, archived_lakes: ['crm'], contract: { ...CHECKED.contract, rules: [{ ...first, type: 'relationship', to: 'crm.people' }, second, third] } } as Table
    const page = await contract(ran('1:4 2:2'), looks)
    expect(offered(page)).toEqual([false, true, false])
    expect(page.all('.rules tbody tr')[0]?.textContent).toContain('4 violationsThe lake crm is archived, so no statement finds them')
  })
  it('is not for personal’s in a tenant', async () => {
    expect(offered(await contract(ran('2:2'), { ...CHECKED, table: `personal:${CHECKED.table}`, level: 'personal' }))).toEqual([false, false, false])
  })
  it('is not for personal’s in a tenant, also were it known there how its rules went', () => {
    // a statement of the tenant's would read a table of its own that has the same name
    const judged: Judged = { trust: 'warned', group: 'look', tested: { by: 'check', run: 'R', at: null, broken: [{ place: 2, violations: 2 }] } }
    const none = { now: shallowRef(null), kept: shallowRef(null), running: ref(false), cannot: ref(null), start: vi.fn() } as unknown as OneJob
    const buttons = (table: string) => {
      const into = document.body.appendChild(document.createElement('div'))
      const app = createApp(ContractTab, { level: 'acme', table: { ...CHECKED, table }, judged, job: none, fixed: null })
      app.use(createRouter({ history: createMemoryHistory(), routes: [{ path: '/', component: {} }] })).mount(into)
      const [rows, offers] = [into.textContent, [...into.querySelectorAll('.rules button')].length]
      app.unmount()
      into.remove()
      expect(rows).toContain('2 violations')
      return offers
    }
    expect([buttons(CHECKED.table), buttons(`personal:${CHECKED.table}`)]).toEqual([1, 0])
  })
  it('says what its rows are where they are none of the table’s, and which table it reads as that is now', () => {
    const of = (type: string, others: string[] = []) => finds('sales.orders', { place: 4, type } as Rule, { sql: 'SELECT 1', version: 3, others }).split('\n').slice(1)
    expect(of('not_null')).toEqual(['SELECT 1'])
    expect(of('unique')).toEqual(['-- each value that is there more than once, and how often', 'SELECT 1'])
    expect(of('relationship', ['crm.people'])).toEqual(['-- crm.people is read as it is now', 'SELECT 1'])
  })
})

describe('a table of an archived lake', () => {
  const PUT_AWAY = { ...LAKES.table['sales.checked'], level: 'acme', version: 3, archived_lakes: ['sales'] } as Table
  const why = 'The lake sales is archived, and a statement reads the active lakes alone'
  it('has none of the buttons that lead to a statement, and each place says why', async () => {
    let page = await show(server(null, { table: PUT_AWAY }), '?tab=history', PUT_AWAY)
    expect(page.button('Query it').textContent).toContain(why)
    await page.press('Alt+P')
    expect(window.location.pathname).toContain('/lakes/')
    expect(page.all('.versions button')).toEqual([])
    expect(page.text).toContain(`${why}. An older version is read by its number: `)
    expect(page.text).toContain('toft --tenant acme dataset fetch-all sales.checked@2')
    close()
    const broken = { ...LAKES.last, checks: { [PUT_AWAY.contract.checked_as ?? '']: { ...Object.values(LAKES.last.checks)[0], broken: '2:2' } } }
    page = await show(server(null, { table: PUT_AWAY, more: { [`${AT}/lakes/last`]: broken } }), '?tab=contract', PUT_AWAY)
    expect(page.all('.rules tbody button')).toEqual([])
    expect(page.all('.rules tbody tr')[1]?.textContent).toContain('2 violationsThe lake sales is archived, so no statement finds them')
  })
  it('has them no more once its lake is archived while the page is open', async () => {
    const table = { ...PUT_AWAY, archived_lakes: [] }
    let archived: string[] = []
    const page = await show(server(null, { table, more: { [pathOf(table.table)]: ({ query }: Asked) => (query.mark ? { same: true, archived_lakes: archived } : table) } }), '?tab=history', table)
    expect(page.all('.versions button')).toHaveLength(2)
    archived = ['sales']
    await later(11_000)
    expect(page.all('.versions button')).toEqual([])
  })
})

describe('a statement on its way', () => {
  it('is for the page that opens next: not for one that is opened later, nor for another level’s', async () => {
    const router = createRouter({ history: createMemoryHistory(), routes: [{ path: '/:all(.*)', component: {} }] })
    const its = { sql: 'select 1', from: 'sales.orders', runs: true }
    await carry(router, 'acme', its)
    expect([carriedTo('umbrella'), carriedTo('acme'), carriedTo('acme')]).toEqual([null, its, null])
    await carry(router, 'acme', its)
    await router.push('/l/acme/tasks')
    await router.push('/l/acme/scratch')
    expect(carriedTo('acme')).toBeNull()
  })
})

describe('its name in SQL', () => {
  it('has quotes where DuckDB needs them, and a version always', () => {
    const names: [string, number | undefined, string][] = [
      ['sales.orders', undefined, 'sales.orders'], ['sales.orders', 0, 'sales."orders@0"'], ['sales.web-orders', undefined, 'sales."web-orders"'],
      ['2026.orders', undefined, '"2026".orders'], ['order.order', undefined, '"order".order'], ['my-lake.2026', 12, '"my-lake"."2026@12"'], ['personal:mine.budget', undefined, 'mine.budget'],
    ]
    for (const [name, version, says] of names) expect(inSql(name, version)).toBe(says)
  })
})
describe('a text in the box', () => {
  it('is one statement, or none is taken for it', () => {
    expect([onlyOf('-- a\nselect 1; -- b', 'duckdb'), onlyOf('select 1; select 2', 'duckdb'), onlyOf('-- a', 'duckdb')]).toEqual(['select 1', null, null])
  })
  it('has no second end where a statement is ended by a `/`', () => {
    expect(put('select 1 from dual\n/', FIRST, 'oracle').sql).toBe(`select 1 from dual\n/\n\n${FIRST}`)
  })
  it('has the cursor at the statement below line ends of two letters, which the box counts as one', () => {
    const [was, sends] = ['select 1;\r\n\r\nselect 2', vi.fn()]
    place({ focus: vi.fn(), sends, wrong: () => null }, was, was.indexOf('select 2'))
    expect(sends.mock.calls[0]).toMatchObject([{ from: 'select 1;\n\n'.length }])
  })
  it('keeps every letter of what stood there, wherever the statement is put', () => {
    for (const was of ['', 'select 1', 'select 1;', 'select 1 -- one', '-- nothing yet', '/* open', "select 'open", 'select 1;\r\nselect "x', '$$ open', '  ', ';;']) {
      const { sql, at } = put(was, `-- a\n${OLDER}`, 'duckdb')
      expect(sql.replaceAll(/[;\s]/g, '')).toContain(was.replaceAll(/[;\s]/g, ''))
      expect(sql.slice(at, at + OLDER.length)).toBe(OLDER)
    }
  })
})
