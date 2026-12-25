// Every address of the console, with all its buttons there: each shows its key, and no key is
// for two things. A new page gets its line in `SAMPLES`.
import { afterEach, expect, it, vi } from 'vitest'
import { defineComponent, h, ref } from 'vue'
import readme from '../README.md?raw'
import { useKey } from '../src/keys'
import { changed } from '../src/notices'
import { inPage } from '../src/undos'
import { GLOBAL, GROUPS } from '../src/screens'
import { artifactOf, formOf, initiativeOf, LOOK, madeOf, REAL, taskOf, TASKS } from './answers'
import './drawing'
import { addressesSeen, type Answers, close, later, open, refused, row, settled } from './page'

afterEach(close)
const RUNS = '/api/levels/acme/runs'
const DOCS = '/api/levels/acme/documents'
const LOG = REAL.daily.offered
const aLog = { [`${DOCS}/${LOG.id}`]: REAL.daily.log, '/api/levels/acme/daily/due': REAL.due }
const linked = artifactOf('linked')
const personal = { ...linked, artifact: { ...linked.artifact, id: 'personal:A' } } // with every button
const { designs: DESIGNS } = REAL
const DESIGN = DESIGNS.design.id
const aDesign: Answers = {
  '/api/levels/acme/designs': { ...DESIGNS.list, found: 90 }, '/api/levels/acme/designs/templates': DESIGNS.templates, [`${DOCS}/words`]: REAL.documents.words,
  [`/api/levels/acme/designs/${DESIGN}`]: { ...DESIGNS.design, ticked: 1 }, [`${DOCS}/${DESIGN}`]: DESIGNS.document, [`${DOCS}/${DESIGN}/versions`]: { ...REAL.documents.versions, more: true },
  [`/api/levels/acme/artifacts/${DESIGN}`]: REAL.starts.page, // no project implements it yet
}
const STORAGE = '/api/levels/acme/storage'
const GRAPH = REAL.graph.level
const [scope] = REAL.storage.scopes.scopes
const many = { ...REAL.storage.scopes, scopes: Array.from({ length: 120 }, (_, at) => ({ ...scope, id: `S${at}`, name: `s${at}` })) }
const lots = { ...TASKS, tasks: Array.from({ length: 30 }, (_, at) => ({ ...TASKS.tasks[at % TASKS.tasks.length], id: `T${at}`, due: '2026-12-01', status: 'open' })), counts: { acme: { ...TASKS.counts.acme, done: 40 } } }
const weekly = { ...taskOf('repeats_and_is_done'), id: 'W', repeat: 'FREQ=WEEKLY;BYDAY=MO;COUNT=6', status: 'waiting' }
const MOVING = initiativeOf('moving')
const TABLE = '/api/levels/acme/lakes/table/sales.returns'
const returns = { ...REAL.lakes.table['sales.returns'], level: 'acme', columns: Array.from({ length: 30 }, (_, at) => ({ name: `c${at}`, type: 'string' })) }
const LAKES: Answers = {
  '/api/levels/acme/lakes': REAL.lakes.list, 'POST /api/levels/acme/lakes/facts': REAL.lakes.facts, '/api/levels/acme/lakes/last': REAL.lakes.last,
  [TABLE]: returns, [`${TABLE}/history`]: { ...REAL.lakes.history, more: true }, [`${TABLE}/links`]: REAL.lakes.links,
}
const LIBRARY = REAL.library
const [paper] = LIBRARY.list.files
const papers = { ...LIBRARY.list, files: Array.from({ length: 120 }, (_, at) => ({ ...paper, id: `L${at}`, tags: ['orders'], missing: at < 2 })), more: true }
const FILES = (['pdf', 'image', 'text', 'other', 'missing', 'trashed', 'personal'] as const).map((name) => LIBRARY.page[name])
const uses = Array.from({ length: 30 }, (_, at) => ({ ...LIBRARY.page.pdf.uses[0], id: `U${at}` }))
const ofLibrary: Answers = Object.fromEntries(FILES.flatMap((file) => [
  [`/api/levels/acme/library/${encodeURIComponent(file.id)}`, { ...file, uses }],
  [`/api/levels/acme/library/${encodeURIComponent(file.id)}/text`, LIBRARY.text],
  [`/api/levels/acme/artifacts/${encodeURIComponent(file.id)}`, LIBRARY.artifact],
]))
const PIPE = '/api/levels/acme/pipelines/pipeline/nightly'
const nightly = REAL.pipelines.one.nightly
const PIPELINES: Answers = {
  '/api/levels/acme/pipelines': REAL.pipelines.list,
  [PIPE]: { ...nightly, count: 40 },
  [`${PIPE}/revisions`]: { count: 40, revisions: Array.from({ length: 21 }, (_, at) => ({ ...REAL.pipelines.revisions.revisions[0], rev: 40 - at })) },
  [`${PIPE}/runs`]: { ...REAL.pipelines.runs.nightly, more: true },
}
const ofProject = { ...REAL.projects.one, secrets: [{ name: 'SFTP', profile: 'partner', approved: false }] }
const manyRuns = { runs: REAL.projects.runs.runs.slice(0, 3).map((one, at) => ({ ...one, run_id: `G${at}`, status: 'running' })), more: false }
const goingLog = { log: 'x', start: 5, end: 6, size: 6, live: true }
const PROJECTS: Answers = {
  '/api/levels/acme/projects': REAL.projects.list, '/api/levels/acme/projects/git': REAL.projects.git, '/api/levels/acme/projects/project/scn-extract': ofProject,
  '/api/levels/acme/projects/project/scn-extract/files': { ...REAL.projects.files, more: true }, '/api/levels/acme/runs/about': manyRuns,
  ...Object.fromEntries([0, 1, 2].flatMap((at) => [[`${RUNS}/G${at}`, { ...REAL.run, run_id: `G${at}`, status: 'running', result: null, can_cancel: true }], [`${RUNS}/G${at}/log`, goingLog]])),
}
const [, dev] = REAL.runtimes.list.runtimes as [object, { findings: object[] }]
const RUNTIMES: Answers = {
  ...PROJECTS, '/api/levels/acme/runtimes': { ...REAL.runtimes.list, runtimes: Array.from({ length: 12 }, (_, at) => ({ ...dev, name: `dev${at}`, scope: `runtimes/dev${at}` })) },
  '/api/levels/acme/runtimes/sizes': REAL.runtimes.sizes, '/api/levels/acme/runtimes/runtime/dev': REAL.runtimes.one.dev,
}
const VAULT = '/api/levels/acme/vault'
const ofVault: Answers = {
  [VAULT]: REAL.vault.list, [`${VAULT}/forms`]: REAL.vault.forms, [`${VAULT}/copied`]: REAL.vault.on,
  [`${VAULT}/profile/dwh`]: { ...REAL.vault.one.dwh, total: 20 }, [`${VAULT}/profile/partner`]: REAL.vault.one.partner,
  [`${VAULT}/profile/${REAL.vault.archived.profile.id}`]: REAL.vault.archived,
}
/** What each page is shown with: its address after the level, and what the server says there, so
 * that every button it can have is there. */
