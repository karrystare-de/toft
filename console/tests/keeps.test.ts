// The one table of what each screen keeps (`src/keeps.ts`), against the pages themselves. A page with
// filters that is new, or a filter, fails here until the table says of it: kept and it hides something,
// kept and it hides nothing, not kept as only a link sets it, or no filter at all.
import { afterEach, expect, it, vi } from 'vitest'
import type * as Filters from '../src/filters'
import { type Keeps, KEEPS, KEEPS_NOTHING, keepsAt, lapsed, saidOf } from '../src/keeps'
import { SCREENS } from '../src/screens'
import { DATES } from '../src/screens/artifacts/filters'
import { MEASURES } from '../src/screens/global/trends'
import { NAMES as INITIATIVES } from '../src/screens/initiatives/initiatives'
import { GROUPS } from '../src/screens/library/kinds'
import { STATUSES } from '../src/screens/library/list'
import { NEVER, NEWER } from '../src/screens/pipelines/words'
import { groupsOf } from '../src/screens/review/queue'
import { STARTED } from '../src/screens/runs/filters'
import { DUE_NAMES, PRIORITIES } from '../src/screens/tasks/tasks'
import { addresses } from './addresses'
import kept from './kept.json'
import { close, open, settled } from './page'

const used = vi.hoisted(() => ({ all: [] as { picked: readonly string[]; typed: readonly string[] }[] }))
vi.mock('../src/filters', async (original) => {
  const real = await original<typeof Filters>()
  return { ...real, useFilters: (picked: readonly string[], typed: readonly string[] = []) => { used.all.push({ picked, typed }); return real.useFilters(picked, typed) } }
})
afterEach(() => { close(); used.all.length = 0 })

const PAGES = [...new Set(SCREENS.flatMap(({ pages }) => pages ?? []).map(({ path }) => path))]
const namesOf = ({ hides, looks = {}, links = [], places = [] }: Keeps) => [...Object.keys(hides), ...Object.keys(looks), ...links, ...places]

it.each(PAGES.filter((path) => !path.includes(':')))('%s says of each of its filters what becomes of it', async (path) => {
  await open(path === 'global' ? '/global' : `/l/acme/${path}`)
  await vi.dynamicImportSettled()
  await settled()
  if (path === 'capture') return expect(location.pathname).toBe('/l/acme/inbox') // over which its box opens
  const picked = [...new Set(used.all.flatMap((one) => one.picked))]
  expect(picked.sort()).toEqual([...new Set(KEEPS[path] ? namesOf(KEEPS[path]) : [])].sort())
  // what is typed to find something is in no list: nothing would keep it, and "Clear filters" drops it
  for (const { typed } of used.all) expect(typed.filter((name) => KEEPS[path] && namesOf(KEEPS[path]).includes(name))).toEqual([])
})
it('says of every screen what it keeps, or why it keeps nothing', () => {
  const lists = PAGES.filter((path) => !path.includes(':'))
  expect(lists.filter((path) => path in KEEPS === path in KEEPS_NOTHING), 'are in neither table, or in both').toEqual([])
  expect(Object.keys(KEEPS_NOTHING).filter((path) => !lists.includes(path))).toEqual([])
})
it('has no page that there is not, names each filter once, and keeps nothing of one thing’s page nor in Global', () => {
  expect(Object.keys(KEEPS).filter((path) => !PAGES.includes(path))).toEqual([])
  for (const [path, keeps] of Object.entries(KEEPS)) expect(new Set(namesOf(keeps)).size, path).toBe(namesOf(keeps).length)
  expect(['/l/acme/runs/01', '/l/acme/lakes/lake%2Forders', '/global/runs', '/l/acme/sessions', '/l/acme/toString', '/', '/l/%E0%A4%A/runs'].map(keepsAt)).toEqual(Array(7).fill(null))
  expect(keepsAt('/l/acme/storage/trash')).toMatchObject({ level: 'acme', screen: 'storage/trash' })
  expect([keepsAt('/global'), keepsAt('/l/acme/global')]).toEqual([{ level: 'personal', screen: 'global', keeps: KEEPS.global }, null]) // Global is no level
})

