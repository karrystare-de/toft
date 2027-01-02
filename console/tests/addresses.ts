// Every address of the console, each with what the server says there, so that every button it can have
// is there. A new page gets its line in `SAMPLES`.
import { vi } from 'vitest'
import { changed, nextAct } from '../src/notices'
import { inPage } from '../src/undos'
import { GLOBAL, GROUPS } from '../src/screens'
import { artifactOf, DAYS, formOf, initiativeOf, LOOK, madeOf, REAL, taskOf, TASKS, WEEKS } from './answers'
import './drawing'
import { REVIEW, SCHEDULED } from './scheduling'
import { type Answers, type Asked, open, refused, row, settled, undoneBy } from './page'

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
const TODAY = DAYS.whole
const [due] = TODAY.tasks.tasks.due
const [, failed] = TODAY.failures.failures.runs
/** More of each part than it shows at first, some of it older than the last visit, and what only shows then. */
export const A_DAY: Answers = Object.fromEntries(Object.entries({
  ...TODAY,
  tasks: { ...TODAY.tasks, tasks: { due: [...TODAY.tasks.tasks.due, ...Array.from({ length: 8 }, (_, at) => ({ ...due, id: `D${at}`, title: `More ${at}` }))], total: 30, late: 9 } },
  failures: { ...TODAY.failures, failures: { runs: [...TODAY.failures.failures.runs.slice(0, 2), ...Array.from({ length: 6 }, (_, at) => ({ ...failed, run_id: `F${at}`, ended_at: '2026-12-16T12:00:00.000+00:00', older: true }))], total: 90, since: '2026-12-14T11:59:00.000+00:00', back_to: '2026-12-14T12:00:00.000+00:00', older: 88 } },
  pipelines: { ...TODAY.pipelines, pipelines: { behind: ['nightly', 'weekly'].map((name) => ({ id: name, name, rev: 3, last_run: 'A', last_status: 'success', last_started: '2026-12-21T01:00:00+00:00', problem: null, newer: [{ table: 'sales.orders', at: '2026-12-22T13:00:00+00:00' }], after: [] })), total: 9, not_known: 1 } },
}).map(([part, answer]) => [`/api/levels/acme/today/${part}`, answer]))
const WEEK = WEEKS.whole
const { open: { open: toDecide }, done: { done: gotDone }, written: { written: wrote }, failed: { failed: wentWrong } } = WEEK
/** `count` more like the first of `rows`, each with an id of its own. */
const andMore = <Row extends object>(rows: readonly Row[], count: number, name: string, key: string): Row[] =>
  [...rows, ...Array.from({ length: count }, (_, at) => ({ ...rows[0], [key]: `${name}${at}` }) as Row)]
