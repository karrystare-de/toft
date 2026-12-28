// Where an artifact opens, whichever way one gets to it: on the screen that is its type's, by the one
// table in `src/screens/artifacts/address.ts`. Ctrl+K, a link in a document and what a run touched are
// tried here with each type that the server knows.
import { afterEach, describe, expect, it } from 'vitest'
import { newRouter } from '../src/router'
import ArtifactPage from '../src/screens/artifacts/ArtifactPage.vue'
import { endOf, hasPage, NO_PAGE, openIn } from '../src/screens/artifacts/address'
import { SAMPLES } from './addresses'
import { projectOf, REAL } from './answers'
import { type Answers, close, later, open, settled } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const ID = '01K00000000000000000000777'
const OTHER = '01K00000000000000000000778'
const at = () => location.pathname
/** The types that the server registers, as `artifacts.types` says them; `echo` is of a plugin for tests. */
const TYPES = REAL.words.types.map(({ type }) => type).filter((type) => type !== 'echo')
/** Where each opens in acme: active, called orders. */
const THERE: Record<string, string> = {
  document: `documents/${ID}`, task: `tasks/${ID}`, initiative: `initiatives/${ID}`, library_file: `library/${ID}`, lake_table: 'lakes/orders', pipeline: 'pipelines/orders', query: 'queries/orders',
  schedule_entry: `schedule/${ID}`, preset: 'presets/orders', scope: 'storage/scopes/orders', lake: 'storage/scopes/orders', project: 'projects/orders', runtime: 'runtimes/orders', profile: 'vault/orders', template: 'templates/orders', notebook: `artifacts/${ID}`,
}
const one = (type: string, more = {}) => ({ id: ID, type, name: 'orders', status: 'active', kind: null, ...more })

describe('each type of the server', () => {
  it('opens on the screen that is its own, or is named as one that has none', () => {
    expect(TYPES.length).toBeGreaterThan(12)
    expect(Object.keys(THERE).sort()).toEqual([...TYPES].sort())
    const router = newRouter()
    for (const type of TYPES) {
      const address = openIn('acme', one(type))
      expect(address, type).toBe(`/l/acme/${THERE[type]}`)
      const [match] = router.resolve(address).matched.slice(-1)
      const isPlain = match?.components?.default === ArtifactPage
      expect(match?.path, type).toMatch(/:\w+$/) // a page for one, not the screen's list
      expect(isPlain, `${type}: give it a line in PAGES, or say in NO_PAGE why it has none`).toBe(type in NO_PAGE)
      expect(hasPage(one(type)), type).toBe(!isPlain)
    }
  })
  it('a design on its own screen, which is a document to the server', () => {
    expect(openIn('acme', one('document', { kind: 'design' }))).toBe(`/l/acme/design/${ID}`)
    expect(openIn('acme', one('task', { kind: 'design' }))).toBe(`/l/acme/tasks/${ID}`)
  })
  it.each(TYPES)('%s: what is archived opens where that is said, never a page that has another thing of the name', (type) => {
    const byName = !THERE[type]?.endsWith(ID)
    const where = type === 'profile' ? `vault/${ID}` : byName ? `artifacts/${ID}` : THERE[type] // the vault keeps its settings
    expect(openIn('acme', one(type, { status: 'archived' }))).toBe(`/l/acme/${where}`)
    expect(openIn('acme', one(type, { name: null }))).toBe(`/l/acme/${byName ? `artifacts/${ID}` : THERE[type]}`)
  })
  it.each(TYPES)('%s: so does what is superseded, but for a table and a scope, whose names stay theirs', (type) => {
    const byName = ['query', 'pipeline', 'preset', 'template', 'project', 'runtime', 'profile'].includes(type)
    expect(openIn('acme', one(type, { status: 'superseded' }))).toBe(`/l/acme/${byName ? `artifacts/${ID}` : THERE[type]}`)
  })
  it.each(TYPES)('%s: personal’s opens where a tenant can read it, or at Personal', (type) => {
    const theirs = one(type, { id: `personal:${ID}`, name: 'personal:orders' })
    const own = ['project', 'runtime', 'profile'].includes(type)
    const there = THERE[type] ?? ''
    expect(openIn('acme', theirs)).toBe(own ? `/l/personal/${there}` : `/l/acme/${there.replace(/(orders|\w{26})$/, 'personal%3A$1')}`)
    expect(openIn('acme', { ...theirs, name: 'orders' })).toBe(openIn('acme', theirs)) // as some lists say it
  })
  it.each(TYPES)('%s: a name with every mark that an address reads as its own is the name on its page', (type) => {
    for (const name of ['a/b', 'c#d', '50%', '%2F', 'who?', 'đối soát', 'a b', 'personal', '..']) {
      const { params } = newRouter().resolve(openIn('acme', one(type, { name })))
      expect(Object.values(params).at(-1), name).toBe(THERE[type]?.endsWith(ID) ? ID : name)
    }
  })
  it('a template by the kind that it is of, which its name says', () => {
    expect(openIn('acme', one('template', { name: 'data pipeline template' }))).toBe('/l/acme/templates/data%20pipeline')
    expect(openIn('acme', one('template', { id: `personal:${ID}`, name: 'personal:decision template' }))).toBe('/l/acme/templates/personal%3Adecision')
  })
  it('the other end of a link the same, and a run as a run', () => {
    const link = { link_id: 'L', direction: '->' as const, type: 'uses', id: ID, end_type: 'query', kind: null, name: 'orders', status: 'active', written_by: 'owner' }
    expect(endOf('acme', link)).toBe('/l/acme/queries/orders')
    expect(endOf('acme', { ...link, end_type: 'document', kind: 'design' })).toBe(`/l/acme/design/${ID}`)
    expect(endOf('acme', { ...link, id: 'run:R', end_type: 'run' })).toBe('/l/acme/runs/R')
  })
})

