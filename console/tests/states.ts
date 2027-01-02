// What a page shows only after something was done or refused there: a question, a box about two texts,
// what is picked. The buttons of `addresses.ts` open the rest.
import { EditorView } from '@codemirror/view'
import { expect, vi } from 'vitest'
import { focusedNow } from '../src/keys'
import { pageIn } from '../src/levels'
import { changed, nextAct } from '../src/notices'
import { keepers } from '../src/screens/documents/keeper'
import { forgetGiven } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import type { Zip } from '../src/screens/tools/zips'
import { beside } from '../src/tabs'
import { inPage } from '../src/undos'
import { A_DAY, A_WEEK, aTemplate, FILES_IT, SAMPLES } from './addresses'
import { artifactOf, DAYS, FINISHED, formOf, initiativeOf, madeOf, REAL, type WeekTold, WEEKS } from './answers'
import { Calls } from './calling'
import { REVIEW, SCHEDULED } from './scheduling'
import { type Answers, type Asked, carrying, close, hand, later, level, refused, settled, type ShownPage, START, undoneBy } from './page'
import { giveRoom, widen } from './width'
import { aZip, Zips } from './zipping'

const { schedule: SCHEDULES } = REAL
const [WEEK, SERIES] = ['/l/acme/schedule?when=2026-12-21', `/l/acme/schedule/${REVIEW}?on=2026-12-24T14:30`]

export interface State {
  /** What is there. */
  name: string
  address: string
  typed?: Record<string, string>
  /** What the server says there; a function when it changes with what it is sent. */
  answers: Answers | (() => Answers)
  /** What is done on the page to have it there. */
  go: (page: ShownPage) => Promise<void> | void
}
const AT = '/api/levels/acme'
/** A kit's page, or the list with kits in it, where a zip is made or was. */
function ofKit(go: (page: ShownPage, zips: Zips) => Promise<void> | void, ...there: Zip[]): Omit<State, 'name'> {
  let zips = new Zips()
  return {
    address: '/l/acme/commands/toolkit.csvdoctor',
    answers: () => { zips = new Zips(...there); return { [`${AT}/tools`]: REAL.tools.list, [`${AT}/commands/toolkit.csvdoctor`]: { ...formOf('storage.create'), operation: 'toolkit.csvdoctor' }, ...zips.answers } },
    go: (page) => go(page, zips),
  }
}
const said409 = ({ error }: { error: { code: string; message: string; hint?: string | null } }) => refused(409, error.code, error.message, error.hint ?? '')

