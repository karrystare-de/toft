// The one table of what each screen keeps (`src/keeps.ts`), against the pages themselves. A page with
// filters that is new, or a filter, fails here until the table says of it: kept and it hides something,
// kept and it hides nothing, not kept as only a link sets it, or no filter at all.
import { afterEach, expect, it, vi } from 'vitest'
import type * as Filters from '../src/filters'
import { type Keeps, KEEPS, keepsAt, saidOf } from '../src/keeps'
import { SCREENS } from '../src/screens'
import { DATES } from '../src/screens/artifacts/filters'
import { NAMES as INITIATIVES } from '../src/screens/initiatives/initiatives'
import { GROUPS } from '../src/screens/library/kinds'
import { STATUSES } from '../src/screens/library/list'
import { NEVER, NEWER } from '../src/screens/pipelines/words'
import { DUE_NAMES } from '../src/screens/tasks/tasks'
import { close, open } from './page'

const used = vi.hoisted(() => ({ all: [] as { picked: readonly string[]; typed: readonly string[] }[] }))
vi.mock('../src/filters', async (original) => {
  const real = await original<typeof Filters>()
  return { ...real, useFilters: (picked: readonly string[], typed: readonly string[] = []) => { used.all.push({ picked, typed }); return real.useFilters(picked, typed) } }
})
afterEach(() => { close(); used.all.length = 0 })

const PAGES = [...new Set(SCREENS.flatMap(({ pages }) => pages ?? []).map(({ path }) => path).filter((path) => !path.startsWith('global')))]
const namesOf = ({ hides, looks = [], links = [], places = [] }: Keeps) => [...Object.keys(hides), ...looks, ...links, ...places]

it.each(PAGES.filter((path) => !path.includes(':')))('%s says of each of its filters what becomes of it', async (path) => {
  await open(`/l/acme/${path}`)
  const picked = [...new Set(used.all.flatMap((one) => one.picked))]
  expect(picked.sort()).toEqual([...new Set(KEEPS[path] ? namesOf(KEEPS[path]) : [])].sort())
  // what is typed to find something is in no list: nothing would keep it, and "Clear filters" drops it
  for (const { typed } of used.all) expect(typed.filter((name) => KEEPS[path] && namesOf(KEEPS[path]).includes(name))).toEqual([])
})
it('has no page that there is not, names each filter once, and keeps nothing of one thing’s page nor in Global', () => {
  expect(Object.keys(KEEPS).filter((path) => !PAGES.includes(path))).toEqual([])
  for (const [path, keeps] of Object.entries(KEEPS)) expect(new Set(namesOf(keeps)).size, path).toBe(namesOf(keeps).length)
  expect(['/l/acme/runs/01', '/l/acme/lakes/lake%2Forders', '/global/runs', '/l/acme/sessions', '/l/acme/toString', '/', '/l/%E0%A4%A/runs'].map(keepsAt)).toEqual(Array(7).fill(null))
  expect(keepsAt('/l/acme/storage/trash')).toMatchObject({ level: 'acme', screen: 'storage/trash' })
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
  same('runs', 'opened_by', [['cli', 'the CLI'], ['-', 'not known']])
  same('knowledge', 'level', [['tenant', 'acme'], ['personal', 'Personal']])
  same('tasks', 'initiative', [['i1', '<i1>']])
  same('designs', 'stages', [['in_review,done', 'in review, done']])
  same('artifacts', 'tags', [['a_b,\u202Ec', 'a_b, ⟨202E⟩c']])
})
it('says nothing of a value that shows more, not less', () => {
  for (const path of ['artifacts', 'library', 'knowledge']) expect(said(path, 'status')('all')).toBe('')
})