/** A link that is put together where it is shown is told no archive, no design and no other level: the
 * table is. So every address of one thing comes from there, but for these. */
describe('no address of one thing is put together by hand', () => {
  /** Its own screen's folder knows what it lists, and that it is there under its name. */
  const OWN: Record<string, string> = {
    queries: 'queries', pipelines: 'pipelines', lakes: 'lakes', tasks: 'tasks', initiatives: 'initiatives', library: 'library', schedule: 'schedule',
    vault: 'vault', projects: 'projects', runtimes: 'runtimes', storage: 'storage', designs: 'design', runs: 'presets', templates: 'templates',
  }
  const REASONS: Record<string, string> = {
    'screens/artifacts/address.ts': 'the table itself',
  }
  const ONES = new Set([...Object.values(THERE).map((address) => address.split('/')[0]), 'design'].filter((one) => one !== 'artifacts'))
  const sources = import.meta.glob<string>('../src/**/*.{ts,vue}', { query: '?raw', import: 'default', eager: true })
  /** What each call of `pageIn` in `text` is given. */
  function given(text: string): string[][] {
    return [...text.matchAll(/\bpageIn\(/g)].map(({ index, 0: { length } }) => {
      const all = ['']
      let deep = 0
      for (const one of text.slice(index + length)) {
        if ('([{'.includes(one)) deep += 1
        if (')]}'.includes(one) && (deep -= 1) < 0) break
        if (one === ',' && !deep) all.push('')
        else all[all.length - 1] += one
      }
      return all.map((each) => each.trim())
    })
  }
  /** Whether it is the address of one thing, on a screen that its folder is not of. */
  const isByHand = (folder: string | undefined, [, screen = '', ...more]: string[]): boolean => {
    const at = /^'([\w-]+)'$/.exec(screen)?.[1]
    if (!more.length || at === 'storage' && more[0] !== "'scopes'") return false
    return at === undefined ? !screen.startsWith('...') : ONES.has(at) && OWN[folder ?? ''] !== at
  }
  const all = Object.entries(sources).map(([path, text]) => ({ path: path.replace('../src/', ''), text }))
  it('in any file but those that say why', () => {
    expect(all.length).toBeGreaterThan(200)
    const found = all.flatMap(({ path, text }) => given(text).filter((args) => isByHand(/^screens\/([^/]+)/.exec(path)?.[1], args)).map((args) => `${path}: pageIn(${args.join(', ')})`))
    expect(found.filter((one) => !REASONS[one.split(':')[0] ?? ''])).toEqual([])
    expect(Object.keys(REASONS).filter((path) => path !== 'screens/artifacts/address.ts' && !found.some((one) => one.startsWith(`${path}:`)))).toEqual([]) // each is needed
  })
  it('and it is seen where it is done', () => {
    const [args = []] = given("`pageIn(level, 'queries', nameOf(run, 1))`")
    expect(args).toEqual(['level', "'queries'", 'nameOf(run, 1)'])
    expect([isByHand('runs', args), isByHand('queries', args), isByHand(undefined, args)]).toEqual([true, false, true])
    expect(isByHand('vault', ['level', 'TO[type]', 'name'])).toBe(true)
    expect(isByHand('documents', ['level', "'documents'", 'line.id'])).toBe(true) // it may be a design
    expect([isByHand('runs', ['level', "'runs'", 'id']), isByHand('runs', ['level', "'queries'"]), isByHand('runs', ['level', "'storage'", "'trash'"])]).toEqual([false, false, false])
  })
  it('nor written out', () => {
    expect(all.filter(({ path, text }) => !['levels.ts', 'router.ts', 'screens.ts'].includes(path) && /[`'"]\/l\/(\$\{|\w)/.test(text)).map(({ path }) => path)).toEqual([])
  })
})

describe('Ctrl+K', () => {
  async function palette(hit: object, answers: Answers = {}) {
    const page = await open('/l/acme/sessions', { [`${LEVEL}/search`]: { artifacts: [{ ...REAL.search.artifacts[0], snippet: '', ...hit }], more: false }, ...answers })
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'zz orders')
    await later(100)
    return page
  }
  it.each(TYPES)('opens a %s on its screen, and has it among what was used last', async (type) => {
    const page = await palette(one(type))
    await page.press('Enter')
    expect(at()).toBe(`/l/acme/${THERE[type]}`)
    await settled()
    // a page that knows which artifact it shows says so itself, as below: the others are told here
    expect(page.of(`/artifacts/${ID}/visit`, 'POST')).toHaveLength(['runtime', 'scope', 'lake'].includes(type) ? 1 : 0)
  })
  it('says before that a runtime of Personal’s opens there, as a tenant has no page for it', async () => {
    const page = await palette(one('runtime', { id: `personal:${ID}`, name: 'personal:orders' }))
    expect(page.the('.palette [role=option]', 'personal:orders').textContent).toContain('opens in Personal')
    await page.press('Enter')
    expect(at()).toBe('/l/personal/runtimes/orders')
  })
  it('opens what was used last, and what is pinned, where it is now', async () => {
    const kept = (type: string, more = {}) => ({ ...one(type, more), at: '2026-12-22T14:00:00.000+00:00' })
    const views = { views: [], pins: [kept('query')], recent: [kept('query'), kept('preset', { id: OTHER, status: 'archived' })] }
    for (const [down, address] of [[0, '/l/acme/queries/orders'], [1, `/l/acme/artifacts/${OTHER}`]] as const) {
      const page = await palette({}, { [`${LEVEL}/views`]: views })
      await page.fill('Search and commands', '')
      // the query stands above as it is pinned, and not a second time
      expect(page.all('.palette [role=option]').slice(0, 2).map((one) => one.textContent?.includes('archived'))).toEqual([false, true])
      for (let i = 0; i < down; i += 1) await page.press('ArrowDown')
      await page.press('Enter')
      expect(at()).toBe(address)
      close()
    }
  })
  it('puts no word that was typed into an address, or into what the browser keeps', async () => {
    const page = await palette(one('query'))
    await page.press('Enter')
    expect(`${location.href} ${JSON.stringify(window.history.state)} ${JSON.stringify({ ...localStorage, ...sessionStorage })}`).not.toMatch(/zz/)
    await page.press('Ctrl+K')
    expect((document.activeElement as HTMLInputElement).value).toBe('')
  })
})

describe('a link on a page', () => {
  const DESIGN = `/l/acme/design/${ID}`
  const QUERY = REAL.queries.typed.query
  const [document, use, artifact] = [REAL.documents.list.documents[0], REAL.library.page.pdf.uses[0], REAL.artifact.linked]
  const aDesign = { id: ID, title: 'Orders extract', kind: 'design' }
  const DOCS = SAMPLES.knowledge?.answers ?? {}
  const FILE = REAL.library.page.pdf
  const asCopy = (original: object): [string, Answers] => ['queries/orders', {
    [`${LEVEL}/query/orders`]: QUERY, [`${LEVEL}/made-from/${QUERY.query.id}`]: { original: { ...REAL.use.of_query.original, ...original } },
  }]
  const superseded = (by: object | null): [string, Answers] => [`artifacts/${artifact.artifact.id}`, {
    [`${LEVEL}/artifacts/${artifact.artifact.id}`]: { ...artifact, artifact: { ...artifact.artifact, status: 'superseded', superseded_by: ID }, superseded_by: by && { id: ID, ...by } },
  }]
  it.each<[string, [string, Answers], string, string]>([
    ['Knowledge, to a design', ['knowledge', { ...DOCS, [`${LEVEL}/documents`]: { ...REAL.documents.list, documents: [{ ...document, ...aDesign }] } }], 'Orders extract', DESIGN],
    ['Library, to a design that shows the file', ['library', { [`${LEVEL}/library`]: { files: [REAL.library.list.files[0]], uses: { [REAL.library.list.files[0]?.id ?? '']: [{ ...use, ...aDesign }] }, more: false } }], 'Orders extract', DESIGN],
    ['a file, to a design that shows it', [`library/${FILE.id}`, { ...SAMPLES['library/:id']?.answers, [`${LEVEL}/library/${FILE.id}`]: { ...FILE, uses: [{ ...use, ...aDesign }] } }], 'Orders extract', DESIGN],
    ['a copy, to the design that it was made of', asCopy({ id: ID, type: 'document', kind: 'design', name: 'Orders extract' }), 'Orders extract', DESIGN],
    ['a copy, to a query that is archived there', asCopy({ id: ID, type: 'query', kind: null, name: 'personal:orders', status: 'archived' }), 'personal:orders', `/l/acme/artifacts/${ID}`],
    ['one that is superseded, to the query that took its place', superseded({ type: 'query', kind: null, name: 'orders2', status: 'active' }), 'orders2', '/l/acme/queries/orders2'],
    ['to one that is superseded itself', superseded({ type: 'query', kind: null, name: 'orders2', status: 'superseded' }), 'orders2', `/l/acme/artifacts/${ID}`],
    ['to a design', superseded({ type: 'document', kind: 'design', name: 'Orders extract', status: 'active' }), 'Orders extract', DESIGN],
    ['a query, to a design that explains it', ['queries/orders', { [`${LEVEL}/query/orders`]: { ...QUERY, links: [{ link_id: 'L', direction: '<-', type: 'explains', id: ID, end_type: 'document', kind: 'design', name: 'Orders extract', status: 'active', written_by: 'owner' }] } }], 'Orders extract', DESIGN],
    ['a table, to a design that explains it', ['lakes/sales.returns', { ...SAMPLES['lakes/:name']?.answers, [`${LEVEL}/lakes/table/sales.returns/links`]: { links: [{ id: ID, type: 'document', kind: 'design', name: 'Orders extract', status: 'active', link: 'explains', out: false }], level: 'acme' } }], 'Orders extract', DESIGN],
  ])('of %s', async (_, [at, answers], name, address) => {
    const page = await open(`/l/acme/${at}`, answers)
    await later(300)
    expect([...new Set(page.all('main a').filter((link) => link.textContent?.trim() === name).map((link) => link.getAttribute('href')))]).toEqual([address])
  })
  it('a new design that Knowledge makes opens as one', async () => {
    const page = await open('/l/acme/knowledge', { ...DOCS, [`${LEVEL}/documents`]: REAL.documents.list, [`POST ${LEVEL}/documents/new`]: { ...REAL.documents.made, id: ID } })
    await page.press('Alt+N')
    await page.fill('Title', 'Orders extract')
    await page.fill('Kind', 'design')
    await page.press('Ctrl+Enter')
    await later(300)
    expect(at()).toBe(DESIGN)
  })
})

/** What was opened last is first in Ctrl+K, by whatever way it was opened: its page says so. */
describe('a page says what was opened', () => {
  const { answers: KNOWN } = SAMPLES['vault/:profile'] ?? {}
  const pages: [path: string, sample: string, id: string | undefined, more?: Answers][] = [
    ['queries/orders', '', REAL.queries.typed.query.query.id, { [`${LEVEL}/query/orders`]: REAL.queries.typed.query }],
    ['presets/say-why', 'presets/:name', REAL.preset.id], ['tasks/W', 'tasks/:id', (SAMPLES['tasks/:id']?.answers[`${LEVEL}/tasks/W`] as { id: string }).id],
    ['projects/scn-extract', 'projects/:name', projectOf('one').id], ['pipelines/nightly', 'pipelines/:name', REAL.pipelines.one.nightly.id],
    ['vault/dwh', '', REAL.vault.one.dwh.profile.artifact_id ?? '', KNOWN], [`vault/${REAL.vault.archived.profile.id}`, '', REAL.vault.archived.profile.artifact_id ?? '', KNOWN],
    ['lakes/sales.returns', 'lakes/:name', REAL.lakes.table['sales.returns'].artifact_id ?? ''],
  ]
  it.each(pages)('%s, once, and by no other name', async (path, sample, id, more) => {
    expect(id).toMatch(/^\w+$/)
    const page = await open(`/l/acme/${path}`, more ?? SAMPLES[sample]?.answers)
    await later(31_000) // it asks again and again what there is now
    expect(page.asked.filter((one) => one.path.endsWith('/visit')).map((one) => one.path)).toEqual([`${LEVEL}/artifacts/${id}/visit`])
  })
  it('Personal’s that a tenant’s Ctrl+K opened there is among what was used last here', async () => {
    const page = await open('/l/acme/sessions', { [`${LEVEL}/search`]: { artifacts: [{ ...REAL.search.artifacts[0], snippet: '', ...one('project', { id: `personal:${ID}`, name: 'personal:orders' }) }], more: false } })
    await page.press('Ctrl+K')
    await page.fill('Search and commands', 'zz orders')
    await later(100)
    await page.press('Enter')
    expect(page.of('/visit', 'POST').map((asked) => asked.path)).toEqual([`${LEVEL}/artifacts/personal%3A${ID}/visit`])
  })
})

describe('what a run touched', () => {
  it('opens each on its screen, and says what is gone', async () => {
    const touched = [...TYPES.map((type, place) => ({ ...one(type), name: `orders${place}`, read_only: false })), one('query', { id: `personal:${ID}`, name: 'personal:orders', read_only: true }), { id: 'GONE', type: null, name: null, status: 'missing', kind: null, read_only: null }]
    const page = await open('/l/acme/runs/A', { [`${LEVEL}/runs/A`]: { ...REAL.run.succeeded, run_id: 'A', artifacts: touched } })
    const links = page.all('[data-artifact] a').map((link) => link.getAttribute('href'))
    expect(links).toEqual([...TYPES.map((type, place) => `/l/acme/${THERE[type]?.replace(/orders$/, `orders${place}`)}`), '/l/acme/queries/personal%3Aorders'])
    expect(page.the('[data-artifact]', 'GONE').textContent).toContain('gone')
  })
})