/** Type `text` at the end of the editor in `box`. */
async function write(page: ShownPage, text: string, box = '.sql, .editor'): Promise<void> {
  const found = () => EditorView.findFromDOM(page.all(box).at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  const editor = found() as EditorView
  editor.dispatch({ changes: { from: editor.state.doc.length, insert: text }, userEvent: 'input.type' })
  await settled()
}
// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does afterwards
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
/** Close the page, and forget what was typed on it: what it threw is no matter of the next one. */
export function leave(): void {
  for (const keeper of [...keepers]) keeper.drop()
  forgetKeepers()
  forgetGiven()
  beside.value = null
  close()
}
const click = (page: ShownPage, name: string) => page.click(page.button(name))

/** Documents to tick, two of the level's own, and what the server says of a change to them all. */
const TICKED: Answers = {
  ...SAMPLES.knowledge?.answers, [`${AT}/artifacts/counts`]: { counts: [{ filter: 'tag', value: 'q3', artifacts: 2 }] },
  [`POST ${AT}/many/kind`]: ({ body }: Asked) => ({ ...REAL.documents.kind_many, ...((body as { dry_run?: boolean }).dry_run ? {} : undoneBy()) }),
  ...Object.fromEntries((['tag', 'untag', 'archive'] as const).map((what) => [`POST ${AT}/many/${what}`, () => ({ ...REAL.at_once[what], ...undoneBy() })])),
}

// -- one of each
const CAPTURE: Answers = {
  [`POST ${AT}/inbox/line`]: { title: 'Call Anna fri', read: [], left: [{ what: 'day', words: 'fri', value: '2026-12-25' }], read_on: '2026-12-22' },
  [`POST ${AT}/inbox/capture`]: () => ({ ...REAL.inbox.made.note, ...undoneBy() }), [`POST ${AT}/inbox/file`]: () => ({ ...REAL.inbox.made.file, ...undoneBy() }),
}
const finishedAs = (finished: WeekTold['done']['finished']) => weekOf(Object.fromEntries(Object.entries(WEEKS.finished).map(([part, answer]) => [part, { ...answer, finished }])) as unknown as WeekTold)
const weekOf = (told: WeekTold, week = 'this'): Answers => ({
  ...Object.fromEntries(Object.entries(told).map(([part, answer]) => [`${AT}/review/${week}/${part}`, answer])),
  [`POST ${AT}/review/${told.done.week}/finish`]: () => ({ ...REAL.weekly.finish, ...undoneBy() }),
})
/** A day whose first task is about a preset; it is run, and ends well. */
const AWAY = refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')
const RUNS_ONE: Answers = {
  ...A_DAY, [`${AT}/today/tasks`]: { ...DAYS.whole.tasks, tasks: { ...DAYS.whole.tasks.tasks, due: DAYS.whole.tasks.tasks.due.slice(3) } },
  [`${AT}/presets/scopes/run`]: madeOf('whole'), [`POST ${AT}/presets/scopes/run`]: { started: 'C1', asks: [], problems: [] },
  [`${AT}/started/C1`]: { operation: 'storage.list', run_id: 'RUN9', progress: null, can_cancel: false, warnings: [], ended: true, status: 'success', report: {}, errors: [] },
}
const { documents: DOCS, designs: DESIGNS, queries: QUERIES, promote: PROMOTE } = REAL
const DOC = `${AT}/documents/${DOCS.document.id}`
/** A Review queue with nothing but one document that asks. */
const QUEUE_OF_ONE: Answers = {
  ...SAMPLES['review-queue']?.answers, [`${AT}/review-queue`]: { ...REAL.review.found, unsorted: [], stale: [], counts: { unsorted: 0, questions: 1, stale: 0 } },
}
const oneDocument = (more: Answers = {}): Answers => ({ ...SAMPLES['documents/:id']?.answers, ...more })
const DOC_AT = `/l/acme/documents/${DOCS.document.id}`
/** A document that another page writes to as soon as this one does. */
function apart(): Answers {
  let now: object = DOCS.document
  return oneDocument({
    [DOC]: () => now, [`${DOC}/diff`]: DOCS.diff, [`POST ${DOC}/aside`]: { mine: 7, theirs: 8, edit: 9, ...undoneBy() },
    [`POST ${DOC}/draft`]: () => { now = { ...now, text: 'theirs', edit: 9 }; return Response.json(DOCS.stale, { status: 409 }) },
    [`POST ${DOC}/save`]: ({ body }: Asked) => { now = { ...now, text: (body as { text: string }).text, edit: 10 }; return { ...DOCS.saved, edit: 10 } },
  })
}
/** A search that finds the document by its text. */
const foundByText = oneDocument({
  [`${AT}/search`]: { artifacts: [{ ...REAL.search.artifacts[0], id: DOCS.document.id, type: 'document', name: 'Keep', level: 'tenant', in_text: true, snippet: '# Keep For seven **years**.' }], more: false },
  [`${AT}/commands`]: { operations: [] },
})
/** A document that takes what is typed, and keeps a version of it. */
function takes(): Answers {
  let now: object = DOCS.document
  return oneDocument({
    [DOC]: () => now, [`POST ${DOC}/draft`]: { ...DOCS.drafted, edit: 98 }, [`POST ${DOC}/name_version`]: DOCS.named,
    [`POST ${DOC}/save`]: ({ body }: Asked) => { now = { ...DOCS.document, ...body as object, edit: 99, draft: false }; return { ...DOCS.saved, name: null, edit: 99 } },
  })
}
const DESIGN = DESIGNS.design.id
const aDesign = (more: object = {}): Answers => ({ ...SAMPLES['design/:id']?.answers, [`${AT}/designs/${DESIGN}`]: { ...DESIGNS.design, ticked: 1, ...more } })
const STARTS = REAL.starts.design.id
const starting: Answers = {
  [`${AT}/designs/${STARTS}`]: REAL.starts.design, [`${AT}/designs/templates`]: DESIGNS.templates, [`${AT}/documents/${STARTS}`]: REAL.starts.document,
  [`${AT}/documents/words`]: DOCS.words, [`${AT}/artifacts/${STARTS}`]: REAL.starts.page,
}
const ORDERS = QUERIES.query.orders.query.id
const typedOf = (typed: object = QUERIES.typed.none.typed): Answers => ({ [`${AT}/queries/${ORDERS}/typed`]: { typed }, [`POST ${AT}/queries/${ORDERS}/left`]: ({ body }: Asked) => ({ of: ORDERS, kept: true, draft: true, edit: 9, typed_at: null, ...(body as object) }) })
const query = (more: Answers = {}): Answers => ({ [`${AT}/query/orders`]: QUERIES.query.orders, ...typedOf(), [`POST ${AT}/queries/${ORDERS}/draft`]: QUERIES.typed.drafted, ...more })
const TABLE = `${AT}/lakes/table/sales.returns`
const LAKES = SAMPLES.lakes?.answers ?? {}
/** A table whose note another page saves as soon as this one does. */
function noted(): Answers {
  let now: object = LAKES[TABLE] ?? {}
  return { ...LAKES, [TABLE]: () => now, [`POST ${TABLE}/note`]: ({ body }: Asked) => {
    if ('note' in now && now.note === 'theirs' && (body as { was: string }).was === 'theirs') return { ...REAL.lakes.noted, ...undoneBy() }
    now = { ...now, note: 'theirs' }
    return said409(REAL.lakes.note_conflict)
  } }
}
const ARTIFACT = artifactOf('linked')
const anArtifact = (more: object): Answers => ({ [`${AT}/artifacts/A`]: { ...ARTIFACT, artifact: { ...ARTIFACT.artifact, id: 'A', ...more } } })
const [cleanOne] = PROMOTE.clean.copies
const bothClean = { ...PROMOTE.clean, copies: [cleanOne, { ...cleanOne, id: PROMOTE.list.things[0]?.id, name: 'refunds', type: 'query', original: 'refunds' }] }
const promoted = (call: object): Answers => ({ [`${AT}/promote`]: PROMOTE.list, [`POST ${AT}/promote/scan`]: { started: 'C' }, [`POST ${AT}/promote/copy`]: { started: 'D' }, [`${AT}/promote/calls/C`]: call, [`${AT}/promote/calls/D`]: PROMOTE.copied })
async function scan(page: ShownPage, ...more: string[]): Promise<void> {
  for (const name of [PROMOTE.found.copies[0]?.name ?? '', ...more]) await page.click(page.the('.written label', name))
  await click(page, 'Scan them')
  await later(300)
}
/** A query that another page typed on: the first text of this one is refused. */
function stale(): Answers {
  let first = true
  return query({ ...typedOf(QUERIES.typed.some.typed), [`POST ${AT}/queries/${ORDERS}/draft`]: () => {
    if (!first) return QUERIES.typed.drafted
    first = false
    return said409(QUERIES.typed.stale)
  } })
}
const rows: Answers = query({ [`POST ${AT}/query/orders/rows`]: { ...QUERIES.begun, started: 'C' }, [`${AT}/cursors/C`]: QUERIES.rows.opened, [`POST ${AT}/cursors/C/cells`]: QUERIES.cells, [`POST ${AT}/queries/binds`]: { binds: ['region'] } })
async function ran(page: ShownPage): Promise<void> {
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await later(300)
}
const SCRATCH = `${AT}/scratch`
/** The Scratch page on production, or over the lakes, whose one statement has no bind. */
function scratch(profile: string | null, more: Answers = {}): Answers {
  const typed = { ...QUERIES.typed.none.typed, of: 'scratch', name: null, status: null, engine: null, sql: 'select 1', edit: 1, run: { profile, size: 50, kinds: {} } }
  return {
    [SCRATCH]: REAL.scratch.page, [`${SCRATCH}/ran`]: REAL.scratch.ran, [`${SCRATCH}/names`]: REAL.scratch.names, [`POST ${SCRATCH}/binds`]: { binds: [] }, [`${AT}/queries/scratch/typed`]: { typed }, [`POST ${AT}/queries/scratch/draft`]: QUERIES.typed.drafted,
    [`POST ${SCRATCH}/rows`]: ({ body }: Asked) => ((body as { said?: boolean }).said === false ? REAL.scratch.asks : { ...REAL.scratch.open, started: 'C' }), [`${AT}/cursors/C`]: QUERIES.rows.opened, ...more,
  }
}
/** The project while nothing runs in it: `operation` says of its dry run what it would do. */
function project(operation: string, would: object, twice = false): Answers {
  const calls = new Calls()
  calls.says[`${operation} dry`] = would
  calls.asks[operation] = ['It removes its .venv.']
  if (twice) calls.twice.add(operation)
  return { ...SAMPLES['projects/:name']?.answers, [`${AT}/runs/about`]: { runs: [], more: false }, ...calls.answers(operation) }
}
const PIPE = `${AT}/pipelines/pipeline/nightly`
const NIGHTLY = REAL.pipelines.one.nightly
const RUN = `${AT}/runs/A`
const going = { ...SAMPLES['runs/:runId']?.answers, [RUN]: { ...REAL.run.running, run_id: 'A' }, [`${RUN}/log`]: { ...REAL.log.live, start: 5, end: 9, size: 90, log: 'one\n', live: true } }
const lacking = { ...SAMPLES['runs/:runId']?.answers, [RUN]: { ...REAL.run.succeeded, run_id: 'A' }, [`${RUN}/rerun`]: madeOf('asks') }
const checkedAgain = { ...SAMPLES['runs/:runId']?.answers, [RUN]: { ...REAL.lakes.broken.check, run_id: 'A' }, [`${RUN}/rerun`]: REAL.lakes.broken.form, [`POST ${RUN}/rerun`]: { problems: [], asks: [], started: 'S1' }, [`${AT}/started/S1`]: REAL.lakes.broken.again }
const NONE = { initiatives: [], total: 0, counts: { active: 0, paused: 1, done: 0, dropped: 0, archived: 0 } }
/** The trash, whose first entry is not put back, and what would help. */
const notBack = (help: object): Answers => ({
  ...SAMPLES['storage/trash']?.answers, [`${AT}/storage/trash/T0/place`]: { ...REAL.trash.place, ...help },
  [`POST ${AT}/commands/storage.restore/start`]: { problems: [{ code: 'RESTORE_CONFLICT', message: 'its name is taken', hint: 'Give it another.' }], asks: [], started: null },
})

const PINNED: Answers = { [`${AT}/pages`]: REAL.pages }
/** Give the focus to a line of Pinned or Recent. */
async function inMenu(page: ShownPage, name: string): Promise<void> {
  await later(5) // Vue takes no event of the very moment in which a page opened
  page.all('nav .quick-line a').find((one) => one.querySelector('.nav-label')?.textContent === name)?.focus()
  await settled()
}
export const FURTHER: State[] = [
  { name: 'an entry of the trash whose name is taken', address: '/l/acme/storage/trash', answers: notBack({ free: 'old-2', scope_trash_id: null }), go: (page) => page.click(page.all('.trash-entry button')[0] as HTMLElement) },
  { name: 'an entry of the trash whose scope is there too', address: '/l/acme/storage/trash', answers: notBack({ free: null, scope_trash_id: 'T1' }), go: (page) => page.click(page.all('.trash-entry button')[0] as HTMLElement) },
  { name: 'the question before the trash is emptied', address: '/l/acme/storage/trash', answers: SAMPLES['storage/trash']?.answers ?? {}, go: (page) => click(page, 'Empty the trash…') },
  { name: 'an artifact that is archived', address: '/l/acme/artifacts/A', answers: anArtifact({ status: 'archived' }), go: () => undefined },
  { name: 'an artifact in the trash', address: '/l/acme/artifacts/A', answers: { ...anArtifact({ status: 'archived' }), [`${AT}/artifacts/A`]: REAL.storage.trashed }, go: () => undefined },
  { name: 'another stage picked for an artifact', address: '/l/acme/artifacts/A', answers: { ...anArtifact({ status: 'active', type: 'project' }), [`${AT}/artifacts/words`]: REAL.words }, go: async (page) => {
    const [stages] = page.all<HTMLSelectElement>('.row select')
    await page.fill('Stage', [...stages?.options ?? []].map(({ value }) => value).find((value) => value && value !== stages?.value) ?? '')
  } },
  { name: 'what supersedes an artifact', address: '/l/acme/artifacts/A', answers: anArtifact({ status: 'active' }), go: (page) => click(page, 'Supersede…') },
  { name: 'what a reset would do', address: '/l/acme/projects/scn-extract', answers: () => project('storage.project_reset', REAL.projects.reset), go: (page) => click(page, 'Reset…') },
  { name: 'the second question of a reset', address: '/l/acme/projects/scn-extract', answers: () => project('storage.project_reset', REAL.projects.reset, true), go: async (page) => { await click(page, 'Reset…'); await later(1000); await page.press('Enter'); await later(1000) } },
  { name: 'a day whose lines were carried over', address: '/l/acme/daily', answers: { ...SAMPLES.daily?.answers, [`${AT}/daily`]: REAL.daily.answered, [`${AT}/daily/today`]: REAL.daily.answered, [`${AT}/documents/${REAL.daily.answered.id}`]: REAL.daily.log }, go: () => undefined },
  { name: 'the small month of the daily log', address: '/l/acme/daily', answers: { ...SAMPLES.daily?.answers, [`${AT}/daily/days`]: REAL.daily.month }, go: async (page) => { await page.press('Alt+G'); await page.press('ArrowDown') } },
  { name: 'a day whose log is still on its way', address: '/l/acme/daily', answers: { ...SAMPLES.daily?.answers, [`${AT}/daily`]: REAL.daily.answered, [`${AT}/daily/today`]: REAL.daily.answered, [`${AT}/documents/${REAL.daily.answered.id}`]: () => new Promise(() => undefined) }, go: () => undefined },
  { name: 'a stage that a design is not ready for', address: `/l/acme/design/${DESIGN}`, answers: aDesign({ stage: 'captured' }), go: (page) => click(page, 'building') },
  { name: 'a design without a baseline', address: `/l/acme/design/${DESIGN}`, answers: aDesign({ baseline: null, baseline_name: null, since: null }), go: () => undefined },
  { name: 'a project that starts from a design', address: `/l/acme/design/${STARTS}`, answers: starting, go: (page) => page.press('Alt+Y') },
  { name: 'the outline of a document', address: DOC_AT, answers: oneDocument(), go: async (page) => { await vi.dynamicImportSettled(); await later(100); await page.press('Alt+Q') } },
  { name: 'the focus mode of a document', address: DOC_AT, answers: oneDocument(), go: async (page) => { await vi.dynamicImportSettled(); await page.press('F8'); expect(page.button('Leave focus mode')).toBeTruthy() } },
  { name: 'the focus mode of a log', address: '/l/acme/daily', answers: { ...SAMPLES.daily?.answers, [`${AT}/daily`]: REAL.daily.answered, [`${AT}/daily/today`]: REAL.daily.answered, [`${AT}/documents/${REAL.daily.answered.id}`]: REAL.daily.log }, go: async (page) => { await vi.dynamicImportSettled(); await page.press('F8'); expect(page.button('Leave focus mode')).toBeTruthy() } },
  { name: 'documents that have it in their text', address: '/l/acme/knowledge', typed: { title: 'seven' }, answers: { ...SAMPLES.knowledge?.answers, [`${AT}/documents/texts`]: { ...DOCS.texts, more: true }, [`${AT}/documents`]: { documents: [], more: false } }, go: () => undefined },
  { name: 'a text at the words that a search found it by', address: '/l/acme/search', typed: { text: 'years' }, answers: foundByText, go: async (page) => { await page.click(page.all('.result-name')[0] as HTMLElement); await vi.dynamicImportSettled(); await later(500) } },
  { name: 'a document that is still on its way', address: DOC_AT, answers: oneDocument({ [DOC]: () => new Promise(() => undefined) }), go: () => undefined },
  { name: 'a version that Ctrl+S kept', address: DOC_AT, answers: takes, go: async (page) => { await write(page, ' mine'); await page.press('Ctrl+S', page.all('.editor')[0]) } },
  { name: 'two texts of a document', address: DOC_AT, answers: apart, go: async (page) => { await write(page, ' mine'); await later(2500) } },
  { name: 'a text that a document does not take', address: DOC_AT, answers: oneDocument({ [`POST ${DOC}/draft`]: () => refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.') }), go: async (page) => { await write(page, ' mine'); await later(2500) } },
  { name: 'many documents that link to one', address: DOC_AT, answers: oneDocument({ [`${AT}/artifacts/${DOCS.document.id}`]: { ...ARTIFACT, links: Array.from({ length: 120 }, (_, at) => ({ ...ARTIFACT.links[0], id: `D${at}`, direction: '<-' })) } }), go: (page) => page.press('Alt+B') },
  { name: 'two versions side by side', address: DOC_AT, answers: oneDocument({ [`${DOC}/diff`]: DOCS.diff, [`POST ${DOC}/save`]: () => ({ ...DOCS.saved, ...undoneBy() }) }), go: async (page) => {
    await page.press('Alt+S')
    for (const box of page.all<HTMLInputElement>('.version input').slice(0, 2)) await page.click(box)
    await click(page, 'Compare')
  } },
  { name: 'the sections that a document has not', address: DOC_AT, answers: oneDocument({ [`POST ${DOC}/add_sections`]: ({ body }: Asked) => ((body as { dry_run?: boolean }).dry_run ? DOCS.missing : { ...DOCS.sections_added, ...undoneBy() }) }), go: async (page) => { await page.press('Alt+U'); await click(page, 'Add missing sections…') } },
  { name: 'a look at a link of a document', address: DOC_AT, answers: oneDocument({ [DOC]: { ...DOCS.document, text: 'See [[Orders]].' }, [`POST ${DOC}/preview`]: DOCS.preview }), go: (page) => vi.waitFor(async () => {
    const text = page.all('.editor')[0]?.shadowRoot
    text?.querySelector('.cm-mention')?.dispatchEvent(new PointerEvent('pointermove', { bubbles: true, composed: true, pointerType: 'mouse' }))
    await settled()
    expect(text?.querySelector('.cm-peek')).toBeTruthy()
  }, { timeout: 5000 }) },
  { name: 'the broken links of a document', address: DOC_AT, answers: oneDocument({ [`${DOC}/broken_links`]: { ...DOCS.broken, edit: DOCS.document.edit } }), go: async (page) => {
    await page.press('Alt+L')
    expect(page.all('.broken-links li')).toHaveLength(5)
  } },
  { name: 'another kind picked for a document', address: DOC_AT, answers: oneDocument(), go: (page) => page.fill('Kind', 'idea') },
  { name: 'an initiative that is archived', address: '/l/acme/initiatives/I', answers: { [`${AT}/initiatives/I`]: initiativeOf('archived') }, go: () => undefined },
  { name: 'no initiative of the status that is asked for', address: '/l/acme/initiatives?status=active', answers: { [`${AT}/initiatives`]: { ...NONE, total: 1 } }, go: () => undefined },
  { name: 'another initiative for a design', address: `/l/acme/design/${DESIGN}`, answers: { ...aDesign(), [`${AT}/initiatives/names`]: { initiatives: REAL.initiatives.found.initiatives }, [`${AT}/initiatives/of/${DESIGN}`]: { ...REAL.initiatives.of_a_task, id: DESIGN } }, go: (page) => page.press('Alt+N') },
  { name: 'a task that is gone, and what was typed for it', address: '/l/acme/tasks/T', answers: {
    [`${AT}/tasks/T`]: () => refused(404, 'TASK_NOT_FOUND', 'no task has that title or id', 'See: toft work list'),
    [`${AT}/drafts/work.update%3AT/typed`]: { typed: { save: 'work.update', of: 'T', texts: { description: 'Ask Ana' }, was: { description: '' }, edit: 1, typed_at: null } },
  }, go: () => undefined },
  { name: 'no column that fits', address: '/l/acme/lakes/sales.returns', answers: LAKES, go: (page) => page.type('Filter columns', 'zz') },
  { name: 'a note that another one was saved over', address: '/l/acme/lakes/sales.returns', answers: noted, go: async (page) => { await page.press('Alt+E'); await page.fill('Note', 'mine'); await page.press('Ctrl+Enter'); await later(100) } },
  { name: 'a table that is gone, and the note that was typed for it', address: '/l/acme/lakes/sales.returns', answers: LAKES, go: async (page) => {
    await page.press('Alt+E')
    await page.fill('Note', 'mine')
    page.answers[TABLE] = refused(404, 'TABLE_NOT_FOUND', 'the lake has no such table', 'See them: toft dataset list')
    await later(12_000)
  } },
  { name: 'a new task that is typed', address: '/l/acme/tasks', answers: { ...SAMPLES.tasks?.answers, [`${AT}/commands/work.create`]: REAL.new_task.form }, go: async (page) => { await page.press('Alt+N'); await page.fill('title', 'Call'); await later(2000) } },
  { name: 'a file whose title was taken while it was in the trash', address: `/l/acme/library/${REAL.library.page.trashed.id}`, answers: { ...SAMPLES['library/:id']?.answers, [`POST ${AT}/library/plan`]: REAL.library.plan, [`POST ${AT}/library/${REAL.library.page.trashed.id}/restore`]: refused(400, 'LIBRARY_FILE_EXISTS', 'another library file has that title', 'Name another.') }, go: (page) => page.press('Alt+W') },
  { name: 'a file to add by its path', address: '/l/acme/library', answers: { ...SAMPLES.library?.answers, [`POST ${AT}/library/plan`]: REAL.library.plan, [`POST ${AT}/library/look`]: REAL.library.looked }, go: async (page) => {
    await click(page, 'Add files')
    await page.press('Alt+P')
    await page.fill('or a path on this computer', 'C:/x.pdf')
    await page.press('Enter')
    await later(1000)
  } },
  { name: 'JupyterLab that does not run', address: '/l/acme/notebooks', answers: { [`${AT}/notebooks`]: REAL.notebooks.none, [`${AT}/notebooks/beside`]: REAL.notebooks.alone }, go: () => undefined },
  { name: 'no pipeline yet', address: '/l/acme/pipelines', answers: { [`${AT}/pipelines`]: { pipelines: [], more: 0 } }, go: () => undefined },
  { name: 'a new pipeline of a file, with an answer that is wrong', address: '/l/acme/pipelines', answers: { ...SAMPLES.pipelines?.answers, [`${AT}/pipelines/new`]: REAL.pipelines.new.wrong }, go: async (page) => {
    for (const keys of ['Alt+N', 'Alt+F']) await page.press(keys)
    const [name] = page.all<HTMLInputElement>('dialog input')
    if (name) name.value = 'nightly'
    name?.dispatchEvent(new Event('input', { bubbles: true }))
    await later(500)
  } },
  { name: 'a run of a pipeline that was saved again meanwhile', address: '/l/acme/pipelines/nightly', answers: SAMPLES['pipelines/:name']?.answers ?? {}, go: async (page) => {
    await page.press('Alt+R')
    page.answers[PIPE] = { ...NIGHTLY, rev: 2, latest: 2, count: 41 }
    await later(16_000)
  } },
  { name: 'a run of a revision that is another pipeline’s by now', address: '/l/acme/pipelines/nightly', answers: { ...SAMPLES['pipelines/:name']?.answers, [PIPE]: ({ query: { rev } }: Asked) => ({ ...NIGHTLY, latest: NIGHTLY.latest + 1, ...(rev ? { id: 'ANOTHER' } : {}) }) }, go: (page) => page.press('Alt+R') },
  { name: 'nine levels, and what a notice offers', address: '/l/acme/runs', answers: { '/api/start': { ...START, levels: [...START.levels, ...[4, 5, 6, 7, 8, 9].map((at) => level(`t${at}`, at, 'teal'))] } }, go: async () => { changed('Moved it', inPage('acme', 'something in the page was changed', async () => undefined), { act: nextAct('Open it', () => undefined) }); await settled() } },
  { name: 'a dry run of promote', address: '/l/acme/promote', answers: promoted(PROMOTE.found), go: async (page) => { await scan(page); await page.press('Alt+E') } },
  { name: 'things picked to promote', address: '/l/acme/promote', answers: promoted(PROMOTE.found), go: (page) => page.click(page.all<HTMLInputElement>('.written input[type=checkbox]')[0] as HTMLElement) },
  { name: 'what was promoted, but for one', address: '/l/acme/promote', answers: { ...promoted(bothClean), [`${AT}/promote/calls/D`]: { ...PROMOTE.copied, errors: [{ code: 'LEVEL_BUSY', message: 'another process writes', hint: 'Try again.' }] } }, go: async (page) => { await scan(page, 'refunds'); await page.press('Ctrl+Enter'); await later(300) } },
  { name: 'two texts of a query', address: '/l/acme/queries/orders', answers: stale, go: async (page) => { await write(page, ' -- mine', '.sql'); await later(2000) } },
  { name: 'a query that was saved while it is edited', address: '/l/acme/queries/orders', answers: query(), go: async (page) => {
    await write(page, ' -- mine', '.sql')
    const { orders } = QUERIES.query
    page.answers[`${AT}/query/orders`] = { ...orders, query: { ...orders.query, latest: orders.query.latest + 1, rev: orders.query.rev + 1, sql: 'SELECT 9' } }
    await later(12_000)
  } },
  { name: 'a query that is gone, and its edit', address: '/l/acme/queries/orders', answers: query(), go: async (page) => {
    await write(page, ' -- mine', '.sql')
    page.answers[`${AT}/query/orders`] = refused(404, 'QUERY_NOT_FOUND', 'there is no query `orders`', 'See them: toft query list')
    await later(15_000)
  } },
  { name: 'a new query that is typed', address: '/l/acme/queries', answers: { [`${AT}/queries`]: QUERIES.library, [`${AT}/queries/new/typed`]: { typed: { ...QUERIES.typed.none.typed, of: 'new', name: null, status: null, engine: null } } }, go: async (page) => { await click(page, 'New query…'); await write(page, 'SELECT 1', 'dialog .sql') } },
  { name: 'a text of a query that is another one now', address: '/l/acme/queries/orders', answers: query(), go: async (page) => {
    await write(page, ' -- mine', '.sql')
    await later(2000)
    const { orders } = QUERIES.query
    page.answers[`${AT}/query/orders`] = { ...orders, query: { ...orders.query, id: 'OTHER' } }
    page.answers[`${AT}/queries/OTHER/typed`] = { typed: { ...QUERIES.typed.none.typed, of: 'OTHER' } }
    await later(12_000)
  } },
  { name: 'the rows of a query', address: '/l/acme/queries/orders', answers: rows, go: ran },
  { name: 'rows that are sorted', address: '/l/acme/queries/orders', answers: rows, go: async (page) => { await ran(page); await page.click(page.the('[role=columnheader]', 'region')) } },
  { name: 'a word that is looked for in the rows', address: '/l/acme/queries/orders', answers: rows, go: async (page) => { await ran(page); page.the('[role=grid]', '').focus(); await page.press('Ctrl+F'); await page.fill('Find in the rows that came', 'EU') } },
  { name: 'a check whose rows broke a rule, made again', address: '/l/acme/runs/A', answers: checkedAgain, go: async (page) => { await click(page, 'Check again to see them'); await later(500) } },
  { name: 'words that are looked for in a log', address: '/l/acme/runs/A', answers: { ...going, [`POST ${RUN}/log/find`]: { live: true, size: 90, found: { at: 5, end: 9, line: 2, lines: 12 }, reached: 9, done: false } }, go: async (page) => { page.the('[role=log]', '').focus(); await page.press('Ctrl+F'); await page.fill('Find in the log', 'one'); await later(300) } },
  { name: 'the whole of a value', address: '/l/acme/queries/orders', answers: rows, go: async (page) => { await ran(page); page.the('[role=grid]', '').focus(); for (const keys of ['ArrowDown', 'ArrowRight', 'ArrowRight', 'Enter']) await page.press(keys) } },
  { name: 'two texts of the Scratch page', address: '/l/acme/scratch', answers: () => {
    let theirs = false
    const mine = scratch('erp')
    return { ...mine, [`${AT}/queries/scratch/typed`]: () => (theirs ? { typed: { ...QUERIES.typed.none.typed, of: 'scratch', sql: 'select 2', edit: 9 } } : mine[`${AT}/queries/scratch/typed`]), [`POST ${AT}/queries/scratch/draft`]: () => {
      if (theirs) return QUERIES.typed.drafted
      theirs = true
      return said409(QUERIES.typed.stale)
    } }
  }, go: async (page) => { await write(page, ' -- mine', '.sql'); await later(2000) } },
  { name: 'production open for the Scratch page', address: '/l/acme/scratch', answers: scratch('erp-prod'), go: async (page) => { await write(page, ' ', '.sql'); await page.press('Ctrl+Enter'); await later(600); await page.press('Enter'); await later(300) } },
  { name: 'the names that a SQL box offers', address: '/l/acme/scratch', answers: scratch(null), go: async (page) => { await write(page, ' ', '.sql'); await page.press('Ctrl+ ', page.all('.sql')[0]?.shadowRoot?.querySelector('.cm-content') ?? undefined); await settled() } },
  { name: 'the names of a profile, and one of its lists', address: '/l/acme/scratch', answers: scratch('erp', { [`${AT}/names/erp`]: REAL.names.tables }), go: async (page) => { await write(page, ' ', '.sql'); await page.press('Ctrl+ ', page.all('.sql')[0]?.shadowRoot?.querySelector('.cm-content') ?? undefined); await settled() } },
  { name: 'the names of a profile as they are loaded', address: '/l/acme/scratch', answers: scratch('erp', { [`${AT}/names/erp`]: { ...REAL.names.none, loading: 'S' }, [`${AT}/started/S`]: { ...REAL.names.done, ended: false, status: 'running', report: { tables: 3000 } } }), go: () => later(300) },
  { name: 'the question before the names of production are read', address: '/l/acme/scratch', answers: scratch('erp-prod', { [`POST ${AT}/names/erp-prod/load`]: REAL.names.asks }), go: async (page) => { await page.press('Alt+K'); await later(600) } },
  { name: 'a change that the lakes refuse', address: '/l/acme/scratch', answers: scratch(null, { [`${AT}/cursors/C`]: REAL.scratch.lakes_change, [`${AT}/commands/dataset.write`]: formOf('storage.trash') }), go: async (page) => { await write(page, ' ', '.sql'); await page.press('Ctrl+Enter'); await later(300) } },
  { name: 'a runtime while nothing runs', address: '/l/acme/runtimes/dev', answers: { ...SAMPLES['runtimes/:name']?.answers, [`${AT}/runs/about`]: { runs: [], more: false } }, go: () => undefined },
  { name: 'a line to carry over', address: '/l/acme/daily', answers: { ...SAMPLES.daily?.answers, [`${AT}/daily`]: REAL.daily.offered, [`POST ${AT}/daily/carry`]: () => ({ ...REAL.daily.carried, ...undoneBy() }) }, go: () => undefined },
  { name: 'a run whose call lacks something that history dropped', address: '/l/acme/runs/A', answers: lacking, go: () => undefined },
  { name: 'that run made again with a value changed', address: '/l/acme/runs/A', answers: lacking, go: (page) => click(page, 'Change and run again') },
  { name: 'a run that goes on, and its log scrolled up', address: '/l/acme/runs/A', answers: going, go: (page) => page.press('F') },
  { name: 'a preset whose name is taken', address: '/l/acme/runs/A', answers: { [RUN]: { ...REAL.run.succeeded, run_id: 'A' }, [`POST ${AT}/presets`]: () => refused(409, 'PRESET_EXISTS', 'there is a preset of this name here already', 'Pick another name.') }, go: async (page) => { await click(page, 'Save as preset'); await later(500); await page.press('Ctrl+Enter') } },
  { name: 'a card that is picked up with the keys', address: '/l/acme/tasks', answers: SAMPLES.tasks?.answers ?? {}, go: async (page) => { page.all('.board a')[0]?.focus(); await page.press(' ') } },
  { name: 'tasks that are picked', address: '/l/acme/tasks?show=list', answers: { ...SAMPLES.tasks?.answers, [`POST ${AT}/tasks/priority`]: () => ({ ...REAL.many.priority, ...undoneBy() }), [`POST ${AT}/tasks/status`]: () => ({ ...REAL.tasks.done, ...undoneBy() }) }, go: async (page) => { for (const box of page.all<HTMLInputElement>('tbody input[type=checkbox]').slice(0, 2)) await page.click(box); await page.fill('Set the priority to', 'high').catch(() => undefined) } },
  { name: 'a task of what comes next', address: '/l/acme/tasks', answers: SAMPLES.tasks?.answers ?? {}, go: (page) => page.press('Alt+F') },
  { name: 'a new entry', address: WEEK, answers: SCHEDULED, go: (page) => click(page, 'New entry…') },
  { name: 'a new entry that is not saved', address: WEEK, answers: SCHEDULED, go: async (page) => { await click(page, 'New entry…'); await page.fill('What', 'Lunch'); await later(2000); await page.press('Escape') } },
  { name: 'something that an entry is about', address: SERIES, answers: SCHEDULED, go: (page) => click(page, 'Link something…') },
  { name: 'an entry about a task', address: `/l/acme/schedule/${SCHEDULES.entry.about.id}`, answers: SCHEDULED, go: () => undefined },
  { name: 'an entry with something typed', address: SERIES, answers: SCHEDULED, go: async (page) => { await page.fill('At', '15:00'); await later(2000) } },
  { name: 'an entry that is Personal’s', address: `/l/acme/schedule/${encodeURIComponent(SCHEDULES.entry.personals.id)}`, answers: SCHEDULED, go: () => undefined },
  { name: 'which ones of a series go', address: SERIES, answers: SCHEDULED, go: (page) => click(page, 'Remove') },
  { name: 'an entry that is picked up with the keys', address: WEEK, answers: SCHEDULED, go: async (page) => { page.link('Grants review').focus(); await page.press(' ') } },
  { name: 'which ones of a series are moved', address: WEEK, answers: SCHEDULED, go: async (page) => { page.link('Grants review').focus(); for (const key of [' ', 'ArrowDown', ' ']) await page.press(key) } },
  { name: 'an hour for a task', address: WEEK, answers: SCHEDULED, go: (page) => page.click(page.the('button', 'Find an hour for Copy')) },
  { name: 'a calendar file that was looked at', address: WEEK, answers: SCHEDULED, go: async (page) => { await click(page, 'Import .ics…'); await page.fill('or a path on this computer', 'D:/invitation.ics'); await page.press('Enter'); await later(500) } },
  { name: 'a day that is none', address: WEEK, answers: { ...SCHEDULED, [`POST ${AT}/schedule/read`]: SCHEDULES.read.wrong }, go: async (page) => { await page.fill('Go to a day', 'x'); await page.press('Enter') } },
  { name: 'a tenant that is archived', address: '/l/acme/tenants/dunmore', answers: { '/api/tenants': { tenants: REAL.tenants.tenants.map((one, at) => (at ? one : { ...one, name: 'dunmore', status: 'archived', personal: false, colour: 'teal' })), next: REAL.tenants.next }, '/api/start': { ...REAL.start, levels: [...REAL.start.levels, level('dunmore', 4, 'teal', { status: 'archived' })] } }, go: () => undefined },
  {
    name: 'another title for a document', address: DOC_AT, answers: oneDocument(),
    async go(page) {
      await page.click(page.the('main button', 'More'))
      await page.click(page.the('.menu button', 'Rename'))
    },
  },
  { name: 'the archived tenants under More', address: '/l/acme/runs', answers: { '/api/start': REAL.start }, go: (page) => page.click(page.the('header button', 'More')) },
  { name: 'every tenant archived', address: '/l/personal/runs', answers: { '/api/start': { ...START, levels: [...START.levels.slice(0, 1), ...[2, 3, 4, 5, 6, 7, 8, 9].map((at) => level(`t${at}`, at, 'teal', { status: 'archived' }))] } }, go: () => undefined },
  { name: 'the colours of a tenant', address: '/l/acme/tenants', answers: { '/api/tenants': REAL.tenants }, go: (page) => page.click(page.the('button', 'Colour of acme')) },
  { name: 'a tool that has no form', address: '/l/acme/commands/toolkit.x', answers: { [`${AT}/tools`]: { operations: [{ ...REAL.tools.list.operations.find(({ kit, no_form }) => kit && no_form), name: 'toolkit.x' }] }, [`${AT}/commands/toolkit.x`]: () => refused(403, 'OPERATION_NOT_OFFERED', 'no', 'Elsewhere.') }, go: () => undefined },
  { name: 'a kit to get as a zip, with others that toft has', ...ofKit(() => undefined, aZip({ size: 'slim', system: null })) },
  { name: 'a kit whose zip is being made', ...ofKit(async (page, zips) => { await page.press('Alt+B'); await zips.comes(5_242_880) }) },
  { name: 'a kit whose zip was saved', ...ofKit(async (page, zips) => { await page.press('Alt+B'); await zips.ends() }) },
  { name: 'a kit whose zip did not come', ...ofKit(async (page, zips) => { await page.press('Alt+B'); await zips.fails('DOWNLOAD_FAILED', 'uv did not come', 'Check the network.', { said: 'no route' }) }) },
  { name: 'the notice of a zip whose tab is gone', ...ofKit(async (_, zips) => { zips.asked.push({ kit: 'csvdoctor', size: 'box', system: 'windows' }); zips.end(); await later(15_000) }), address: '/l/acme/runs' },
  { name: 'the menu of a kit in the list', ...ofKit(async (page) => { page.the('table.tools a', 'toolkit.csvdoctor').focus(); await page.press('Alt+U') }), address: '/l/acme/tools?of=kits' },
  { name: 'a kit in the list, with the focus', ...ofKit((page) => { page.the('table.tools a', 'toolkit.csvdoctor').focus() }), address: '/l/acme/tools?of=kits' },
  { name: 'a zip of another kit that is made, under the list', ...ofKit(async (page, zips) => { page.the('table.tools a', 'toolkit.csvdoctor').focus(); await page.press('Alt+B'); await zips.comes(5_242_880) }), address: '/l/acme/tools?of=kits' },
  { name: 'a zip that toft has, under the list', ...ofKit((page) => { page.all('[data-rows=zips] a')[0]?.focus() }, aZip(), aZip({ kit: 'kafka' })), address: '/l/acme/tools' },
  { name: 'a zip that is to be deleted', ...ofKit(async (page) => { page.all('[data-rows=zips] a')[0]?.focus(); await page.press('Delete'); await later(600) }, aZip(), aZip({ kit: 'kafka' })), address: '/l/acme/tools' },
  { name: 'a copy of Personal’s to take', address: '/l/acme/presets/personal%3Afetch-rates', answers: { [`${AT}/presets/personal%3Afetch-rates`]: { ...REAL.preset, id: REAL.use.look.from, name: 'personal:fetch-rates' }, [`POST ${AT}/use/look`]: REAL.use.look }, go: (page) => page.press('Alt+N') },
  { name: 'a search that found some of a kind', address: '/l/acme/search?type=document', typed: { text: 'sales' }, answers: { [`${AT}/commands`]: { operations: REAL.operations }, [`${AT}/search`]: { ...REAL.search, artifacts: REAL.search.artifacts.map((hit, at) => ({ ...hit, kind: at ? 'runbook' : 'design' })) } }, go: () => undefined },
  { name: 'Ctrl+K', address: '/l/acme/runs', answers: { [`${AT}/commands`]: { operations: REAL.operations }, [`${AT}/views`]: REAL.views, [`${AT}/pages`]: REAL.pages }, go: async (page) => { await page.press('Ctrl+K'); await page.fill('Search and commands', 'sto'); await later(300) } },
  { name: 'a day with no log and nothing due', address: '/l/acme/today', answers: { ...Object.fromEntries(Object.entries(DAYS.empty).map(([part, answer]) => [`${AT}/today/${part}`, answer])), [`POST ${AT}/daily/start`]: () => ({ ...REAL.daily.started, ...undoneBy() }) }, go: () => undefined },
  { name: 'a console without a level', address: '/', answers: { '/api/start': { ...START, levels: [], selected: null }, '/api/tenants': { tenants: [], next: { number: 2, colour: 'blue' } } }, go: () => undefined },
  { name: 'the first things of a new tenant, beside all else of a day', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.empty }, go: () => undefined },
  { name: 'the first things of a tenant that has some', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.some }, go: (page) => { page.all('[data-rows=start] a')[0]?.focus() } },
  { name: 'the first things of a tenant that were put away', address: '/l/acme/tenants/acme', answers: { '/api/tenants': REAL.tenants, [`${AT}/settings`]: REAL.settings.set, [`${AT}/today/start/counts`]: { ...REAL.start_here.counts, put_away: false } }, go: () => undefined },
  { name: 'what a tenant can pick from Personal', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.empty, [`${AT}/use/theirs`]: REAL.start_here.theirs, [`POST ${AT}/use/look`]: { ...REAL.use.look, names: [], notes: [] }, [`POST ${AT}/use`]: () => ({ ...REAL.use.query, ...undoneBy() }) }, go: (page) => page.press('Alt+G') },
  { name: 'the first profile, over a day', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.empty, [`${AT}/vault/forms`]: REAL.vault.forms, [`POST ${AT}/vault/command`]: REAL.vault.command }, go: async (page) => { await page.press('Alt+P'); await later(500) } },
  { name: 'the first lake, over a day', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.empty, [`${AT}/commands/storage.create`]: formOf('storage.create') }, go: async (page) => { await page.press('Alt+L'); await later(500) } },
  { name: 'a day that can’t be read', address: '/l/acme/today', answers: Object.fromEntries(Object.keys(DAYS.empty).map((part) => [`${AT}/today/${part}`, refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')])), go: () => undefined },
  { name: 'the day of an archived tenant', address: '/l/acme/today', answers: { ...A_DAY, '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one)) } }, go: () => undefined },
  { name: 'a task of today that has the focus', address: '/l/acme/today', answers: A_DAY, go: (page) => page.press('Alt+F') },
  { name: 'an entry of today that has the focus', address: '/l/acme/today', answers: A_DAY, go: (page) => { page.all('[data-rows=schedule] a')[3]?.focus() } },
  { name: 'a job of today that has the focus', address: '/l/acme/today', answers: A_DAY, go: (page) => { page.all('[data-rows=running] a')[0]?.focus() } },
  { name: 'a job of today that is to be cancelled', address: '/l/acme/today', answers: A_DAY, go: (page) => click(page, 'Cancel…') },
  { name: 'a preset that a task of today is about', address: '/l/acme/today', answers: RUNS_ONE, go: (page) => click(page, 'Run…: preset scopes') },
  // a box over a page that got no answer: it has a **Try again** of its own, as it covers the page's
  { name: 'a preset’s form that can’t be read now', address: '/l/acme/today', answers: { ...RUNS_ONE, [`${AT}/presets/scopes/run`]: AWAY }, go: (page) => click(page, 'Run…: preset scopes') },
  { name: 'Personal’s things that can’t be read now', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/start`]: REAL.start_here.empty, [`${AT}/use/theirs`]: AWAY }, go: (page) => page.press('Alt+G') },
  { name: 'an entry that can’t be read now', address: `/l/acme/schedule/${SCHEDULES.entry.about.id}`, answers: { ...SCHEDULED, [`${AT}/schedule/${encodeURIComponent(SCHEDULES.entry.about.id)}`]: AWAY }, go: () => undefined },
  { name: 'a revision that can’t be read now, in the form that runs it', address: '/l/acme/pipelines/nightly', answers: { ...SAMPLES['pipelines/:name']?.answers, [PIPE]: ({ query: { rev } }: Asked) => (rev ? AWAY : { ...NIGHTLY, latest: NIGHTLY.latest + 1 }) }, go: (page) => page.press('Alt+R') },
  { name: 'what is told to others of a day', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/update`]: REAL.today.update }, go: (page) => page.press('Alt+B') },
  { name: 'an update with nothing to tell', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/update`]: { ...REAL.today.update, update: { ...REAL.today.update.update, waiting: [], next: [] } } }, go: (page) => page.press('Alt+B') },
  { name: 'an update that can’t be read', address: '/l/acme/today', answers: { ...A_DAY, [`${AT}/today/update`]: refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.') }, go: (page) => page.press('Alt+B') },
  { name: 'what is told to others of a week', address: '/l/acme/review/2026-W51', answers: { ...weekOf(WEEKS.last, '2026-W51'), [`${AT}/review/2026-W51/update`]: REAL.weekly.update }, go: (page) => page.press('Alt+B') },
  { name: 'a week in which nothing was', address: '/l/acme/review', answers: weekOf(WEEKS.empty), go: () => undefined },
  { name: 'a week that is finished', address: '/l/acme/review', answers: weekOf(WEEKS.finished), go: () => undefined },
  { name: 'a finished week whose review is in the trash, and what was typed since', address: '/l/acme/review', answers: {
    ...finishedAs(FINISHED.trash),
    [`${AT}/drafts/${encodeURIComponent('day.week_finish:2026-W52')}/typed`]: { typed: { save: 'day.week_finish', of: '2026-W52', texts: { notes: 'More' }, was: {}, edit: 1, typed_at: '2026-12-22T14:00:00.000+00:00', writer: 'other', number: 1, is_saved: false } },
  }, go: () => undefined },
  { name: 'a finished week whose review is gone', address: '/l/acme/review', answers: finishedAs(FINISHED.gone), go: () => undefined },
  { name: 'a finish that is refused, with the notes that are typed', address: '/l/acme/review', answers: { ...weekOf(WEEKS.empty), [`POST ${AT}/review/2026-W52/finish`]: refused(409, 'WEEK_NOT_DECIDED', REAL.weekly.refused.error.message, REAL.weekly.refused.error.hint ?? '') }, go: async (page) => {
    await page.fill('Notes for next week', 'Ask Bo')
    await click(page, 'Finish the review')
  } },
  { name: 'a week with tasks that have no row', address: '/l/acme/review', answers: weekOf({ ...WEEKS.whole, open: { ...WEEKS.whole.open, open: { ...WEEKS.whole.open.open, unlisted: 2 } } }), go: () => undefined },
  { name: 'a week that is over', address: '/l/acme/review/2026-W51', answers: weekOf(WEEKS.last, '2026-W51'), go: () => undefined },
  { name: 'a week that can’t be read', address: '/l/acme/review', answers: Object.fromEntries(Object.keys(WEEKS.empty).map((part) => [`${AT}/review/this/${part}`, refused(503, 'LEVEL_UNREADABLE', 'its catalog can’t be read', 'Try again.')])), go: () => undefined },
  { name: 'the week of an archived tenant', address: '/l/acme/review', answers: { ...A_WEEK, '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived', archived_at: '2026-12-01T00:00:00+00:00' } : one)) } }, go: () => undefined },
  { name: 'a task to plan that has the focus', address: '/l/acme/review', answers: A_WEEK, go: (page) => { page.all('[data-rows=open] a')[0]?.focus() } },
  { name: 'a capture to decide that has the focus', address: '/l/acme/review', answers: { ...A_WEEK, [`POST ${AT}/inbox/delete`]: () => ({ ...REAL.inbox.deleted, ...undoneBy() }), [`POST ${AT}/tasks/status`]: () => ({ ...REAL.weekly.dropped, ...undoneBy() }) }, go: (page) => { page.all('[data-rows=captures] .week-row a')[0]?.focus() } },
  { name: 'a day for a task that is still open', address: '/l/acme/review', answers: A_WEEK, go: async (page) => { page.all('[data-rows=open] a')[0]?.focus(); await page.press('Alt+G') } },
  { name: 'tasks that are ticked in the review', address: '/l/acme/review', answers: A_WEEK, go: (page) => { page.all('[data-rows=open] input[type=checkbox]').slice(0, 2).forEach((one) => { one.click() }) } },
  { name: 'a task to mark done after its run', address: '/l/acme/today', answers: RUNS_ONE, go: async (page) => { await click(page, 'Run…: preset scopes'); await later(500); await page.click(page.the('.form-box button', 'Run')); await later(1000) } },
  { name: 'quick capture', address: '/l/acme/runs', answers: CAPTURE, go: async (page) => { await page.press('Ctrl+Shift+Space'); await page.fill('What to capture', 'Call Anna fri'); await later(200) } },
  { name: 'a capture that was refused, beside another text', address: '/l/acme/runs', answers: { ...CAPTURE, [`POST ${AT}/inbox/capture`]: async () => { await later(600); return refused(409, 'SECRET_IN_TEXT', 'the title holds a password', 'Leave it out.') } }, go: async (page) => {
    await page.press('Ctrl+Shift+Space')
    await page.press('Alt+K')
    await page.fill('What to capture', 'One')
    await page.press('Ctrl+Enter')
    await page.fill('What to capture', 'Two')
    await later(1200)
    page.button('Put it in the box') // it throws when that is not there
  } },
  { name: 'a file in quick capture', address: '/l/acme/runs', answers: CAPTURE, go: async (page) => {
    await page.press('Ctrl+Shift+Space')
    hand('paste', page.the('textarea', 'What to capture'), carrying([new File(['png'], 'image.png', { type: 'image/png' })]))
    await settled()
  } },
  { name: 'a template that was saved while it is typed', address: '/l/acme/templates/decision', answers: () => ({ ...aTemplate }), go: async (page) => {
    await write(page, 'mine')
    page.answers[`${AT}/templates/decision`] = { ...REAL.templates.page, version: 3, text: '## Theirs' }
    await later(11_000)
  } },
  { name: 'a template saved without a section that toft reads', address: '/l/acme/templates/decision', answers: () => ({ ...aTemplate, [`POST ${AT}/templates/decision/save`]: () => ({ ...REAL.templates.warned, version: REAL.templates.page.version, ...undoneBy() }) }), go: async (page) => { await write(page, ' '); await page.press('Ctrl+S'); await later(600); page.button('Close what the save said') } },
  { name: 'a template with a fill-in that there is not', address: '/l/acme/templates/decision', answers: () => ({ ...aTemplate }), go: async (page) => { await write(page, '{{titel}}'); await page.press('Ctrl+S') } },
  { name: 'captures that are ticked', address: '/l/acme/inbox', answers: FILES_IT, go: (page) => page.click(page.the('label.check', 'Select all')) },
  { name: 'documents that are ticked', address: '/l/acme/knowledge', answers: TICKED, go: (page) => page.click(page.the('input[type=checkbox]', 'Select every document shown')) },
  { name: 'a tag typed for documents that are ticked', address: '/l/acme/knowledge', answers: TICKED, go: async (page) => { await page.click(page.the('input[type=checkbox]', 'Select every document shown')); await page.press('Alt+G'); await page.fill('Tags to add, with commas between', 'q'); await page.press('ArrowDown') } },
  { name: 'what a change to all that is ticked would do', address: '/l/acme/knowledge', answers: TICKED, go: async (page) => {
    await page.click(page.the('input[type=checkbox]', 'Select every document shown'))
    await page.click(page.the('.many-bar .segments button', 'Kind'))
    await page.fill('The kind for all of them', 'note')
    await click(page, 'See what would change')
  } },
  { name: 'artifacts that are ticked, of an open view', address: '/l/acme/artifacts', typed: { text: 'x' }, answers: { ...TICKED, ...SAMPLES.artifacts?.answers }, go: (page) => page.click(page.the('input[type=checkbox]', 'Select every artifact shown')) },
  { name: 'a capture that has a kind to pick', address: '/l/acme/inbox', answers: FILES_IT, go: () => undefined },
  { name: 'a sort of the queue that has none left', address: '/l/acme/review-queue?why=stale', answers: QUEUE_OF_ONE, go: () => undefined },
  { name: 'a question of the queue', address: '/l/acme/review-queue', answers: QUEUE_OF_ONE, go: async (page) => { await page.press(' ') } },
  { name: 'a list that opens as it was left', address: '/l/acme/runs', answers: { [`${AT}/screens/runs`]: { kept: { status: 'failed' }, names: {}, gone: [] } }, go: () => undefined },
  { name: 'the name of a pin', address: '/l/acme/runs', answers: PINNED, go: async (page) => { await inMenu(page, 'Runs: sales'); await page.press('F2') } },
  { name: 'a pin that is dragged', address: '/l/acme/runs', answers: PINNED, go: async (page) => {
    await inMenu(page, 'Runs: sales')
    for (const [kind, clientY] of [['pointerdown', 10], ['pointermove', 40]] as const) document.activeElement?.dispatchEvent(new PointerEvent(kind, { bubbles: true, pointerId: 1, button: 0, buttons: 1, clientY }))
    await settled()
  } },
  { name: 'a line of Recent with the focus', address: '/l/acme/runs', answers: PINNED, go: (page) => inMenu(page, 'sales') },
  { name: 'one that is looked for in what was opened', address: '/l/acme/recent', answers: SAMPLES.recent?.answers ?? {}, go: async (page) => {
    await page.fill('Filter what was opened', 'sal')
    page.all('.opened-line a')[0]?.focus()
    await settled()
  } },
  { name: 'the sheet of keys', address: '/l/acme/runs', answers: {}, go: (page) => page.press('F1') },
  { name: 'the filters of a page with little room', address: '/l/acme/runs?status=failed', answers: () => { giveRoom(700); return {} }, go: (page) => page.press('Alt+F') },
  { name: 'the menu in a narrow window', address: '/l/acme/runs', answers: {}, go: async (page) => { widen(700); await settled(); await page.press('Ctrl+\\') } },
  { name: 'a page beside another', address: '/l/acme/runs', answers: {}, go: async () => { beside.value = { level: 'acme', place: pageIn('acme', 'sessions') }; await settled() } },
]

/** Each part of a page that takes keys itself (`usePartKeys`): its name, a state that has it, and where
 * the focus goes in it; none where it has the focus already. */
export const PARTS: [name: string, state: string, box: string][] = [
  ['On a row', 'runs', '[data-row] a'], ['On a row', 'a task of what comes next', ''], ['In the rows', 'the rows of a query', '[role=grid]'], ['In the rows', 'a word that is looked for in the rows', ''],
  ['In the log', 'runs/:runId', '[role=log]'], ['In the log', 'words that are looked for in a log', ''], ['In the tags', 'a tag typed for documents that are ticked', '.tag-field input'],
  ['In the graph', 'graph', '.graph'], ['On the board', 'tasks', '.board a'], ['On the board', 'a card that is picked up with the keys', ''],
  ['In the week', 'schedule', '.timetable a'], ['In the week', 'an entry that is picked up with the keys', ''], ['In the month', '/l/acme/schedule?when=2026-12', '.month a'], ['In the days', 'the small month of the daily log', ''], ['In the question', 'an hour for a task', '.set-aside button'],
  ['In the diagram', 'pipelines/:name', '.steps-box button[tabindex="0"]'], ['In the SQL', 'queries/:name', '.sql'], ['In the text', 'documents/:id', '.editor'], ['In the text', 'templates/:name', '.editor'], ['In the text', 'a file in quick capture', '.capture-text'],
  ['In the outline', 'the outline of a document', '[aria-label="To a heading"]'], ['In the list', 'what supersedes an artifact', '[role=combobox]'], ['In the list', 'Ctrl+K', ''], ['In the list', 'the archived tenants under More', ''], ['In the list', 'the colours of a tenant', ''],
  ['In the menu', 'the menu in a narrow window', ''],
]
/** The focus goes into `box`: what has it then. */
export function into(page: ShownPage, box: string): Element | null {
  const [found] = page.all(box || 'nothing')
  if (box) (found?.shadowRoot?.querySelector<HTMLElement>('.cm-content') ?? found)?.focus()
  return focusedNow()
}
