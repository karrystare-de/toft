// What was open for two seconds goes into Recent, and the level is told of it by its address (`src/recent.ts`): every
// page there is, and nothing of what was typed on it.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { KEEPS } from '../src/keeps'
import { newRouter } from '../src/router'
import { GROUPS } from '../src/screens'
import { GOES_ON, pageAt } from '../src/recent'
import { openIn } from '../src/screens/artifacts/address'
import { addresses, SAMPLES } from './addresses'
import { REAL } from './answers'
import kept from './kept.json'
import { type Answers, close, goTo, later, level as aLevel, open, refused, settled, START } from './page'

afterEach(close)
const SCREENS = GROUPS.flatMap(({ screens }) => screens)
const LEVEL = '/api/levels/acme'
const DOCUMENT = REAL.documents.document
const DOC = `documents/${DOCUMENT.id}`
type Page = Awaited<ReturnType<typeof open>>
interface Told { page: string; title: string }
const told = (page: Page, level = 'acme') => page.asked.filter(({ method, path }) => method === 'POST' && path === `/api/levels/${level}/pages/visit`).map(({ body }) => body as Told)
const pages = (page: Page) => told(page).map((one) => one.page)
/** A level with documents that each open. */
const SOME: Answers = {
  ...SAMPLES['documents/:id']?.answers,
  ...Object.fromEntries(['A', 'B', 'C'].map((id) => [`${LEVEL}/documents/${id}`, { ...DOCUMENT, id, title: `Document ${id}` }])),
}
/** Whether the browser's tab is in sight. */
function turn(hidden: boolean): void {
  vi.spyOn(document, 'hidden', 'get').mockReturnValue(hidden)
  document.dispatchEvent(new Event('visibilitychange'))
}
/** The browser's window is worked in, or another one is. `within`: what has the focus is a frame of the page. */
function focus(has: boolean, within = false): void {
  vi.spyOn(document, 'hasFocus').mockReturnValue(has || within)
  window.dispatchEvent(new Event(has ? 'focus' : 'blur'))
}

