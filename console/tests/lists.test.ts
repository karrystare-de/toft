// Every page with a list has its rows on the keyboard, from the one part that does it (`rows.ts`): what
// that does in full is in tests/rows.test.ts. A page with rows gets its line in `LISTS`.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { shownTabs } from '../src/tabs'
import { addresses, SAMPLES, SCREENS } from './addresses'
import { REAL, taskOf, TASKS } from './answers'
import { type Answers, type Asked, close, counts, later, open, row, settled, type ShownPage } from './page'
import { aZip, Zips } from './zipping'

afterEach(close)

interface List {
  /** Its address after the level, or in Global, and what the server says there. */
  at: string; answers: Answers
  /** Each of its rows, however the page marks them. */
  rows: string
  /** Its filter's name; none: Alt+Q goes to the first row. */
  filter?: string
  /** The list among others on its page (`data-rows`); `under`: below another one. */
  named?: string; under?: true
  /** What is typed on the page as it opens. */
  typed?: string
  /** It has every level, each a way out of Global. */
  levels?: true
  /** What is said at the last row of those that do not show, or of how many do. */
  rest?: string
  /** What has the focus in a row: the link that opens it, when nothing else is said. */
  on?: 'checkbox' | 'row'
}
const of = (path: string): Answers => SAMPLES[path]?.answers ?? {}
const AT = '/api/levels/acme'
const [task] = TASKS.tasks
const tasks = { ...TASKS, tasks: ['N1', 'N2', 'N3', 'W1', 'W2'].map((id) => ({ ...task, id, due: '2026-12-01', status: id < 'O' ? 'open' : 'waiting' })) }
const parent = taskOf('with_subtasks')
const before = { ...REAL.promote.before, copies: ['P1', 'P2'].map((id) => ({ ...REAL.promote.before.copies[0], id: `personal:${id}` })) }
const LISTS: Record<string, List> = {
  'Tasks due today': { at: 'today', answers: of('today'), rows: '[data-rows=due] .day-row', named: 'due', rest: 'Show 4 moreEnter' },
  'The plan of today': { at: 'today', answers: of('today'), rows: '[data-rows=plan] .day-row', named: 'plan', under: true },
  'What failed lately': { at: 'today', answers: of('today'), rows: '[data-rows=failures] .day-row', named: 'failures', under: true, rest: 'Show 2 moreEnter' },
  'Pipelines to run again': { at: 'today', answers: of('today'), rows: '[data-rows=behind] .day-row', named: 'behind', under: true },
  'What is still open': { at: 'review', answers: of('review'), rows: '[data-rows=open] > .week-row', named: 'open', under: true, rest: 'Show 4 moreEnter' },
  'What is not sorted yet': { at: 'review', answers: of('review'), rows: '[data-rows=captures] .week-row', named: 'captures', under: true, rest: 'Show 3 moreEnter' },
  'What got done': { at: 'review', answers: of('review'), rows: '[data-rows=done] .week-row', named: 'done', under: true, rest: 'Show 7 moreEnter' },
  'What is planned': { at: 'review', answers: of('review'), rows: '[data-rows=planned] .week-row', named: 'planned', under: true, rest: 'Show 4 moreEnter' },
  'What was written': { at: 'review', answers: of('review'), rows: '[data-rows=written] .week-row', named: 'written', under: true, rest: 'Show 5 moreEnter' },
  'What failed in the week': { at: 'review', answers: of('review'), rows: '[data-rows=failed] .week-row', named: 'failed', under: true, rest: 'Show 3 moreEnter' },
  'Everything opened lately': { at: 'recent', answers: of('recent'), rows: 'main .opened-line', filter: 'Filter what was opened' },
  Runs: { at: 'runs', answers: { [`${AT}/runs`]: { runs: [...'CBA'].map((id) => row(id)), more: true }, [`${AT}/runs/counts`]: counts(40) }, rows: 'table.runs tbody tr', filter: 'Filter runs', rest: '3 of 40 shown' },
  Artifacts: { at: 'artifacts', answers: of('artifacts'), rows: 'table.artifacts tbody tr', filter: 'Filter artifacts', rest: '4 of 4 shown' },
  Inbox: { at: 'inbox', answers: { [`${AT}/inbox`]: { ...REAL.inbox.found, waiting: 731 } }, rows: '.captures > li', filter: 'Find a capture', rest: 'These are the last 6 captures of 731. The others show once some of these are sorted.' },
  'Review queue': { at: 'review-queue', answers: of('review-queue'), rows: '.to-review li', rest: 'These are 2 of 120. The others show once some of these are in order.' },
  Templates: { at: 'templates', answers: of('templates'), rows: 'table[aria-label=Templates] tbody tr', named: 'templates' },
  'Personal’s own templates': { at: 'templates', answers: of('templates'), rows: 'table[aria-label="Personal’s own templates"] tbody tr', named: 'personals', under: true },
  Knowledge: { at: 'knowledge', answers: of('knowledge'), rows: '.with-aside table tbody tr', filter: 'Filter documents', rest: '3 of 0 shown' },
  Library: { at: 'library', answers: of('library'), rows: 'table.library-files tbody tr', filter: 'Find a file', rest: '100 of 120 shown' },
  Lakes: { at: 'lakes', answers: of('lakes'), rows: '.lake tbody tr', filter: 'Find a table or a column' },
  'The versions of a table': { at: 'lakes/sales.returns?tab=history', answers: { ...of('lakes'), ...of('lakes/:name'), [`${AT}/lakes/table/sales.returns/history`]: { versions: [2, 1, 0].map((version) => ({ ...REAL.lakes.history.versions[0], version, run_id: `V${version}` })), more: false } }, rows: 'table.versions tbody tr' },
  Queries: { at: 'queries', answers: of('queries'), rows: 'table.queries tbody tr', filter: 'Search queries', rest: '3 of 120 shown' },
  'The last texts that ran': { at: 'scratch', answers: of('scratch'), rows: 'table.ran-texts tbody tr', on: 'row' },
  Pipelines: { at: 'pipelines', answers: of('pipelines'), rows: 'table.pipelines tbody tr', filter: 'Filter pipelines' },
  'Tools, by module': { at: 'tools', answers: { [`${AT}/tools`]: REAL.tools.list }, rows: '.tool-groups section', filter: 'Find an operation' },
  'Presets to run': { at: 'tools', answers: of('tools'), rows: '.preset-cards article', filter: 'Find an operation', named: 'presets' },
  'Used lately': { at: 'tools', answers: { ...of('tools'), [`${AT}/tools`]: REAL.tools.list, [`${AT}/runs`]: { runs: REAL.tools.list.operations.slice(0, 3).map(({ name }, at) => row(`U${at}`, { operation: name })), more: false } }, rows: '.lately a', named: 'lately', under: true },
  'Tools of a module': { at: 'tools?of=alone', answers: of('tools'), rows: 'table.tools tbody tr', filter: 'Find an operation', rest: '60 of 70 shown' },
  'Zips that toft has': { at: 'tools', answers: { [`${AT}/tools`]: REAL.tools.list, ...new Zips(aZip(), aZip({ kit: 'kafka' })).answers }, rows: '.zip-kept', named: 'zips', under: true },
  'Tasks, as a list': { at: 'tasks?show=list', answers: { [`${AT}/tasks`]: tasks }, rows: 'table.tasks tbody tr', filter: 'Find a task', named: 'tasks', rest: '5 tasks shown.' },
  Next: { at: 'tasks?show=list', answers: { [`${AT}/tasks`]: tasks }, rows: 'section[aria-label=Next] .next', named: 'next' },
  'What waits on others': { at: 'tasks?show=list', answers: { [`${AT}/tasks`]: tasks }, rows: 'section[aria-label="Waiting on others"] .next', named: 'waiting', under: true },
  Subtasks: { at: `tasks/${parent.id}`, answers: { [`${AT}/tasks/${parent.id}`]: parent }, rows: 'section[aria-label=Subtasks] .sub', named: 'subtasks' },
  Designs: { at: 'designs', answers: of('designs'), rows: 'table.designs tbody tr', filter: 'Filter designs', rest: '6 of 90 shown' },
  'Designs by stage': { at: 'designs?show=stages', answers: of('designs'), rows: '.design-card', filter: 'Filter designs', rest: '6 of 90 shown' },
  Initiatives: { at: 'initiatives', answers: of('initiatives'), rows: '.initiative' },
  'What is next in an initiative': { at: SAMPLES['initiatives/:id']?.at ?? '', answers: of('initiatives/:id'), rows: 'section[aria-label=Next] .next', named: 'next', rest: 'Show 1 done or droppedEnter' },
  Projects: { at: 'projects', answers: of('projects'), rows: 'table.projects-list tbody tr', filter: 'Filter projects' },
  Runtimes: { at: 'runtimes', answers: of('runtimes'), rows: 'table.runtimes-list tbody tr' },
  Vault: { at: 'vault', answers: of('vault'), rows: '.vault-group tbody tr', filter: 'Find a profile' },
  Storage: { at: 'storage', answers: of('storage'), rows: 'table.scopes tbody tr', filter: 'Filter scopes', rest: '100 of 121 shown' },
  'The files of a scope': { at: 'storage/scopes/sales', answers: of('storage/scopes/:scope'), rows: 'table.files tbody tr', filter: 'Filter this folder', rest: '3 of 3 shown' },
  Backups: { at: 'storage/backups', answers: of('storage/backups'), rows: 'table.backups tbody tr', on: 'row', rest: '50 of 60 shown' },
  Presets: { at: 'presets', answers: of('presets'), rows: 'table.presets tbody tr' },
  Trash: { at: 'storage/trash', answers: of('storage/trash'), rows: 'table.trash-list .trash-entry', filter: 'Filter by name or kind', on: 'row', rest: '60 of 3 shown' },
  Sessions: { at: 'sessions', answers: { [`${AT}/sessions`]: { sessions: ['T', 'U'].map((token) => ({ token, jobs: [], expires_at: null })) } }, rows: 'table.sessions tbody tr', on: 'row' },
  Tenants: { at: 'tenants', answers: of('tenants'), rows: 'table.tenants tbody tr' },
  'What one wrote': { at: 'promote', answers: { [`${AT}/promote`]: REAL.promote.list }, rows: 'table.written tbody tr', filter: 'Find what you wrote', on: 'checkbox' },
  'What was promoted before': { at: 'promote', answers: { [`${AT}/promote`]: REAL.promote.list, [`${AT}/promote/before`]: before }, rows: 'table.past tbody tr', named: 'before', under: true },
  'What a search found': { at: 'search', typed: 'sales', answers: { ...of('search'), [`${AT}/search`]: { ...REAL.search, artifacts: ['H1', 'H2', 'H3'].map((id) => ({ ...REAL.search.artifacts[0], id })) } }, rows: '.result', filter: 'Search everything' },
  'The operations of a search': { at: 'search', typed: 'storage', answers: of('search'), rows: '.commands a', named: 'operations', under: true },
  'What each level takes': { at: '/global', answers: { '/api/global': REAL.global.every }, rows: '.every-storage tbody tr', levels: true },
  'The hours of each level': { at: '/global', answers: { '/api/global': REAL.global.every }, rows: '.every-hours tbody tr', named: 'hours', under: true, levels: true },
  'The levels, in Global': { at: '/global/search', answers: {}, rows: '.levels a', filter: 'Search every level', levels: true },
}
const shown = async (list: List): Promise<ShownPage> => {
  const page = await open(list.at.startsWith('/') ? list.at : `/l/acme/${list.at}`, list.answers, list.typed ? { text: list.typed } : undefined)
  await vi.dynamicImportSettled()
  await later(100)
  return page
}
const now = () => document.activeElement as HTMLElement
/** What a screen reader says of `one` besides its name. */
const saidOf = (one: HTMLElement) => document.getElementById(one.getAttribute('aria-describedby') ?? '')?.textContent?.replace(/\s+/g, ' ').trim()
const inRow = () => now().closest<HTMLElement>('[data-row]')
const linkOf = (one: HTMLElement | undefined) => (one?.matches('a') ? one : one?.querySelector<HTMLElement>('a[href]'))
const kind = () => (now().matches('a[href]') ? undefined : now().matches('[type=checkbox]') ? 'checkbox' : now().matches('[data-row]') ? 'row' : now().tagName)

