// One rule for finding words (`marks.ts`) in every list that a page filters by itself: typed without
// marks, in another order and in any case.
import { afterEach, expect, it, vi } from 'vitest'
import type { GraphAnswer } from '../src/graph/shapes'
import { screensLike } from '../src/goto'
import { keepers } from '../src/screens/documents/keeper'
import { matching as operationsLike } from '../src/screens/search/operations'
import { matching as toolsLike, type Tool } from '../src/screens/tools/tools'
import { REAL, TASKS, VAULT } from './answers'
import { type Answers, type Asked, close, later, level, open, row, settled, type ShownPage, START } from './page'

afterEach(() => {
  close()
  vi.restoreAllMocks()
})
const AT = '/api/levels/acme'
const SAID = 'Đối soát đơn hàng'
const first = <One>(all: readonly One[], change: Partial<One>): One[] => all.map((one, at) => (at ? one : { ...one, ...change }))
const lakes = (change: Partial<(typeof REAL.lakes.facts.tables)[number]>): Answers => ({
  [`${AT}/lakes`]: REAL.lakes.list, [`POST ${AT}/lakes/facts`]: { ...REAL.lakes.facts, tables: first(REAL.lakes.facts.tables, change) }, [`${AT}/lakes/last`]: REAL.lakes.last,
})
const rows = (page: ShownPage) => page.all('main tbody tr').filter((row) => row.checkVisibility?.() !== false).length