describe('a page', () => {
  it('counts once it was open for two seconds, and once', async () => {
    const page = await open(`/l/acme/${DOC}`, SOME)
    await later(1900)
    expect(told(page)).toEqual([])
    await later(200)
    expect(told(page)).toEqual([{ page: DOC, title: DOCUMENT.title }])
    await later(60_000) // it asks again and again what there is now
    expect(told(page)).toHaveLength(1)
  })
  it('leaves no trail while its reader walks on', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    for (const id of ['B', 'C', 'A', 'B']) {
      await later(1500)
      await goTo(`/l/acme/documents/${id}`)
    }
    expect(told(page)).toEqual([])
    await later(2000)
    expect(told(page)).toEqual([{ page: 'documents/B', title: 'Document B' }])
  })
  it('counts again when it is gone back to', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    await later(2000)
    await goTo('/l/acme/runs')
    await later(2000)
    await goTo('/l/acme/documents/A')
    await later(2000)
    expect(pages(page)).toEqual(['documents/A', 'runs', 'documents/A'])
  })
  it('is another with each filter that is picked, and the same with a tab or a day', async () => {
    const page = await open('/l/acme/runs', SAMPLES.runs?.answers)
    await later(1000)
    await goTo('/l/acme/runs?status=failed')
    await later(1500)
    expect(told(page)).toEqual([])
    await later(500)
    expect(told(page)).toEqual([{ page: 'runs?status=failed', title: 'Runs and jobs: Status failed' }])
    await goTo('/l/acme/runs?status=failed&children=1')
    await later(5000)
    expect(told(page)).toHaveLength(1)
  })
  it('has not begun while nobody sees it', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    await later(1000)
    turn(true)
    await later(60_000)
    expect(told(page)).toEqual([])
    turn(false)
    await later(1900)
    expect(told(page)).toEqual([])
    await later(200)
    expect(pages(page)).toEqual(['documents/A'])
  })
  it('that was opened behind another tab begins as it comes to the front', async () => {
    turn(true)
    const page = await open('/l/acme/documents/A', SOME)
    await later(60_000)
    expect(told(page)).toEqual([])
    turn(false)
    await later(2000)
    expect(pages(page)).toEqual(['documents/A'])
  })
  it('counts again each time that it comes to the front and stays there, as on the next morning', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    await later(2000)
    turn(true)
    await later(10 * 3_600_000)
    expect(told(page)).toHaveLength(1)
    turn(false)
    focus(true) // the window says so too, and it is one return
    await later(1900)
    expect(told(page)).toHaveLength(1)
    await later(60_000)
    expect(pages(page)).toEqual(['documents/A', 'documents/A'])
    turn(true)
    turn(false) // its reader only went by
    await later(1000)
    turn(true)
    await later(5000)
    expect(told(page)).toHaveLength(2)
  })
  it('counts again when it stayed in front and its window is worked in again', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    await later(2000)
    focus(false, true) // into a frame of the page, which is no other window
    focus(true)
    await later(5000)
    expect(told(page)).toHaveLength(1)
    focus(false)
    await later(10 * 3_600_000)
    expect(told(page)).toHaveLength(1)
    focus(true)
    await later(60_000)
    focus(true)
    await later(60_000)
    expect(pages(page)).toEqual(['documents/A', 'documents/A'])
  })
  it('of a thing that is not there is none', async () => {
    const gone = refused(404, 'NOT_FOUND', 'there is none', 'Look.')
    for (const path of ['lakes/a word that was typed', 'presets/none', 'templates/none', 'commands/no.such', 'documents/none', 'queries/none']) {
      const page = await open(`/l/acme/${encodeURI(path)}`, { [`${LEVEL}/lakes/table/a%20word%20that%20was%20typed`]: gone, [`${LEVEL}/presets/none`]: gone, [`${LEVEL}/templates/none`]: gone, [`${LEVEL}/commands/no.such`]: gone, [`${LEVEL}/documents/none`]: gone, [`${LEVEL}/query/none`]: gone })
      await vi.dynamicImportSettled()
      await later(5000)
      expect(told(page), path).toEqual([])
      close()
    }
  })
  it('beside the page counts too, and each by itself', async () => {
    const page = await open('/l/acme/documents/A', SOME)
    await later(2000)
    await page.press('Alt+J') // the same page on both sides
    await settled()
    await later(2000)
    expect(pages(page)).toEqual(['documents/A', 'documents/A'])
  })
  it('of a level that is archived is not told of, nor is Global’s', async () => {
    const page = await open('/l/acme/documents/A', { ...SOME, '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? aLevel('acme', one.number ?? 1, null, { status: 'archived' }) : one)) } })
    await later(5000)
    await goTo('/global')
    await later(5000)
    await goTo('/global/runs')
    await later(5000)
    expect(page.asked.filter(({ path }) => path.endsWith('/visit'))).toEqual([])
  })
  it('of Personal’s, opened there from a tenant, is in Recent of Personal', async () => {
    const page = await open('/l/acme/runs', { ...SOME, '/api/levels/personal/projects/project/scn-extract': SAMPLES['projects/:name']?.answers[`${LEVEL}/projects/project/scn-extract`] as object })
    await goTo('/l/personal/projects/scn-extract')
    await vi.dynamicImportSettled()
    await later(3000)
    expect([pages(page), told(page, 'personal').map((one) => one.page)]).toEqual([[], ['projects/scn-extract']])
  })
  it('that could not be kept says nothing to its reader', async () => {
    const page = await open('/l/acme/documents/A', { ...SOME, [`POST ${LEVEL}/pages/visit`]: refused(503, 'CATALOG_BUSY', 'another process has it', 'Try again.') })
    const before = page.text
    await later(2000)
    expect([pages(page), page.text, page.all('.notice').length]).toEqual([['documents/A'], before, 0])
  })
  it('has the lists that show Recent ask again', async () => {
    const page = await open('/l/acme/knowledge', SAMPLES.knowledge?.answers)
    const before = page.of('/pages').length
    await later(2000)
    expect([pages(page), page.of('/pages').length]).toEqual([['knowledge'], before + 1])
  })
})