describe.each(Object.entries(LISTS))('%s', (_, list) => {
  it('is walked by its rows, each known by what stays', async () => {
    const page = await shown(list)
    const rows = page.all(list.rows)
    expect(rows.length, page.text).toBeGreaterThan(1)
    const ids = rows.map((one) => one.dataset.row)
    expect(ids.filter((id, at) => !id || ids.indexOf(id) < at)).toEqual([])
    expect(new Set(rows.map((one) => one.closest<HTMLElement>('[data-rows]')?.dataset.rows))).toEqual(new Set([list.named]))
    if (list.filter) {
      page.the('main input[type=search]', list.filter).focus()
      await page.press('ArrowDown')
    } else if (!list.named) await page.press('Alt+Q')
    else linkOf(rows[0])?.focus()
    expect([inRow() === rows[0], kind()]).toEqual([true, list.on])
    await page.press('ArrowDown')
    expect(inRow() === rows[1]).toBe(true)
    await page.press('End')
    expect(inRow() === rows.at(-1)).toBe(true)
    expect(saidOf(now())).toBe(list.rest)
    await page.press('Home')
    await page.press('ArrowUp')
    if (list.filter) expect(now().getAttribute('aria-label') ?? now().title).toContain(list.filter)
    else if (!list.under) expect(inRow() === rows[0]).toBe(true)
  })
  if (list.levels) return
  if (list.filter) it('is gone into once it shows what was just typed', async () => {
    const page = await shown(list)
    const rows = page.all(list.rows)
    for (const [name, answer] of Object.entries(list.answers)) {
      if (!name.startsWith('POST')) page.answers[name] = async (asked: Asked) => {
        await new Promise((ok) => setTimeout(ok, 200))
        return typeof answer === 'function' ? answer(asked) : answer
      }
    }
    const field = page.the('main input[type=search]', list.filter as string) as HTMLInputElement
    field.focus()
    field.value = 'zzz'
    field.dispatchEvent(new Event('input', { bubbles: true }))
    await settled()
    const isBehind = page.all(list.rows)[0] === rows[0] // others look at once, in what they hold
    await page.press('ArrowDown')
    if (isBehind) expect(now()).toBe(field)
    await later(500)
    const under = page.all('main [data-row]').filter((one) => field.compareDocumentPosition(one) & Node.DOCUMENT_POSITION_FOLLOWING)
    expect(inRow()?.dataset.row).toBe(under[0]?.dataset.row)
  })
  if (list.on) return
  it('has the row again after its page, and after the tab it was opened in', async () => {
    const page = await shown(list)
    const withLink = page.all(list.rows).map((one, at) => (linkOf(one) ? at : -1)).filter((at) => at >= 0)
    const place = withLink[1] ?? withLink[0] ?? 0 // a file in a folder has none
    const its = () => page.all(list.rows)[place]
    const id = its()?.dataset.row
    linkOf(its())?.focus()
    const there = now().getAttribute('href')
    await page.press('Ctrl+Enter')
    expect([shownTabs.value.length, router()]).toEqual([2, there])
    await page.press('Alt+PageUp')
    await settled()
    expect([inRow()?.dataset.row, inRow() === its()]).toEqual([id, true])
    await page.click(now())
    expect(router()).toBe(there)
    await page.press('Alt+ArrowLeft')
    await settled()
    expect([inRow()?.dataset.row, inRow() === its()]).toEqual([id, true])
    page.threw() // what the page of a made-up row says is no matter of its list
  })
})
const router = () => `${location.pathname}${location.search}`

