// A project started from a design, on the design's page (screen 18), with the server's own answers.
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it, vi } from 'vitest'
import { PROJECT_KINDS } from '../src/screens/designs/shapes'
import { keepers } from '../src/screens/documents/keeper'
import { unsavedNow } from '../src/unsaved'
import { REAL } from './answers'
import './drawing'
import { type Answers, type Asked, close, focused, later, open, refused, settled, type ShownPage, START } from './page'

const { starts: REALS } = REAL
const ID = REALS.design.id
const LEVEL = '/api/levels/acme'
const [AT, TEXT, LINKS] = [`${LEVEL}/designs/${ID}`, `${LEVEL}/documents/${ID}`, `${LEVEL}/artifacts/${ID}`]
const NAME = REALS.started.project
const PROJECT = (REALS.started_page.links as { id: string; name: string; type: string }[]).find(({ type }) => type === 'implements') as { id: string; name: string }

afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
  expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
})
/** A server of the design, from which a project can be started once. */
function server(more: Answers = {}): Answers {
  let made = false
  const text = (stage: string) => ({ ...REALS.document, fields: { ...REALS.document.fields, stage } })
  return {
    [AT]: () => (made ? { ...REALS.design, stage: 'building' } : REALS.design),
    [`${LEVEL}/designs/templates`]: REAL.designs.templates,
    [TEXT]: () => text(made ? 'building' : 'captured'),
    [`${LEVEL}/documents/words`]: REAL.documents.words,
    [LINKS]: () => (made ? REALS.started_page : REALS.page),
    [`POST ${LINKS}/visit`]: {},
    [`POST ${AT}/start`]: () => { made = true; return REALS.started },
    [`POST ${LEVEL}/changes/${REALS.started.undo ?? ''}/undo`]: () => { made = false; return {} },
    [`POST ${TEXT}/fields`]: { ...REAL.documents.fielded, warnings: [] },
    ...more,
  }
}
async function design(answers: Answers = server(), id = ID): Promise<ShownPage> {
  const page = await open(`/l/acme/design/${encodeURIComponent(id)}`, answers)
  await vi.dynamicImportSettled()
  await vi.waitFor(async () => { await settled(); expect(page.all('.editor').length).toBe(1) }, { timeout: 5000 })
  return page
}
/** The box, opened by its key. */
async function box(answers?: Answers): Promise<ShownPage> {
  const page = await design(answers)
  page.all('button').find((one) => one.textContent?.includes('Start a project'))?.focus() // and not the text, as the page opens
  await page.press('Alt+Y')
  return page
}
const sent = (page: ShownPage) => page.of(`${ID}/start`, 'POST').map(({ body }) => body)
const boxes = (page: ShownPage) => page.all<HTMLDialogElement>('dialog.form-box')
const tick = (page: ShownPage, text: string) => page.the('label.choice', text).querySelector('input') as HTMLInputElement
const press = async (one: HTMLElement) => { one.click(); await settled() }
const field = (page: ShownPage) => page.the('.form-box label', 'Project name').querySelector('input') as HTMLInputElement
const notice = (page: ShownPage) => page.the('.notice', '').textContent ?? ''
const start = (page: ShownPage) => page.the('.document-acts button', 'this')

it('proposes the project of the design with a task for each open question', async () => {
  const page = await box()
  expect(boxes(page).length).toBe(1)
  expect(page.text).toContain('The project is made in acme and linked to “Refunds feed” by implements.')
  expect(field(page).value).toBe('refunds-feed')
  expect(document.activeElement).toBe(field(page))
  expect(tick(page, 'component').checked).toBe(true)
  expect([tick(page, 'Which <b>schema</b>?').checked, tick(page, 'UTC?').checked]).toEqual([true, true])
  expect(tick(page, 'Move this design from captured to building').checked).toBe(true)
  expect(tick(page, 'Move this design').parentElement?.textContent).toContain('10 lines of its checklist are still open')
  expect(page.the('.form-box', '').textContent).not.toContain('Who owns it') // it is answered
  expect(sent(page)).toEqual([])
})