/** More of each part than it shows at first, and more than the server names. */
export const A_WEEK: Answers = Object.fromEntries(Object.entries({
  done: { ...WEEK.done, done: { ...gotDone, tasks: andMore(gotDone.tasks, 15, 'N', 'id'), total: 700 } },
  open: { ...WEEK.open, open: { ...toDecide, to_decide: 24, tasks: andMore(toDecide.tasks, 11, 'O', 'id'), captures: andMore(toDecide.captures, 11, 'C', 'id'), planned: { ...toDecide.planned, tasks: andMore(toDecide.planned.tasks, 11, 'P', 'id'), total: 40 } } },
  written: { ...WEEK.written, written: { ...wrote, documents: andMore(wrote.documents, 11, 'D', 'id'), total: 600 } },
  failed: { ...WEEK.failed, failed: { ...wentWrong, runs: andMore(wentWrong.runs, 11, 'F', 'run_id'), total: 900 } },
}).flatMap(([part, answer]) => ['this', '2026-W51'].map((week) => [`/api/levels/acme/review/${week}/${part}`, answer])))
let filings = 0
/** An Inbox that takes each change, and says it of another title, so that each has a notice of its own. */
export const FILES_IT: Answers = Object.fromEntries([
  ['/api/levels/acme/inbox', REAL.inbox.found],
  ...(['sort', 'delete'] as const).map((what) => [`POST /api/levels/acme/inbox/${what}`, ({ body }: Asked) => {
    if ((body as { dry_run?: boolean }).dry_run) return REAL.inbox.dry
    const [one] = REAL.inbox[what === 'sort' ? 'sorted' : 'deleted'].captures.filter((each) => each.changes)
    return { ...REAL.inbox.deleted, changed: 1, captures: [{ ...one, name: `One ${filings += 1}` }], ...undoneBy() }
  }]),
])
/** A Review queue that has something of each sort, and more than it shows of the last. */
const QUEUE: Answers = {
  ...FILES_IT, '/api/levels/acme/review-queue': { ...REAL.review.found, counts: { ...REAL.review.found.counts, stale: 120 } }, '/api/levels/personal/review-queue/counts': { waiting: 4 },
  'POST /api/levels/acme/review-queue/still-right': () => ({ ...REAL.review.right, title: `One ${filings += 1}`, ...undoneBy() }),
  'POST /api/levels/acme/review-queue/tick': () => ({ ...REAL.review.ticked, title: `One ${filings += 1}`, ...undoneBy() }),
}
const TEMPLATES = '/api/levels/acme/templates'
/** One of the tenant's own, with a field of its own and two versions. */
export const aTemplate: Answers = {
  [`${TEMPLATES}/decision`]: REAL.templates.page, [`${TEMPLATES}/decision/versions`]: REAL.templates.versions,
  [`POST ${TEMPLATES}/decision/save`]: () => ({ ...REAL.templates.saved, ...undoneBy() }), [`POST ${TEMPLATES}/decision/reset`]: () => ({ ...REAL.templates.reset, ...undoneBy() }),
}
/** The same with something typed that is not saved: Save and Drop the changes have a use. */
const typedOver: Answers = { ...aTemplate, '/api/levels/acme/drafts/docs.template_save%3Adecision/typed': { typed: {
  save: 'docs.template_save', of: 'decision', texts: { text: `${REAL.templates.page.text}more\n` }, was: { after: '2', text: REAL.templates.page.text, fields: '[]' }, edit: 1, typed_at: '2026-12-22T14:00:00.000+00:00', writer: 'other', number: 1, is_saved: false,
} } }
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
  '/api/levels/acme/pipelines': REAL.pipelines.list, '/api/levels/acme/pipelines/new': REAL.pipelines.new.nothing,
  '/api/levels/acme/commands/pipeline.new/names': { names: ['rates.csv'], more: false },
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
export const SAMPLES: Record<string, { at: string; typed?: Record<string, string>; answers: Answers }> = {
  runs: {
    at: 'runs?status=failed',
    answers: { [RUNS]: ({ query }: Asked) => (query.before ? { runs: [], more: false } : { runs: [row('A'), row('B', { status: 'failed' })], more: true }) },
  },
  recent: { at: 'recent', answers: { '/api/levels/acme/pages': { ...REAL.pages, recent: [...REAL.pages.recent, { ...REAL.pages.recent[1], day: '2026-12-21', at: '2026-12-21T14:00:00.000+00:00' }], opened: 3 } } },
  sessions: {
    at: 'sessions',
    answers: { '/api/levels/acme/sessions': { sessions: [{ token: 'T', jobs: [], expires_at: null }] } },
  },
  'runs/:runId': {
    at: 'runs/A',
    answers: {
      [`${RUNS}/A`]: { run_id: 'A', operation: 'x.y', status: 'running', job: true, params: {}, children: [], artifacts: [], asks_for: [], dates: [] },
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
      '/api/levels/acme/views': { views: [{ name: 'x', filter: { text: 'x', level: 'all' }, columns: [], sort: null, pinned: true }] },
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
  scratch: {
    at: 'scratch',
    answers: {
      '/api/levels/acme/scratch': REAL.scratch.page, '/api/levels/acme/scratch/ran': REAL.scratch.ran, '/api/levels/acme/scratch/names': REAL.scratch.names, 'POST /api/levels/acme/scratch/binds': REAL.scratch.binds,
      '/api/levels/acme/queries/scratch/typed': { typed: { ...REAL.queries.typed.none.typed, of: 'scratch', name: null, status: null, engine: null, sql: 'select 1;\nselect :day', edit: 1, run: { profile: 'erp-prod', size: 50, kinds: {} } } },
    },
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
    at: 'tenants/acme',
    answers: { '/api/tenants': REAL.tenants, '/api/levels/acme/settings': REAL.settings.set, '/api/levels/acme/today/start/counts': REAL.start_here.counts },
  },
  storage: { at: 'storage', typed: { text: 's' }, answers: { [`${STORAGE}/scopes`]: many } },
  'storage/usage': { at: 'storage/usage', answers: { [`${STORAGE}/scopes`]: REAL.storage.scopes } },
  'storage/doctor': { at: 'storage/doctor', answers: { [`${STORAGE}/doctor`]: { look: { ...LOOK, doctors: LOOK.doctors.map((each) => ({ ...each, issues: Array.from({ length: 30 }, () => each.issues).flat() })) } } } },
  'storage/backups': { at: 'storage/backups', answers: { [`${STORAGE}/backups`]: { ...REAL.storage.backups, backups: Array.from({ length: 60 }, (_, at) => ({ ...REAL.storage.backups.backups[0], name: `b${at}` })) } } },
  'storage/trash': {
    at: 'storage/trash', typed: { text: 'o' },
    answers: { [`${STORAGE}/trash`]: { ...REAL.trash.list, trash: Array.from({ length: 60 }, (_, at) => ({ ...REAL.trash.list.trash[at % 3], trash_id: `T${at}` })), more: true }, [`${STORAGE}/trash/emptying`]: REAL.trash.emptying },
  },
  'storage/scopes/:scope': {
    at: 'storage/scopes/sales', typed: { name: 'o' },
    answers: { [`${STORAGE}/scopes/sales`]: REAL.storage.scope.sales, [`${STORAGE}/scopes/sales/files`]: { ...REAL.storage.files.top, more: true } },
  },
  'review-queue': { at: 'review-queue', answers: QUEUE },
  templates: { at: 'templates', answers: { [TEMPLATES]: { ...REAL.templates.list, personal: REAL.templates.list.personal.map((one, at) => ({ ...one, here: at ? null : one.here })) } } },
  'templates/:name': { at: 'templates/decision', answers: typedOver },
  today: { at: 'today', answers: A_DAY },
  review: { at: 'review', answers: A_WEEK },
  'review/:week': { at: 'review/2026-W51', answers: A_WEEK },
  inbox: { at: 'inbox?kind=note', answers: FILES_IT },
  capture: { at: 'capture', answers: FILES_IT },
  tasks: { at: 'tasks?priority=normal', answers: { '/api/levels/acme/tasks': lots } },
  initiatives: { at: 'initiatives?archived=yes', answers: { '/api/levels/acme/initiatives': REAL.initiatives.with_archived } },
  'initiatives/:id': { at: `initiatives/${MOVING.id}`, answers: { [`/api/levels/acme/initiatives/${MOVING.id}`]: MOVING } },
  schedule: { at: 'schedule?when=2026-12-21', answers: SCHEDULED },
  'schedule/:id': { at: `schedule/${REVIEW}?on=2026-12-24T14:30`, answers: SCHEDULED },
  'tasks/:id': { at: 'tasks/W', answers: { '/api/levels/acme/tasks/W': weekly } },
}
const { every } = REAL.global
/** With the month before, to pick from. */
const EVERY_LEVEL: Answers = {
  '/api/global': { ...every, trends: [...every.trends, { ...every.trends[0], by: 'month', begins: '2026-11-01' }] }, '/api/global/levels/acme': REAL.global.acme,
  '/api/global/week': REAL.global.week, '/api/levels/personal/week': REAL.global.mine, '/api/levels/personal/week/free': REAL.global.free,
}
export const SCREENS = GROUPS.flatMap((group) => group.screens)
export const addresses = [
  ...SCREENS.flatMap((screen) => (screen.pages ?? [screen]).map(({ path }) => ({
    path, address: `/l/acme/${SAMPLES[path]?.at ?? path}`, typed: SAMPLES[path]?.typed, answers: SAMPLES[path]?.answers ?? {},
  }))),
  ...['contract', 'history', 'rows'].map((tab) => ({ path: 'lakes/:name', address: `/l/acme/lakes/sales.returns?tab=${tab}`, typed: undefined, answers: LAKES })),
  ...FILES.slice(1).map(({ id }) => ({ path: 'library/:id', address: `/l/acme/library/${encodeURIComponent(id)}`, typed: undefined, answers: ofLibrary })),
  { path: 'templates/:name', address: '/l/acme/templates/decision', typed: undefined, answers: aTemplate },
  { path: 'templates/:name', address: '/l/acme/templates/personal%3Arunbook', typed: undefined, answers: { [`${TEMPLATES}/personal%3Arunbook`]: REAL.templates.theirs, [`${TEMPLATES}/personal%3Arunbook/versions`]: REAL.templates.versions } },
  ...['runs', 'revisions'].map((tab) => ({ path: 'pipelines/:name', address: `/l/acme/pipelines/nightly?tab=${tab}`, typed: undefined, answers: PIPELINES })),
  ...['dwh', REAL.vault.archived.profile.id].map((one) => ({ path: 'vault/:profile', address: `/l/acme/vault/${one}`, typed: undefined, answers: ofVault })),
  // with an edit that is not saved
  { path: 'queries/:name', address: '/l/acme/queries/orders', typed: undefined, answers: { '/api/levels/acme/query/orders': REAL.queries.typed.query } },
  { path: 'schedule', address: '/l/acme/schedule?when=2026-12', typed: undefined, answers: SCHEDULED },
  { path: GLOBAL.path, address: '/global?show=tasks&by=day', typed: undefined, answers: EVERY_LEVEL },
  ...SCREENS.flatMap(({ path, across }) => (across ? [{ path: `global/${path}`, address: `/global/${path}`, typed: undefined, answers: {} }] : [])),
]

/** The page with a notice that can be undone, and goes on, and a question that got no answer. */
export async function all(address: string, answers: Answers, typed?: Record<string, string>) {
  const page = await open(address, { [`${RUNS}/counts`]: refused(500, 'X', 'no counts', 'Look.'), ...answers }, typed)
  await vi.dynamicImportSettled() // some pages come in a file of their own
  await settled()
  changed('Moved', inPage('acme', 'something in the page was changed', async () => {}), { act: nextAct('Open', () => undefined) })
  await settled()
  return page
}