it('the link that had the focus has it again, not the first one of its row', async () => {
  const page = await open('/l/acme/lakes', of('lakes'))
  await vi.dynamicImportSettled()
  await later(100)
  page.all('.lake [data-row] a[href*="/artifacts/"]')[1]?.focus()
  const had = now().getAttribute('href')
  page.answers[`${AT}/lakes`] = { ...REAL.lakes.list, lakes: [] }
  await later(61_000)
  expect(page.all('.lake [data-row]')).toEqual([])
  page.answers[`${AT}/lakes`] = REAL.lakes.list
  await later(61_000)
  expect(now().getAttribute('href')).toBe(had)
})

const manyTasks = (many: number, status: string) => ({ [`${AT}/tasks`]: { ...TASKS, tasks: Array.from({ length: many }, (_, at) => ({ ...task, id: `T${1000 + at}`, due: status === 'waiting' ? '2026-12-30' : '2026-12-01', status })) } })
const [lake] = REAL.lakes.list.lakes
const wide = { ...REAL.lakes.list, lakes: [{ ...lake, tables: Array.from({ length: 60 }, (_, at) => ({ table: `sales.t${100 + at}`, artifact_id: `T${at}` })) }] }
/** The lists that begin with some of what they hold, where that is no matter of the server: what shows
 * the others, in the list of which name. */