it('offers the kinds that a project can be', () => {
  expect(PROJECT_KINDS).toEqual(REALS.kinds)
})

it('makes the project as it is told, says so, and takes it back with Undo', async () => {
  const page = await box()
  await page.fill('Project name', 'work/refunds')
  await press(tick(page, 'UTC?'))
  await press(tick(page, 'library'))
  await press(tick(page, 'Move this design'))
  await page.press('Ctrl+Enter', field(page))
  expect(sent(page)).toEqual([{ name: 'work/refunds', kind: 'library', base: 1, keep_stage: true, leave_out: [5], bring: [] }])
  expect(boxes(page)).toEqual([])
  expect(notice(page)).toContain('Made the project refunds-feed with 1 task; the design is building now (docs.start_project).')
  expect(notice(page)).not.toContain('review checklist are open') // the box said so
  expect(page.the('.design-stages [aria-current]', '').textContent).toContain('building')
  expect(start(page).textContent).toContain('refunds-feed implements this')
  expect(focused()).toContain('refunds-feed implements this') // the button that opened the box
  await page.press('Alt+Z')
  expect(start(page).textContent).toContain('Start a project from this design')
  expect(page.the('.design-stages [aria-current]', '').textContent).toContain('captured')
  // it is done: the next one begins as the design has it
  await page.press('Alt+Y')
  expect([field(page).value, tick(page, 'UTC?').checked]).toEqual(['refunds-feed', true])
})

it('leads to the project that implements it', async () => {
  const page = await design(server({ [LINKS]: REALS.started_page }))
  expect(page.text).not.toContain('Start a project from this design')
  await page.press('Alt+Y')
  expect(window.location.pathname).toBe(`/l/acme/projects/${PROJECT.name}`)
})

it('counts no project that is gone, and shows the links when several implement it', async () => {
  const at = (...links: object[]) => server({ [LINKS]: { ...REALS.page, links } })
  const page = await design(at({ ...PROJECT, status: 'trashed' }, { ...PROJECT, status: 'missing' }, { ...PROJECT, type: 'mentions' }, { ...PROJECT, direction: '->' }))
  expect(start(page).textContent).toContain('Start a project')
  close()
  const two = await design(at(PROJECT, { ...PROJECT, id: 'B', link_id: 'L', name: 'refunds-old' }))
  await two.press('Alt+Y')
  expect(start(two).textContent).toContain(`${NAME} and 1 more implement this`)
  expect(two.button('Links').getAttribute('aria-current')).toBe('true')
  expect(focused()).toContain('Links')
})

it('says nothing of a project until it is known, and offers one when it can’t be', async () => {
  let answer: (it: unknown) => void = () => {}
  const never = { [LINKS]: () => new Promise((ok) => { answer = ok }) }
  const half = await design(server({ ...never, [AT]: REALS.stopped }))
  expect(half.button(`Go on with the project ${NAME}`)).toBeDefined() // that is known without them
  close()
  const page = await design(server(never))
  expect(page.all('.document-acts button').some((one) => one.textContent?.includes('project'))).toBe(false)
  answer(refused(409, 'LEVEL_BUSY', 'something else writes in acme', 'Try again.'))
  await settled()
  expect(start(page).textContent).toContain('Start a project')
})

it('keeps what was picked when it is refused, and when it is closed', async () => {
  const answers = server()
  answers[`POST ${AT}/start`] = Response.json(REALS.name_taken, { status: 409 })
  const page = await box(answers)
  await page.fill('Project name', 'orders-lake')
  await press(tick(page, 'UTC?'))
  await page.press('Ctrl+Enter')
  expect(page.the('.form-box [role=alert]', '').textContent).toContain('orders-lake-2')
  expect([field(page).value, tick(page, 'UTC?').checked]).toEqual(['orders-lake', false])
  expect(page.all('.notice')).toEqual([])
  await page.press('Escape')
  expect(boxes(page)).toEqual([])
  expect(focused()).toContain('Start a project')
  expect(unsavedNow.size).toBe(1) // the browser asks before a reload loses it
  await page.press('Alt+Y')
  expect([field(page).value, tick(page, 'UTC?').checked, tick(page, 'Which').checked]).toEqual(['orders-lake', false, true])
})