const SAMPLES: Record<string, { at: string; typed?: Record<string, string>; answers: Answers }> = {
  runs: {
    at: 'runs?status=failed',
    answers: { [RUNS]: { runs: [row('A'), row('B', { status: 'failed' })], more: true } },
  },
  sessions: {
    at: 'sessions',
    answers: { '/api/levels/acme/sessions': { sessions: [{ token: 'T', jobs: [], expires_at: null }] } },
  },
  'runs/:runId': {
    at: 'runs/A',
    answers: {
      [`${RUNS}/A`]: { run_id: 'A', operation: 'x.y', status: 'running', job: true, params: {}, children: [], artifacts: [], asks_for: [] },
      [`${RUNS}/A/log`]: { log: 'one\n', start: 5, end: 9, size: 9, live: true },
    },
  },
  presets: { at: 'presets', answers: { '/api/levels/acme/presets': REAL.presets } },
  knowledge: { at: 'knowledge?kind=decision', answers: { [DOCS]: { ...REAL.documents.list, more: true }, [`${DOCS}/words`]: REAL.documents.words } },
  documents: { at: 'documents', answers: { [DOCS]: { documents: [], more: false } } },
  'documents/:id': {
    at: `documents/${REAL.documents.document.id}`,
    answers: {
      [`${DOCS}/${REAL.documents.document.id}`]: REAL.documents.document,
      [`${DOCS}/${REAL.documents.document.id}/versions`]: { ...REAL.documents.versions, more: true },
      [`${DOCS}/words`]: REAL.documents.words,
    },
  },
  designs: { at: 'designs?stages=captured,designed&show=stages', typed: { title: 'o' }, answers: aDesign },
  'designs/new': { at: 'designs/new', answers: aDesign },
  design: { at: 'design', answers: {} },
  'design/:id': { at: `design/${DESIGN}`, answers: aDesign },
  daily: { at: 'daily', answers: { '/api/levels/acme/daily/today': LOG, ...aLog } },
  'daily/:day': { at: 'daily/2026-12-11', answers: { '/api/levels/acme/daily/2026-12-11': { ...REAL.daily.earlier, status: 'trashed' } } },
  'presets/:name': {
    at: 'presets/say-why',
    answers: { '/api/levels/acme/presets/say-why': REAL.preset, '/api/levels/acme/presets/say-why/run': { ...madeOf('asks'), dry_run: true } },
  },
  search: {
    at: 'search?type=scope', typed: { text: 'sales' },
    answers: { '/api/levels/acme/search': REAL.search, '/api/levels/acme/commands': { operations: REAL.operations } },
  },
  tools: {
    at: 'tools?of=alone',
    answers: {
      '/api/levels/acme/tools': { operations: Array.from({ length: 70 }, (_, at) => ({ ...REAL.tools.list.operations.find(({ kit, no_form }) => kit && no_form), name: `toolkit.k${at}` })) },
      '/api/levels/acme/presets': REAL.tools.presets,
    },
  },
  'commands/:operation': {
    at: 'commands/storage.create',
    answers: { '/api/levels/acme/commands/storage.create': { ...formOf('storage.create'), dry_run: true }, '/api/levels/acme/presets': REAL.tools.presets },
  },
  artifacts: {
    at: 'artifacts', typed: { text: 'x' },
    answers: {
      '/api/levels/acme/artifacts': { ...REAL.artifacts, more: true },
      '/api/levels/acme/artifacts/counts': REAL.artifact_counts,
      '/api/levels/acme/views': { views: [{ name: 'x', filter: { text: 'x', level: 'all' }, columns: [], sort: null, pinned: true }], pins: [], recent: [] },
    },
  },
  'artifacts/:id': {
    at: `artifacts/personal%3AA`,
    answers: { '/api/levels/acme/artifacts/personal%3AA': personal },
  },
  graph: {
    at: `graph?near=${GRAPH.nodes[0]?.id}&linked=true&picked=${GRAPH.nodes[1]?.id}`,
    answers: { '/api/levels/acme/graph': GRAPH },
  },
  lakes: { at: 'lakes?show=kept', answers: LAKES },
  'lakes/:name': { at: 'lakes/sales.returns', answers: LAKES },
  library: { at: 'library?type=pdf', answers: { '/api/levels/acme/library': papers } },
  'library/:id': { at: `library/${LIBRARY.page.pdf.id}`, answers: ofLibrary },
  pipelines: { at: 'pipelines?show=failed', typed: { filter: 'nightly' }, answers: PIPELINES },
  'pipelines/:name': { at: 'pipelines/nightly', answers: PIPELINES },
  projects: { at: 'projects?kind=library', typed: { text: 's' }, answers: PROJECTS },
  'projects/:name': { at: 'projects/scn-extract', answers: PROJECTS },
  runtimes: { at: 'runtimes?status=stale', answers: RUNTIMES },
  'runtimes/:name': { at: 'runtimes/dev', answers: RUNTIMES },
  notebooks: { at: 'notebooks', answers: { '/api/levels/acme/notebooks': REAL.notebooks.running, '/api/levels/acme/notebooks/beside': REAL.notebooks.beside } },
  vault: { at: 'vault?show=look', answers: ofVault },
  'vault/:profile': { at: 'vault/partner', answers: ofVault },
  promote: {
    at: 'promote?type=preset', // its dry run has no address of its own: promote.test.ts opens it
    answers: { '/api/levels/acme/promote': { things: [], counts: [{ type: 'preset', things: 0 }], words: 0 } },
  },
  queries: {
    at: 'queries?tag=sales',
    answers: { '/api/levels/acme/queries': { ...REAL.queries.library, found: 120 } },
  },
  'queries/:name': {
    at: 'queries/orders?rev=1',
    answers: { '/api/levels/acme/query/orders': REAL.queries.earlier },
  },
  tenants: { at: 'tenants', answers: { '/api/tenants': REAL.tenants } },
  'tenants/:name': {
    at: 'tenants/acme?new=yes',
    answers: { '/api/tenants': REAL.tenants, '/api/levels/acme/settings': REAL.settings.set },
  },
  storage: { at: 'storage', typed: { text: 's' }, answers: { [`${STORAGE}/scopes`]: many } },
  'storage/usage': { at: 'storage/usage', answers: { [`${STORAGE}/scopes`]: REAL.storage.scopes } },
  'storage/doctor': { at: 'storage/doctor', answers: { [`${STORAGE}/doctor`]: { look: { ...LOOK, doctors: LOOK.doctors.map((each) => ({ ...each, issues: Array.from({ length: 30 }, () => each.issues).flat() })) } } } },
  'storage/backups': { at: 'storage/backups', answers: { [`${STORAGE}/backups`]: { ...REAL.storage.backups, backups: Array.from({ length: 60 }, (_, at) => ({ ...REAL.storage.backups.backups[0], name: `b${at}` })) } } },
  'storage/scopes/:scope': {
    at: 'storage/scopes/sales', typed: { name: 'o' },
    answers: { [`${STORAGE}/scopes/sales`]: REAL.storage.scope.sales, [`${STORAGE}/scopes/sales/files`]: { ...REAL.storage.files.top, more: true } },
  },
  tasks: { at: 'tasks?priority=normal', answers: { '/api/levels/acme/tasks': lots } },
  initiatives: { at: 'initiatives?archived=yes', answers: { '/api/levels/acme/initiatives': REAL.initiatives.with_archived } },
  'initiatives/:id': { at: `initiatives/${MOVING.id}`, answers: { [`/api/levels/acme/initiatives/${MOVING.id}`]: MOVING } },
  'tasks/:id': { at: 'tasks/W', answers: { '/api/levels/acme/tasks/W': weekly } },
}
const SCREENS = GROUPS.flatMap((group) => group.screens)
const addresses = [
  ...SCREENS.flatMap((screen) => (screen.pages ?? [screen]).map(({ path }) => ({
    path, address: `/l/acme/${SAMPLES[path]?.at ?? path}`, typed: SAMPLES[path]?.typed, answers: SAMPLES[path]?.answers ?? {},
  }))),
  ...['contract', 'history', 'rows'].map((tab) => ({ path: 'lakes/:name', address: `/l/acme/lakes/sales.returns?tab=${tab}`, typed: undefined, answers: LAKES })),
  ...FILES.slice(1).map(({ id }) => ({ path: 'library/:id', address: `/l/acme/library/${encodeURIComponent(id)}`, typed: undefined, answers: ofLibrary })),
  ...['runs', 'revisions'].map((tab) => ({ path: 'pipelines/:name', address: `/l/acme/pipelines/nightly?tab=${tab}`, typed: undefined, answers: PIPELINES })),
  ...['dwh', REAL.vault.archived.profile.id].map((one) => ({ path: 'vault/:profile', address: `/l/acme/vault/${one}`, typed: undefined, answers: ofVault })),
  // with an edit that is not saved
  { path: 'queries/:name', address: '/l/acme/queries/orders', typed: undefined, answers: { '/api/levels/acme/query/orders': REAL.queries.typed.query } },
  { path: GLOBAL.path, address: '/global', typed: undefined, answers: {} },
]