/** What the line says of a filter, by its page's own words. */
const said = (path: string, filter: string) => (value: string) => saidOf(KEEPS[path] as Keeps, filter, value, 'acme', (id) => `<${id}>`).value
it('says each value in the words of its page', () => {
  const same = (path: string, filter: string, all: readonly (readonly [string, string])[]) =>
    expect(all.map(([value]) => said(path, filter)(value)), `${path} ${filter}`).toEqual(all.map(([, label]) => label))
  same('tasks', 'due', DUE_NAMES.filter(([value]) => value))
  same('initiatives', 'status', Object.entries(INITIATIVES))
  same('library', 'type', Object.entries(GROUPS))
  for (const path of ['library', 'knowledge']) same(path, 'status', STATUSES.filter(([value]) => value && value !== 'all'))
  same('artifacts', 'since', DATES.filter(({ value }) => value).map(({ value, label }) => [value, label]))
  same('pipelines', 'show', [[NEVER, 'Never run'], [NEWER, 'Inputs newer'], ['success', 'Succeeded']])
  same('runs', 'opened_by', [['cli', 'the CLI'], ['notebook', 'a notebook']])
  same('knowledge', 'level', [['tenant', 'acme'], ['personal', 'Personal']])
  same('tasks', 'initiative', [['i1', '<i1>']])
  same('designs', 'stages', [['in_use,captured', 'in use, captured']])
  same('review-queue', 'why', groupsOf(90).map(({ why, chip }) => [why, chip]))
  same('inbox', 'kind', [['meeting_note', 'meeting_note'], ['file', 'file']])
  same('schedule', 'personal', [['no', 'left out']])
  same('artifacts', 'tags', [['a_b,\u202Ec', 'a_b, ⟨202E⟩c']])
})
it('says nothing of a value that shows more, not less', () => {
  for (const path of ['artifacts', 'library', 'knowledge']) expect(said(path, 'status')('all')).toBe('')
})
const gone = (path: string, filter: string, ...values: string[]) => values.flatMap((value) => lapsed(KEEPS[path] as Keeps, filter, value))
it('knows a value that its page has no more, of one or of several', () => {
  expect(gone('tasks', 'due', ...DUE_NAMES.map(([value]) => value), 'overdue', 'chase')).toEqual(['overdue', 'chase'])
  expect(gone('tasks', 'priority', ...PRIORITIES, 'urgent')).toEqual(['urgent'])
  expect(gone('initiatives', 'status', ...Object.keys(INITIATIVES), 'open')).toEqual(['open'])
  expect(gone('library', 'type', ...Object.keys(GROUPS), 'video')).toEqual(['video'])
  expect(gone('library', 'sort', '-size', 'title', 'colour')).toEqual(['colour'])
  for (const path of ['library', 'knowledge']) expect(gone(path, 'status', ...STATUSES.map(([value]) => value), 'lost')).toEqual(['lost'])
  expect(gone('runs', 'started', ...STARTED.map(({ value }) => value), 'ever')).toEqual(['ever'])
  expect(gone('pipelines', 'show', NEVER, NEWER, 'failed', 'success', 'running', 'stopped')).toEqual([])
  expect(gone('designs', 'stages', 'polished,building,toString')).toEqual(['polished', 'toString'])
  expect(gone('global', 'show', ...MEASURES.map(({ value }) => value), 'moons')).toEqual(['moons'])
  expect([gone('runs', 'module', 'x'), gone('tasks', 'initiative', 'i1'), gone('artifacts', 'columns', 'name'), gone('runs', 'children', '')].flat()).toEqual([])
})

/** The values that came into the address of `path` as each of its choices was pressed, by the filter. */
async function pressed(path: string): Promise<Record<string, Set<string>>> {
  const { address, typed, answers } = addresses.find((one) => one.path === path) as (typeof addresses)[number]
  const page = await open(address, { ...answers }, typed)
  await vi.dynamicImportSettled()
  await settled()
  const choices = (which: string) => page.all(which).filter((one) => !one.closest('dialog, form, .as-left, tbody') && !/^(Save current|Clear)/.test(one.textContent ?? ''))
  const seen: Record<string, Set<string>> = {}
  const heads = 'main th button'
  for (const which of [heads, 'main [aria-pressed], main .chip, main .segment, main input[type=radio], main input[type=checkbox]', 'main .segment:first-child', heads]) {
    for (let n = 0; n < choices(which).length; n += 1) {
      choices(which)[n]?.click()
      await settled()
      for (const [name, value] of new URLSearchParams(location.search)) if (value) (seen[name] ??= new Set()).add(value)
    }
  }
  return seen
}
/** What no press picks here: the server's counts name the values of the first two, and `implemented` is a
 * list to select from. */
const NOT_PRESSED: Record<string, string[]> = { runs: ['status', 'opened_by'], designs: ['implemented'] }
it.each(Object.keys(KEEPS))('%s has no choice that the table does not know', async (path) => {
  const seen = await pressed(path)
  const { hides, looks = {} } = KEEPS[path] as Keeps
  const mine = Object.entries(seen).filter(([name]) => name in hides || name in looks)
  const names = [...Object.keys(hides), ...Object.keys(looks)].filter((name) => isFixed(path, name))
  expect(names.filter((name) => !(name in seen)), 'no press reached them').toEqual(NOT_PRESSED[path] ?? [])
  expect(mine.flatMap(([name, values]) => gone(path, name, ...values).map((value) => `${name}=${value}`))).toEqual([])
})