it('reads the questions again when the text was changed, and knows each by its words', async () => {
  const answers = server()
  let now: object = REALS.design
  answers[AT] = () => now
  answers[`POST ${AT}/start`] = () => {
    now = { ...REALS.design, edit: 4, questions: [{ line: 3, text: 'New one' }, { line: 4, text: 'Which <b>schema</b>?' }, { line: 9, text: 'UTC?' }] }
    return Response.json(REALS.text_changed, { status: 409 })
  }
  const page = await box(answers)
  await press(tick(page, 'UTC?'))
  await page.press('Ctrl+Enter')
  expect(page.the('.form-box [role=alert]', '').textContent).toContain('The questions here are those it has now.')
  expect([tick(page, 'New one').checked, tick(page, 'UTC?').checked]).toEqual([true, false])
  await later(500)
  await page.press('Ctrl+Enter')
  expect(sent(page).at(-1)).toMatchObject({ base: 4, leave_out: [9] })
})

it('has what was typed last kept before it reads the questions', async () => {
  const answers = server()
  answers[`POST ${TEXT}/draft`] = { ...REAL.documents.drafted, edit: 2, draft: true, latest: 1 }
  answers[`POST ${TEXT}/save`] = { ...REAL.documents.saved, edit: 2, draft: false, latest: 2, version: 2, name: null, new: true }
  const page = await design(answers)
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  view?.dispatch({ changes: { from: 0, insert: 'x' } })
  const before = page.asked.length
  await page.press('Alt+Y')
  const asked = page.asked.slice(before).map(({ method, path }) => `${method} ${path}`)
  expect(asked.indexOf(`POST ${TEXT}/draft`)).toBeGreaterThanOrEqual(0)
  expect(asked.lastIndexOf(`GET ${AT}`)).toBeGreaterThan(asked.indexOf(`POST ${TEXT}/save`))
  expect(page.the('.form-box button', 'Create project').getAttribute('aria-disabled')).toBeNull()
})

it('starts none from a text that is not kept, and leaves that its key', async () => {
  const answers = server()
  answers[`POST ${TEXT}/draft`] = refused(409, 'DISK_FULL', 'no room is left', 'Free some room.')
  const page = await design(answers)
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  view?.dispatch({ changes: { from: 0, insert: 'x' } })
  await page.press('Alt+Y')
  expect(page.the('.form-box button', 'Create project').textContent).toContain('What you typed last is not kept yet')
  await page.press('Ctrl+Enter')
  expect(sent(page)).toEqual([])
  await page.press('Escape')
  expect(start(page).textContent).toContain('Its text is not kept yet')
  await press(start(page))
  expect(boxes(page)).toEqual([])
})

it('makes one for two presses, and tells of it when the box was closed meanwhile', async () => {
  let answer: () => void = () => {}
  const answers = server()
  const really = answers[`POST ${AT}/start`] as () => object
  answers[`POST ${AT}/start`] = () => new Promise((ok) => { answer = () => ok(really()) })
  const page = await box(answers)
  await later(500)
  await Promise.all([page.press('Ctrl+Enter'), page.press('Ctrl+Enter')]) // before the page is drawn again
  await page.press('Ctrl+Enter')
  await press(page.the('.form-box button', 'Create project'))
  expect(sent(page).length).toBe(1)
  expect(page.the('.form-box [role=status]', '').textContent).toContain('It is being made.')
  await page.press('Escape')
  expect(boxes(page)).toEqual([])
  await page.press('Alt+Y') // it is not made twice from another box either
  await page.press('Ctrl+Enter')
  expect(sent(page).length).toBe(1)
  await page.press('Escape')
  answer()
  await settled()
  expect(notice(page)).toContain('Made the project refunds-feed')
  expect(start(page).textContent).toContain('refunds-feed implements this')
})