/** The page with a notice that can be undone, and goes on, and a question that got no answer. */
async function all(address: string, answers: Answers, typed?: Record<string, string>) {
  const page = await open(address, { [`${RUNS}/counts`]: refused(500, 'X', 'no counts', 'Look.'), ...answers }, typed)
  await vi.dynamicImportSettled() // some pages come in a file of their own
  await settled()
  changed('Moved', inPage('acme', async () => {}), { act: { label: 'Open', run: () => undefined } })
  await settled()
  return page
}
/** What a person may write in: not a day, a number or a choice. */
const FIELDS = 'textarea, input:not([type]), input[type=text], input[type=search]'

it('what is typed in a field of any screen is in no address', async () => {
  const typedAt: string[] = []
  for (const { path, address, typed, answers } of addresses) {
    const page = await all(address, answers, typed)
    const seen = addressesSeen()
    for (const field of page.all<HTMLInputElement>(FIELDS)) {
      if (field.disabled || field.readOnly) continue
      field.value = 'zebra crossing'
      field.dispatchEvent(new Event('input', { bubbles: true }))
      await later(1000)
      if (typedAt.at(-1) !== path) typedAt.push(path)
    }
    expect(seen(), address).not.toMatch(/zebra|crossing/)
    vi.restoreAllMocks()
    close()
  }
  // with these among them, so that this has looked
  expect(typedAt).toEqual(expect.arrayContaining(['runs', 'knowledge', 'graph', 'library', 'library/:id', 'search', 'artifacts', 'queries', 'storage', 'storage/scopes/:scope', 'tasks', 'projects', 'projects/:name', 'designs', 'designs/new', 'design/:id']))
}, 30_000)
/** The line under a SQL box says what the button's Ctrl+Enter runs: that is the same key again. */
const keysOf = (page: Awaited<ReturnType<typeof open>>) => page.all('.keys:not(.focused)')
  .map((hint) => ({ keys: [...hint.querySelectorAll('kbd')].map((k) => k.textContent).join('+'), box: hint.closest('.sql-keys') }))
  .filter(({ keys, box }) => !box || keys !== 'Ctrl+Enter').map(({ keys }) => keys)