// -- the line over a page that hides something ---------------------------------------------------------------

/** A value for the first filter of `path` that hides something, one that its page has. */
function oneOf(path: string): [filter: string, value: string] {
  const [[filter, says] = ['', '']] = Object.entries(KEEPS[path]?.hides ?? {})
  const [, words] = Array.isArray(says) ? says : []
  return [filter, typeof words === 'object' ? Object.entries(words).find(([one, label]) => one && label)?.[0] ?? '' : filter === 'type' && path === 'artifacts' ? 'dataset' : 'x']
}
const HIDING = Object.keys(KEEPS).filter((path) => Object.keys(KEEPS[path]?.hides ?? {}).length)
it.each(HIDING.flatMap((path) => [[path, 'with all it can have'], [path, 'with nothing in it']]))('Alt+X shows all of %s, %s, and the line has that key alone', async (path, how) => {
  const { answers } = addresses.find((one) => one.path === path) as (typeof addresses)[number]
  const [filter, value] = oneOf(path)
  const page = await open(`/l/acme/${path}`, {
    ...(how.includes('nothing') ? {} : answers), [`/api/levels/acme/screens/${encodeURIComponent(path)}`]: { kept: { [filter]: value }, names: {}, gone: [] },
  })
  await vi.dynamicImportSettled()
  await settled()
  const holders = () => page.all('main [aria-keyshortcuts="Alt+X"]').map((button) => !!button.closest('.as-left'))
  expect([new URLSearchParams(location.search).get(filter), page.all('.as-left').length]).toEqual([value, 1])
  expect(holders()).toEqual([true])
  await page.press('Alt+X')
  expect([new URLSearchParams(location.search).get(filter), page.all('.as-left').length]).toEqual([null, 0])
})

// -- a link to a screen ------------------------------------------------------------------------------------

it.each(HIDING.filter((path) => !path.includes('/')))('%s shows all of a level that Global counted, whatever it was left with', async (path) => {
  const [filter, value] = oneOf(path)
  const page = await open(`/global/${path === 'queries' ? 'scratch' : path}`, { [`/api/levels/acme/screens/${path}`]: { kept: { [filter]: value }, names: {}, gone: [] } })
  await vi.dynamicImportSettled()
  await settled()
  const [there] = page.all('main a.level').filter((link) => link.getAttribute('data-row') === 'acme')
  await page.click(there as HTMLElement)
  expect([location.pathname, location.search, page.all('.as-left').length]).toEqual([`/l/acme/${path === 'queries' ? 'scratch' : path}`, '', 0])
})
/** Every way to a screen in the sources that opens it as it was left, by its file, with how many there are and
 * why. (What asks where the page is, `path === pageIn(…)`, is none.) One that says how many there are, or that all of them are there, goes by `asItIs`: a kept filter would
 * hide some of them. */