it('is done with the answer, however long the page takes to show what there is now', async () => {
  const page = await box()
  const really = page.answers[`POST ${AT}/start`] as () => object
  for (const [answer, boxesLeft] of [[Response.json(REALS.name_taken, { status: 409 }), 1], [really, 0]] as const) {
    page.answers[`POST ${AT}/start`] = answer
    let answers: () => void = () => {}
    page.answers[TEXT] = () => new Promise((ok) => { answers = () => ok(REALS.document) })
    await later(500)
    await page.press('Ctrl+Enter')
    expect(boxes(page).length).toBe(boxesLeft)
    expect(page.text).not.toContain('It is being made.')
    page.answers[TEXT] = REALS.document
    answers()
    await later(1000)
  }
  expect(sent(page).length).toBe(2)
})

it('says so in a notice when it is refused after the box was closed', async () => {
  let answer: (it: Response) => void = () => {}
  const page = await box(server({ [`POST ${AT}/start`]: () => new Promise((ok) => { answer = ok }) }))
  await later(500)
  await page.press('Ctrl+Enter')
  await page.press('Escape')
  answer(Response.json(REALS.name_taken, { status: 409 }))
  await settled()
  expect(notice(page)).toContain('No project was started from “Refunds feed”')
})

const STOPPED = REALS.stopped.unfinished_start as NonNullable<typeof REALS.stopped.unfinished_start>

it('goes on with one that stopped halfway, says what there is, and shows Doctor when that can’t be', async () => {
  const answers = server()
  const really = answers[`POST ${AT}/start`] as () => object
  answers[AT] = REALS.stopped
  answers[LINKS] = REALS.started_page // so far it came
  answers[`POST ${AT}/start`] = refused(409, 'START_UNFINISHED', 'starting the project refunds-feed stopped halfway', 'Let toft put it right.')
  const page = await design(answers)
  await press(page.button(`Go on with the project ${NAME}`))
  expect(page.the('.form-box', '').textContent).toContain(`stopped halfway, with the project ${NAME}, its link to the design, the design at building, 1 task.`)
  expect(page.all('.form-box input')).toEqual([])
  await later(500)
  await page.press('Ctrl+Enter')
  expect(sent(page)).toEqual([{ name: NAME }])
  expect(page.link('Open Doctor').getAttribute('href')).toBe('/l/acme/storage/doctor')
  await later(500)
  page.answers[AT] = REALS.design
  page.answers[`POST ${AT}/start`] = () => ({ ...really(), warnings: [{ code: 'START_RESUMED', message: 'it was gone on with', hint: null }, { code: 'STAGE_KEPT', message: 'the design stays at in use', hint: null }] })
  await later(500)
  await page.press('Ctrl+Enter')
  expect(notice(page)).toContain('Made the project refunds-feed')
  expect(notice(page)).not.toContain('was gone on with') // the box said so
  expect(notice(page)).toContain('the design stays at in use')
})

it('takes back one that stopped halfway, and says what stays of it', async () => {
  const undo = `POST ${LEVEL}/changes/${STOPPED.run_id}/undo`
  const answers = server({ [AT]: REALS.stopped, [undo]: refused(409, 'CHANGED_SINCE', 'a task that it made was changed since', 'Nothing was changed.') })
  const page = await box(answers)
  await press(page.the('.form-box button', 'Take it back'))
  expect(page.the('.form-box [role=alert]', '').textContent).toContain('a task that it made was changed since')
  await later(500)
  page.answers[AT] = REALS.design
  page.answers[undo] = { undone: 'docs.start_project', stays: ['1 task stays: changed since'] }
  await press(page.the('.form-box button', 'Take it back'))
  expect(boxes(page)).toEqual([])
  expect(notice(page)).toContain('Took back what was made of the project refunds-feed, but not all of it: 1 task stays: changed since (docs.undo).')
  expect(start(page).textContent).toContain('Start a project from this design')
  expect(sent(page)).toEqual([])
})