const LONGER: [list: string, at: string, answers: Answers, more: string, rows: string][] = [
  ['the library', 'library', of('library'), 'More files', 'table.library-files tbody tr'],
  ['the scopes', 'storage', of('storage'), 'More scopes', 'table.scopes tbody tr'],
  ['a lake', 'lakes', { ...of('lakes'), [`${AT}/lakes`]: wide }, 'More tables', '.lake tbody tr'],
  ['the tasks', 'tasks?show=list', manyTasks(205, 'open'), 'Show more', 'table.tasks tbody tr'],
  ['Next', 'tasks', manyTasks(12, 'open'), 'Show 4 more', '[data-rows=next] [data-row]'],
  ['what is due today', 'today', of('today'), 'Show 4 more', '[data-rows=due] [data-row]'],
  ['what failed', 'today', of('today'), 'Show 2 more', '[data-rows=failures] [data-row]'],
  ['what got done', 'review', of('review'), 'Show 7 more', '[data-rows=done] [data-row]'],
  ['what waits', 'tasks', manyTasks(12, 'waiting'), 'Show 4 more', '[data-rows=waiting] [data-row]'],
]
it.each(LONGER)('back in %s has the row again that showed once more were asked for', async (_, at, answers, more, rows) => {
  const page = await open(`/l/acme/${at}`, answers)
  await vi.dynamicImportSettled()
  await later(100)
  const first = page.all(rows).length
  await page.click(page.button(more))
  const last = page.all(rows).at(-1)
  expect(page.all(rows).length).toBeGreaterThan(first)
  linkOf(last)?.focus()
  await page.click(now())
  expect(page.all(rows)).toEqual([])
  await page.press('Alt+ArrowLeft')
  await settled()
  expect(inRow()?.dataset.row).toBe(last?.dataset.row)
  page.threw()
}, 20_000) // 205 rows