const AS_LEFT: Record<string, Record<string, string>> = {
  'the way back from a page to the list it is of': {
    'screens/artifacts/ArtifactPage.vue': 'artifacts 2', 'screens/daily/DailyPage.vue': 'knowledge', 'screens/designs/NewDesignPage.vue': 'designs',
    'screens/documents/DocumentPage.vue': 'designs, knowledge 2', 'screens/documents/LastDocument.vue': 'knowledge', 'screens/initiatives/InitiativePage.vue': 'initiatives 2',
    'screens/lakes/TablePage.vue': 'lakes 2', 'screens/library/FilePage.vue': 'library 2', 'screens/pipelines/PipelinePage.vue': 'pipelines 2', 'screens/projects/ProjectPage.vue': 'projects 2',
    'screens/promote/DryRun.vue': 'promote 2', 'screens/promote/PromotedPage.vue': 'promote', 'screens/queries/NewQuery.vue': 'queries', 'screens/queries/QueryPage.vue': 'queries 2',
    'screens/queries/SaveAs.vue': 'queries', 'screens/runs/PresetPage.vue': 'runs', 'screens/runs/RunPage.vue': 'runs', 'screens/runtimes/RuntimePage.vue': 'runtimes 2',
    'screens/storage/ScopePage.vue': 'storage 3', 'screens/tasks/TaskPage.vue': 'tasks 2', 'screens/tools/OperationPage.vue': 'tools 2', 'screens/vault/ProfilePage.vue': 'vault 3',
  },
  'a tab of its own screen, as the menu’s line of it': {
    'screens/queries/QueriesHead.vue': 'queries', 'screens/runs/RunsTabs.vue': 'runs', 'screens/storage/StorageHead.vue': 'storage, storage/doctor, storage/trash',
  },
  'to begin something there, or by the name of the screen alone': {
    'screens/graph/GraphPage.vue': 'knowledge 2', 'screens/inbox/CapturePage.vue': 'inbox', 'screens/notebooks/NotebooksPage.vue': 'storage', 'screens/pipelines/NewPipeline.vue': 'pipelines',
    'screens/today/PipelinesCard.vue': 'pipelines', 'screens/today/RunningCard.vue': 'tools', 'screens/today/ScheduleCard.vue': 'schedule 2',
    'screens/today/TasksCard.vue': 'tasks', 'screens/tools/NoForm.vue': '?, runs', 'screens/tools/ToolsPage.vue': '?', 'shell/SearchPalette.vue': 'artifacts',
  },
  'the menu, a letter after G, Ctrl+K, another level, and what a command begins': { 'goto.ts': '? 2', 'begins.ts': '?', 'App.vue': '? 2', 'shell/LaterPage.vue': '?', 'shell/OpeningPage.vue': '?' },
  'no way to a list: a thing’s own page': { 'screens/artifacts/address.ts': '? 4' },
}
/** What `AcrossLevels.vue` makes a way to all of: each `Across` page gives it a bare one. */
const ACROSS = /Across\.vue$/
it('opens a screen as it was left by no link that speaks of all there is', () => {
  const sources = import.meta.glob<string>('../src/**/*.{ts,vue}', { query: '?raw', import: 'default', eager: true })
  const found: Record<string, string> = {}
  for (const [path, source] of Object.entries(sources)) {
    const file = path.slice('../src/'.length)
    const ways = new Map<string, number>()
    for (const { 1: around, 2: given = '' } of source.matchAll(/(asItIs\(|withQuery\(|filteredBy\(|lookingFor\(|path: |=== )?\bpageIn\(((?:[^()]|\([^()]*\))*)\)/g)) {
      const [, ...parts] = given.split(/,\s*/)
      const words = parts.map((part) => /^'(.*)'$/.exec(part)?.[1])
      // `?`: which screen is only known as it runs; what comes after a name is of one thing there
      const to = parts.length && !words[0] ? '?' : words.map((word) => word ?? ':').join('/')
      if (around || (to !== '?' && !KEEPS[to]) || file === 'levels.ts') continue
      ways.set(to, (ways.get(to) ?? 0) + 1)
    }
    if (ways.size && !ACROSS.test(file)) found[file] = [...ways].sort().map(([to, many]) => (many > 1 ? `${to} ${many}` : to)).join(', ')
  }
  expect(found).toEqual(Object.assign({}, ...Object.values(AS_LEFT)))
})

// -- against what the server knows (`kept.json`, which `tests/unit/console/test_asleft.py` writes) ------------

const isFixed = (path: string, filter: string) => gone(path, filter, 'no such value').length > 0
const each = Object.entries(KEEPS).flatMap(([path, { hides }]) => Object.keys(hides).map((filter) => `${path} ${filter}`))
const of = (name: string) => name.split(' ') as [string, string]
/** Why the server does not look whether the thing is still there that such a filter names. */
const NOBODY_LOOKS: Record<string, string> = {
  'artifacts before': 'It is a day.',
  'artifacts without_kind': 'A kind that is gone leaves nothing out.',
  'runs runtime': 'Run history keeps the runs of a runtime that is gone.',
  'runs module': 'Run history keeps the runs of a module that is gone.',
  'runs in_environment': 'Run history keeps the runs in an environment that is gone.',
}
it('has the server look after every filter that names a thing which may go, or says why not', () => {
  const named = each.filter((name) => !isFixed(...of(name)))
  expect([...kept.still, ...Object.keys(NOBODY_LOOKS)].sort()).toEqual(named.sort())
})
/** What the page has beside the server's own, as it finds those itself; and what the server takes that is the
 * page's default, or in none of its choices. */
const ONLY_PAGE: Record<string, string[]> = { 'projects kind': ['unread'], 'projects stage': ['none'], 'storage classification': ['not set'] }
const ONLY_SERVER: Record<string, string[]> = {
  'artifacts status': ['active'], 'artifacts level': ['all'], 'designs sort': ['updated'], 'knowledge status': ['active'], 'knowledge sort': ['updated'],
}
it.each(Object.entries(kept.takes))('%s takes the values that the server takes, and no other', (name, takes) => {
  const [path, filter] = of(name)
  expect(isFixed(path, filter)).toBe(true)
  const { hides, looks = {} } = KEEPS[path] as Keeps
  const mine = looks[filter] ?? Object.keys((hides[filter] as readonly [string, object])[1])
  const bare = [...new Set(mine.map((value) => (filter === 'sort' ? value.replace(/^-/, '') : value)))]
  expect(bare.filter((value) => !takes.includes(value))).toEqual(ONLY_PAGE[name] ?? [])
  expect(takes.filter((value) => !bare.includes(value))).toEqual(ONLY_SERVER[name] ?? [])
})