it('starts a new one when the one before stopped as it was taken back', async () => {
  const page = await design(server({ [AT]: { ...REALS.stopped, unfinished_start: { ...STOPPED, back: true } }, [LINKS]: REALS.started_page }))
  expect(start(page).textContent).toContain('Start a project from this design')
  await page.press('Alt+Y')
  expect(page.the('.form-box', '').textContent).toContain('What is left of it is taken back first.')
  expect(field(page).value).toBe('refunds-feed')
  await later(500)
  await page.press('Ctrl+Enter')
  expect(sent(page).length).toBe(1)
  expect(sent(page)[0]).toMatchObject({ kind: 'component', bring: [] })
})

it('copies what is personal’s only when it is ticked, and says where to', async () => {
  const page = await box()
  const [note, task] = REALS.design.personal
  if (!note || !task) throw new Error('the design has two of personal’s')
  const part = page.the('.form-box .choices', 'Copied into acme’s project folder only if you tick it')
  expect(part.textContent).toContain(`${task.title} (a task)`)
  expect([tick(page, note.title).checked, tick(page, task.title).checked]).toEqual([false, false])
  await press(tick(page, note.title))
  await page.press('Escape')
  await page.press('Alt+Y') // what was picked stays while the tab is open
  expect([tick(page, note.title).checked, tick(page, task.title).checked]).toEqual([true, false])
  await press(tick(page, task.title))
  page.answers[AT] = { ...REALS.design, personal: [note] } // the task's link was taken off since
  await page.press('Escape')
  await page.press('Alt+Y')
  expect(page.the('.form-box .choices', 'Copied into').textContent).not.toContain(task.title)
  await later(500)
  await page.press('Ctrl+Enter')
  expect(sent(page)[0]).toMatchObject({ bring: [note.id] })
  expect(notice(page)).not.toContain('not copied') // the box said so
})

it('has no such part when nothing of personal’s is linked', async () => {
  const page = await box(server({ [AT]: { ...REALS.design, personal: [] } }))
  expect(page.the('.form-box', '').textContent).not.toContain('personal')
})

it('says of a name that is taken when it is this design’s own project that has it', async () => {
  const answers = server()
  answers[`POST ${AT}/start`] = () => { page.answers[LINKS] = REALS.started_page; return refused(409, 'SCOPE_EXISTS', 'scope refunds-feed exists', 'Pick a free name.') }
  const page = await box(answers)
  await later(500)
  await page.press('Ctrl+Enter')
  expect(page.the('.form-box [role=alert]', '').textContent).toContain('It implements this design already')
  expect(page.link('Open refunds-feed').getAttribute('href')).toBe(`/l/acme/projects/${PROJECT.name}`)
  await page.fill('Project name', 'other')
  expect(page.the('.form-box [role=alert]', '').textContent).not.toContain('It implements this design already')
})

it('says what it needs: a name, and of a decision record what it is built as', async () => {
  const page = await box(server({ [AT]: { ...REALS.design, project_name: null, project_kind: null, questions: [] } }))
  const create = () => page.the('.form-box button', 'Create project').textContent
  expect(page.text).toContain('It has no open question: the project starts with no task.')
  expect(create()).toContain('Give the project a name first')
  await page.fill('Project name', ' adr ') // a space comes with a name that is pasted
  expect(create()).toContain('Say what kind of project it is first')
  await page.press('Alt+K')
  expect((document.activeElement as HTMLInputElement).value).toBe('library')
  await press(tick(page, 'script'))
  await page.press('Ctrl+Enter')
  expect(sent(page)).toEqual([{ name: 'adr', kind: 'script', base: 1, keep_stage: false, leave_out: [], bring: [] }])
})