const [, letters = ''] = /A letter alone is ([^.]*)\./.exec(readme.replace(/\s+/g, ' ')) ?? []
const LETTERS = [...letters.matchAll(/`([A-Z])`/g)].map(([, key]) => key).sort()
const isLetter = (key: string) => /^[A-Z]$/.test(key)

it.each(addresses)('$address: every button shows its key, no key is twice, and a letter alone is one the README names', async ({ path, address, typed, answers }) => {
  const built = SCREENS.some((screen) => screen.pages?.some((page) => page.path === path))
  expect(!built || path in SAMPLES, `give ${path} its line in SAMPLES`).toBe(true)
  const page = await all(address, answers, typed)
  const buttons = page.all('button')
  expect(buttons.length).toBeGreaterThan(5)
  for (const button of buttons) expect(button.querySelector('kbd'), button.textContent ?? '').not.toBeNull()
  const keys = keysOf(page)
  expect(keys.filter((key, at) => keys.indexOf(key) < at)).toEqual([])
  expect(keys.filter((key) => isLetter(key) && !LETTERS.includes(key))).toEqual([])
  // a switch says whether it is on; nothing else sounds like one
  const switches = page.all('button[aria-pressed]').map((button) => (button.textContent ?? '').replace(/(Alt|Enter).*$|F$/, '').trim())
  expect(switches.filter((name) => !/^#|^(Columns|Options.*|With a broken link|Follow.*|Log of .*|Open this page beside.*|Mon|Tue|Wed|Thu|Fri|Sat|Sun|(captured|researching|designed|building|validated|reusable|in use|archived) \d+)$/.test(name))).toEqual([])
})

it('each letter alone that the README names is on a page', async () => {
  expect(LETTERS.length).toBeGreaterThan(0)
  const missing = new Set(LETTERS)
  for (const { address, typed, answers } of addresses.filter(({ path }) => path && path in SAMPLES)) {
    for (const key of keysOf(await all(address, answers, typed))) missing.delete(key)
    close()
    if (!missing.size) return // each page is opened above already: no more of them than it takes
  }
  expect([...missing]).toEqual([])
}, 30_000) // it opens a page after another, as the one above that types in them

it('the keys the README says the shell takes are those it takes', async () => {
  const page = await all('/l/acme/dictionaries', {})
  const [, said = ''] = /The shell has ([^.]*)\./.exec(readme.replace(/\s+/g, ' ')) ?? []
  const taken = [...said.matchAll(/`([^`]+)`/g)].map(([, key]) => key)
  const ownKeys = ['Alt+C'] // this page's own
  const levels = Array.from({ length: 9 }, (_, at) => `Alt+${at + 1}`)
  expect(taken.filter((key) => key !== 'Alt+1' && key !== 'Alt+9').sort()).toEqual(
    keysOf(page).filter((key) => ![...levels, ...ownKeys].includes(key)).sort(),
  )
})

it('a key for two things in one view is an error the page shows', async () => {
  const later = SCREENS.find((screen) => screen.path === 'dictionaries') ?? GLOBAL
  const twice = ref(true)
  later.pages = [{
    path: 'dictionaries', title: 'Dictionaries',
    view: defineComponent(() => {
      const none = () => undefined
      useKey(() => 'markVersion', none, { does: () => 'It' })
      useKey(() => (twice.value ? 'compare' : 'follow'), none, { does: () => 'That', enabled: () => false }) // also one that can't be pressed now
      return () => h('p', 'here')
    }),
  }]
  try {
    const page = await open('/l/acme/dictionaries')
    expect(page.the('main', '').textContent).toContain('here')
    expect(page.the('[role=alert]', '').textContent).toContain('PAGE_FAILED')
    expect(String(page.threw())).toContain('Alt+W')
    twice.value = false
    await settled()
    expect(page.threw()).toBeNull()
  } finally {
    delete later.pages
  }
})