it('an entry that opens over the Schedule counts as its own page does', async () => {
  const page = await open('/l/acme/schedule', SAMPLES['schedule/:id']?.answers)
  await vi.dynamicImportSettled()
  await later(2000)
  expect(pages(page)).toEqual(['schedule'])
  await page.click(page.the('.entry-link', 'Grants review'))
  await later(1900)
  expect(pages(page)).toEqual(['schedule'])
  await later(200)
  expect(told(page).at(-1)).toEqual({ page: expect.stringMatching(/^schedule\/\w{26}$/) as string, title: 'Grants review' })
  await page.press('Esc') // what is under it was told of before
  await later(5000)
  expect(pages(page)).toHaveLength(2)
})

// -- every address of the console ----------------------------------------------------------------------------

const KEPT = kept.pages
/** By the screen and the filter: the words that the server keeps it with, and what else it takes a name of. */
const FILTERS = KEPT.screens as Record<string, Record<string, { words: string[]; names: string[] }>>
/** What is in no address that is kept, put into each one that there is. */
const TYPED = 'what-somebody-typed'
const ODD = ['text', 'q', 'find', 'where', 'params', 'near', 'when', 'day', 'tab', 'of', 'about', 'picked', 'columns', 'sort', 'show', 'on', 'date', 'exact', 'secret']
/** Screens that are still to come: they go into no list. */
const COMING = [...SCREENS.filter((screen) => !screen.pages).map(({ path }) => path), 'recent'] // what was opened is no page to open again
const LEVELS = addresses.filter(({ address }) => address.startsWith('/l/acme/'))

it.each(LEVELS.map((one) => [one.address, one] as const))('%s is told of with nothing that was typed', async (_, { path, address, answers, typed }) => {
  const hides = Object.keys(KEEPS[path]?.hides ?? {})
  const more = ODD.filter((name) => !hides.includes(name) && !address.includes(`${name}=`)).map((name) => `${name}=${TYPED}`).join('&')
  const page = await open(`${address}${address.includes('?') ? '&' : '?'}${more}`, answers, Object.fromEntries(['text', ...Object.keys(typed ?? {})].map((name) => [name, TYPED])))
  await vi.dynamicImportSettled()
  await later(2500)
  const said = told(page)
  if (GOES_ON.includes(path)) return expect(said.every((one) => one.page.startsWith(`${path}/`))).toBe(true)
  if (COMING.includes(path)) return expect(said).toEqual([])
  const [one, ...others] = said
  expect(others).toEqual([])
  expect(one?.title).toBeTruthy()
  expect(JSON.stringify(said)).not.toContain(TYPED)
  const [at = '', query = ''] = (one?.page ?? '').split('?')
  const takes = FILTERS[at]
  if (takes) expect([...new URLSearchParams(query).keys()].filter((name) => !(name in takes))).toEqual([])
  else expect([at.split('/').slice(0, -1).join('/') in KEPT.things, query]).toEqual([true, ''])
})

// -- against what the server keeps (`kept.json`) -------------------------------------------------------------