it('says that the project goes in the design’s initiatives too, and in none of personal’s', async () => {
  const initiatives = [{ id: 'A', name: 'Move <billing>', link_id: 'L' }, { id: 'personal:B', name: 'Mine', link_id: 'M' }]
  const page = await box(server({ [`${LEVEL}/initiatives/of/${ID}`]: { id: ID, initiatives } }))
  expect(page.the('.form-box', '').textContent).toContain('The project and its tasks go in “Move <billing>” too, as this design is.')
})

it('offers no move of a design that is further on', async () => {
  const page = await box(server({ [AT]: { ...REALS.design, stage: 'validated' } }))
  expect(page.the('.form-box', '').textContent).not.toContain('Move this design')
})

it('asks before building while nothing is built, and starts a project from there', async () => {
  const page = await design(server({ [AT]: { ...REALS.design, questions: [], checklist: [], lines: 0, ticked: 0 } }))
  const building = page.the('.design-stages button', 'building')
  building.focus()
  await page.click(building)
  const said = page.the('dialog', '').textContent
  expect(said).toContain('No project implements this design yet.')
  expect(said).toContain('Building usually has a project that implements this design. None does yet.')
  await later(600)
  await page.press('Alt+Y')
  expect(boxes(page).length).toBe(1)
  expect(page.all('dialog').length).toBe(1)
  await page.press('Escape')
  expect(document.activeElement).toBe(building)
  await page.click(building)
  await page.press('Alt+Y') // before the question takes any key it is the page's, for the same
  expect(page.all('dialog').length).toBe(1)
  await page.press('Escape')
  expect(focused()).toContain('Start a project from this design')
  await page.click(building)
  await later(600)
  await page.press('Enter')
  expect(page.of('/fields', 'POST').map(({ body }) => body)).toEqual([{ fields: { stage: 'building' } }])
})

it('asks nothing of building once a project implements it', async () => {
  const answers = server({ [LINKS]: REALS.started_page, [AT]: { ...REALS.design, questions: [], checklist: [], lines: 0, ticked: 0 } })
  const page = await design(answers)
  await page.click(page.the('.design-stages button', 'building'))
  expect(page.all('dialog')).toEqual([])
  expect(page.of('/fields', 'POST').length).toBe(1)
})

it('starts none in an archived tenant or from one of personal’s, and says why', async () => {
  const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
  const page = await design(server({ '/api/start': { ...START, levels } }))
  expect(start(page).textContent).toMatch(/archived/)
  await page.press('Alt+Y')
  expect(boxes(page)).toEqual([])
  close()
  const id = `personal:${ID}`
  const path = (of: string) => `${LEVEL}/${of}/${encodeURIComponent(id)}`
  const its = await design({
    [path('designs')]: { ...REALS.design, id, read_only: true }, [path('documents')]: { ...REALS.document, id, level: 'personal', read_only: true },
    [path('artifacts')]: { ...REALS.page, artifact: { ...REALS.page.artifact, id } }, [`POST ${path('artifacts')}/visit`]: {}, [`${LEVEL}/documents/words`]: REAL.documents.words,
    [`${LEVEL}/designs/templates`]: REAL.designs.templates,
  }, id)
  expect(start(its).textContent).toMatch(/read-only/)
})

it('puts no name that was typed in an address', async () => {
  const page = await box(server({ [`POST ${AT}/start`]: ({ body }: Asked) => refused(400, 'INVALID_NAME', `a name breaks the rule${body ? '' : '?'}`, 'See the rule.') }))
  await page.fill('Project name', 'Secret-Name')
  await page.press('Ctrl+Enter')
  await page.press('Escape')
  expect(window.location.href).not.toContain('Secret-Name')
  expect(page.asked.map(({ path }) => path).join()).not.toContain('Secret-Name')
})