const LISTS: [string, string, Answers, string, (page: ShownPage) => number][] = [
  ['tasks', '/l/acme/tasks', { [`${AT}/tasks`]: { ...TASKS, tasks: first(TASKS.tasks.filter((one) => one.status === 'open'), { title: SAID }) } }, 'Find a task', (page) =>
    page.all('.task-card').length],
  ['captures', '/l/acme/inbox', { [`${AT}/inbox`]: { ...REAL.inbox.found, captures: first(REAL.inbox.found.captures, { name: SAID }) } }, 'Find a capture', (page) => page.all('.captures > li').length],
  ['captures by a tag', '/l/acme/inbox', { [`${AT}/inbox`]: { ...REAL.inbox.found, captures: first(REAL.inbox.found.captures, { tags: `x, ${SAID}` }) } }, 'Find a capture', (page) =>
    page.all('.captures > li').length],
  ['scopes', '/l/acme/storage', { [`${AT}/storage/scopes`]: { ...REAL.storage.scopes, scopes: first(REAL.storage.scopes.scopes, { purpose: SAID }) } }, 'Filter scopes', rows],
  ['projects', '/l/acme/projects', { [`${AT}/projects`]: { projects: first(REAL.projects.list.projects, { purpose: SAID }), more: 0 } }, 'Filter projects', rows],
  ['pipelines', '/l/acme/pipelines', { [`${AT}/pipelines`]: { pipelines: first(REAL.pipelines.list.pipelines, { description: SAID }), more: 0 } }, 'Filter pipelines', rows],
  ['tables', '/l/acme/lakes', lakes({ note: SAID }), 'Find a table or a column', (page) => page.all('.lake-tables tbody tr').length],
  ['tables by a column', '/l/acme/lakes', lakes({ columns: ['id', SAID] }), 'Find a table or a column', (page) => page.all('.lake-tables tbody tr').length],
  ['profiles', '/l/acme/vault', { [`${AT}/vault`]: { profiles: first(VAULT.profiles, { settings: { host: SAID } }) }, [`${AT}/vault/forms`]: VAULT.forms }, 'Find a profile', rows],
  ['the library', '/l/acme/library', { [`${AT}/library`]: { ...REAL.library.list, files: first(REAL.library.list.files, { title: SAID }) } }, 'Find a file', rows],
  ['the library by a tag', '/l/acme/library', { [`${AT}/library`]: { ...REAL.library.list, files: first(REAL.library.list.files, { tags: [SAID] }) } }, 'Find a file', rows],
  ['what Personal has, for a new tenant', '/l/acme/today', { [`${AT}/today/start`]: REAL.start_here.empty, [`${AT}/use/theirs`]: { ...REAL.start_here.theirs, theirs: first(REAL.start_here.theirs.theirs, { name: `personal:${SAID}` }) } }, 'Find one by its name', (page) =>
    page.all('.start-theirs li').length],
  ['what was opened lately', '/l/acme/recent', { [`${AT}/pages`]: { ...REAL.pages, recent: first(REAL.pages.recent, { name: SAID }) } }, 'Filter what was opened', (page) => page.all('.opened-line').length],
  ['levels', '/global/runs', { '/api/start': { ...START, levels: [...START.levels, level('kho', 4, 'brown', { display_name: SAID })] } }, '', (page) =>
    page.all('.palette [role=option]').filter((one) => one.textContent?.includes('Go to kho')).length],
]
it.each(LISTS)('%s', async (_, address, answers, field, count) => {
  const page = await open(address, answers)
  await settled()
  const find = async (text: string): Promise<number> => {
    if (field === 'Find one by its name' && !page.all('.start-theirs').length) await page.press('Alt+G')
    if (field) await page.type(field, text)
    else {
      if (!page.all('.palette').length) await page.press('Ctrl+K')
      await page.fill('Search and commands', text)
      await vi.waitFor(() => { if (page.all('.palette .is-waiting').length) throw new Error('waits') })
    }
    await settled()
    return count(page)
  }
  const found: number[] = []
  for (const typed of ['hang DOI', 'Đo\u0302\u0301i  soát', 'đồi hàng', 'doi xe']) found.push(await find(typed))
  expect(found).toEqual([1, 1, 1, 0])
})
it('operations and what they do', () => {
  const [one] = REAL.operations
  if (!one) throw new Error('none')
  const all = [one, { ...one, name: 'kho.xem', help: `Xem ${SAID}.` }]
  expect(operationsLike(all, ['hang', 'doi']).map(({ name }) => name)).toEqual(['kho.xem'])
  const [tool] = REAL.tools.list.operations as Tool[]
  if (!tool) throw new Error('none')
  expect(toolsLike([tool, { ...tool, name: 'kho.xem', help: `Xem ${SAID}.` }], ['hang', 'doi']).map(({ name }) => name)).toEqual(['kho.xem'])
  expect(toolsLike([tool, { ...tool, name: 'kho.đợt' }], ['dot']).map(({ name }) => name)).toEqual(['kho.đợt'])
})
it('a line of a run’s log, which the server finds and the page marks', async () => {
  const run = '/api/levels/acme/runs/R'
  const part = (log: string, start: number, end: number) => ({ run_id: 'R', live: false, log, start, end, size: 30, warnings: [] })
  const page = await open('/l/acme/runs/R', {
    [run]: { ...row('R'), params: {}, result: null, artifacts: [], children: [], warnings: [], asks_for: [], dates: [] },
    [`${run}/log`]: ({ query }: Asked) => (query.after === '4' ? part(`${SAID}\n`, 4, 30) : query.before ? part('kho\n', 0, 4) : part(`kho\n${SAID}\n`, 0, 30)),
    [`POST ${run}/log/find`]: { live: false, size: 30, found: { at: 4, end: 30, line: 2, lines: 2 }, reached: 30, done: false, warnings: [] },
  })
  page.the('[role=log]', '').focus()
  await page.press('Ctrl+F')
  await page.fill('Find in the log', 'hang DOI')
  await later(200)
  expect(page.of('/log/find', 'POST').map(({ body }) => body)).toEqual([{ text: 'hang DOI', after: 0 }]) // as it was typed
  expect(page.all('.log mark').map((one) => one.textContent)).toEqual(['Đối', 'hàng'])
})
it('screens', () => {
  expect(screensLike('home know', 'acme').others.map(({ label }) => label.map(({ text }) => text).join(''))).toEqual(['Go to Knowledge home'])
  expect(screensLike('Trạng – ', 'acme')).toEqual({ first: [], others: [] })
  expect(['Quéries', 'jobs – runs', '– runs'].map((typed) => Object.values(screensLike(typed, 'acme')).flat()[0]?.to)).toEqual(['/l/acme/scratch', '/l/acme/runs', '/l/acme/runs'])
})
it('columns of a wide table, and names of the graph', async () => {
  const table = { ...REAL.lakes.table['sales.orders'], level: 'acme' }
  const columns = [...Array.from({ length: 80 }, (_, at) => ({ name: `c${at}`, type: 'string' })), { name: SAID, type: 'string' }]
  const page = await open(`/l/acme/lakes/${encodeURIComponent(table.table)}`, { [`${AT}/lakes/table/${encodeURIComponent(table.table)}`]: { ...table, columns }, [`${AT}/lakes/last`]: REAL.lakes.last })
  await page.fill('Filter columns', 'hang doi')
  expect(page.all('.column-names li').map((one) => one.textContent?.includes(SAID))).toEqual([true])
  close()
  const graph: GraphAnswer = REAL.graph.level
  const lit = await open('/l/acme/graph', { [`${AT}/graph`]: { ...graph, nodes: first(graph.nodes, { name: SAID }) } })
  await lit.type('Light up by name', 'hang doi')
  lit.the('main [role=status]', 'is in 1 name here')
})
it('the headings of a text', async () => {
  const { offered, log } = REAL.daily
  const page = await open('/l/acme/daily', { [`${AT}/daily/today`]: offered, [`${AT}/daily/due`]: REAL.due, [`${AT}/documents/${offered.id}`]: { ...log, text: `## Plan\n\n## ${SAID}\n` } })
  const heads = () => page.all('.outline-list [role=option]').map((one) => one.textContent)
  await vi.waitFor(async () => { await settled(); expect(heads()).toEqual(['Plan', SAID]) }, { timeout: 5000 })
  for (const [typed, found] of [['hang DOI', [SAID]], ['đồi hàng', [SAID]], ['doi xe', []]] as const) {
    await page.fill('To a heading', typed)
    expect(heads()).toEqual(found)
  }
  for (const keeper of [...keepers]) keeper.drop()
})
const SOURCES = import.meta.glob<string>('../src/**/*.{ts,vue}', { query: '?raw', import: 'default', eager: true })
// what the server finds: `tests/unit/test_finding.py` has its operations, and `test_trash_screen.py` the trash
const ASKED = ['Filter artifacts', 'Filter designs', 'Filter documents', 'Find what you wrote', 'Search queries', 'Filter runs', 'Filter this folder', 'Filter by name or kind',
  'Search everything', 'Search every level', 'Search and commands']
const HERE = ['To a heading', 'Filter columns', 'Light up by name', 'Find an operation or a kit'] // by the tests above
it('every field that looks for words is one of these', () => {
  const fields = Object.values(SOURCES).flatMap((text) => [...text.matchAll(/<input[^>]*type="search"[^>]*>/g)].map(([tag]) => /aria-label="([^"]+)"/.exec(tag)?.[1] ?? tag))
  expect(new Set(fields)).toEqual(new Set([...LISTS.map(([,,, field]) => field).filter(Boolean), ...HERE, ...ASKED]))
})
it('no page compares what was typed in its own way', () => { // `đ` would hide: `folded` and `holds` do it
  const own = /\.to(?:Locale)?LowerCase\(\)\s*\)?\s*\.(?:includes|indexOf|startsWith|search|match)\(|\.(?:includes|indexOf|startsWith)\((?:[^()]|\([^()]*\))*\.to(?:Locale)?LowerCase\(\)/
  expect(['a.toLowerCase().includes(b)', 'names.includes(typed.trim().toLowerCase())'].map((text) => own.test(text))).toEqual([true, true])
  expect(Object.entries(SOURCES).filter(([, text]) => own.test(text)).map(([file]) => file)).toEqual([])
})