/** The filters that no row stands under: of a picture, of what opens nothing, of a sample that holds nothing
 * (its lists are above), and of the headings of a log's text. */
const NO_ROWS = ['graph', 'lakes/:name', 'promote', 'daily']
/** The tables of a page beside its list, or without one: nobody walks through sizes. */
const NO_LIST = ['storage/usage', 'global']
/** Where the things that a page lists have their pages, as in `runs` and `runs/:runId`: what the page's
 * data holds is linked there, whatever the page looks like and whether or not it marks its rows. */
const ELSE: Record<string, string> = {
  knowledge: 'documents/', designs: 'design/', storage: 'storage/scopes/', tools: 'commands/',
  today: 'runs/', review: 'runs/', 'review/:week': 'runs/', documents: '', design: '', daily: '', // no lists: the one that was open last, and a day
}
const pages = SCREENS.flatMap((screen) => screen.pages ?? [])
const beginOf = (path: string) => ELSE[path] ?? (pages.some((one) => one.path.startsWith(`${path}/:`)) ? `${path}/` : '')
it.each(addresses)('what a page lists is walked, and its filter leads there: $address', async ({ path, address, typed, answers }) => {
  const page = await open(address, answers, typed)
  await vi.dynamicImportSettled()
  await later(100)
  const begin = path === 'global' || path.startsWith('global/') ? '/l/' : beginOf(path) && `/l/acme/${beginOf(path)}`
  const things = (rows: string) => new Set(page.all(`main ${rows}`).map((one) => one.getAttribute('href') ?? '').filter((to) => begin && to.startsWith(begin)))
  expect(things('[data-row] a[href], a[data-row]')).toEqual(things('a[href]'))
  if (begin) expect(things('a[href]').size, `nothing of ${begin}`).toBeGreaterThan(0)
  if (!path.includes(':') && !NO_LIST.includes(path)) expect(page.all('main tbody tr:not([data-row])').map((one) => one.textContent)).toEqual([])
  const [filter] = page.all('main input[type=search]')
  if (!filter) return
  filter.focus()
  await page.press('ArrowDown')
  expect(!!inRow()).toBe(!NO_ROWS.includes(path))
})