const routed = (address: string) => pageAt(newRouter().resolve(`/l/acme/${address}`) as Parameters<typeof pageAt>[0], 'It')
it('knows the same screens as the server, each with the same filters in one order', () => {
  const paths = newRouter().getRoutes().map(({ path }) => path).filter((path) => path.startsWith('/l/:level/')).map((path) => path.slice('/l/:level/'.length))
  const screens = paths.filter((path) => !path.includes(':') && ![...GOES_ON, ...COMING].includes(path))
  expect(screens.sort()).toEqual(Object.keys(KEPT.screens))
  expect(paths.filter((path) => path.includes(':')).map((path) => path.replace(/\/:[^/]+$/, '')).sort()).toEqual(Object.keys(KEPT.things))
  for (const [screen, filters] of Object.entries(FILTERS).map(([screen, takes]) => [screen, Object.keys(takes)] as const)) {
    const all = [...filters].reverse().map((name) => `${name}=${nameOne(screen, name)}`).join('&')
    expect([...new URLSearchParams(routed(all ? `${screen}?${all}` : screen)?.page.split('?')[1]).keys()], screen).toEqual(filters)
  }
})
it('has each filter take the values that the server keeps it with, and no other', () => {
  for (const [screen, filters] of Object.entries(FILTERS)) for (const [filter, { words, names }] of Object.entries(filters)) {
    const [, says] = [KEEPS[screen]?.hides[filter] ?? filter].flat() as [string, unknown?]
    const mine = typeof says === 'object' ? Object.keys(says as object).filter(Boolean).sort() : null
    expect(names.length ? null : [...words].sort(), `${screen} ${filter}`).toEqual(mine)
  }
})
it('opens each thing where the server takes its page for that of its artifact', () => {
  const things = KEPT.things as Record<string, { types: string[]; by_name: boolean; named: string }>
  const ID = '01K00000000000000000000777'
  const opens = (type: string, kind: string | null = null) => {
    const parts = openIn('acme', { id: ID, type, name: 'orders', status: 'active', kind }).replace('/l/acme/', '').split('/')
    return { byName: parts.pop() !== ID, at: parts.join('/') }
  }
  const types = REAL.words.types.map(({ type }) => type).filter((type) => type !== 'echo')
  for (const type of types) {
    const { at, byName } = opens(type)
    expect([at, things[at]?.types.some((one) => one === type || one === '*'), things[at]?.by_name], type).toEqual([at, true, byName])
  }
  expect(opens('document', 'design')).toEqual({ at: 'design', byName: false })
  // and no type is taken for one that opens elsewhere: a project is a scope too, whose files are shown there
  const elsewhere = Object.entries(things).flatMap(([at, { types }]) => types.filter((type) => type !== '*' && opens(type).at !== at).map((type) => `${at} ${type}`))
  expect(elsewhere).toEqual(['design document', 'storage/scopes project'])
  expect(Object.entries(things).filter(([, { named }]) => named !== '{}').map(([at, { named }]) => [at, named])).toEqual([['templates', '{} template']])
})
/** A value that the filter of a screen can have. */
function nameOne(screen: string, filter: string): string {
  const [, says] = [KEEPS[screen]?.hides[filter] ?? filter].flat() as [string, unknown?]
  return typeof says === 'object' ? Object.keys(says as object).find(Boolean) ?? '' : '01K00000000000000000000021'
}
it.each(Object.entries(KEPT.as_kept))('writes %s as the server does', (address, as) => {
  expect(routed(address)?.page).toBe(as)
})
it('calls a list by its screen and its filters, and leaves out what an update took away', () => {
  expect(routed('knowledge?kind=decision&tags=orders,eu')?.title).toBe('Knowledge base: Kind decision · Tag orders, eu')
  expect(routed('tasks?initiative=01K00000000000000000000021&priority=high')?.title).toBe('Tasks: Priority high · Initiative 01K00000000000000000000021') // the server says its name
  expect(routed('runs?artifact=01K00000000000000000000021')?.title).toBe('Runs and jobs: Artifact 01K00000000000000000000021')
  expect(routed('designs?stages=building,polished')?.page).toBe('designs?stages=building')
  expect(routed('runs?status=toString')).toEqual({ level: 'acme', page: 'runs', title: 'Runs and jobs' })
  expect(routed(`knowledge?tags=${'x'.repeat(300)}`)?.title).toHaveLength(200)
})
it('keeps no page of another level, and none that goes on to another', () => {
  expect([routed('tenants/beta'), routed('documents'), routed('design'), routed('nowhere')]).toEqual([null, null, null, null])
  expect(routed('tenants/acme')?.page).toBe('tenants/acme')
})
