// The design space (screens 16, 17 and 18), with the server's own answers.
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it, vi } from 'vitest'
import type { Design } from '../src/screens/designs/shapes'
import { statesOf } from '../src/screens/designs/sections'
import { keepers } from '../src/screens/documents/keeper'
import type { Document } from '../src/screens/documents/shapes'
import { artifactOf, REAL } from './answers'
import './drawing'
import { type Answers, type Asked, close, focused, later, madeBy, open, refused, settled, type ShownPage, START, undoneBy } from './page'

const { designs: REALS, documents: DOCS } = REAL
const AT = '/api/levels/acme/designs'
const TEXTS = '/api/levels/acme/documents'
const ID = REALS.design.id
const IDEA = DOCS.document.id

afterEach(() => {
  for (const keeper of [...keepers]) keeper.drop()
  close()
  expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
})
/** The page at `address`, with the part of it that comes in a file of its own. */
async function show(address: string, answers: Answers, typed: Record<string, string> = {}): Promise<ShownPage> {
  const page = await open(address, answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  return page
}
const lines = (page: ShownPage, selector: string) => page.all(selector).map((one) => one.textContent?.replace(/\s+/g, ' ').trim())
const change = async (box: HTMLElement) => { box.click(); await settled() }

// -- the library -------------------------------------------------------------------------------

const library = (at = '', more: Answers = {}, typed: Record<string, string> = {}) => show(`/l/acme/designs${at}`, { [AT]: REALS.list, ...more }, typed)

it('lists every design with its stage, its initiative, its project, its baseline and its checklist', async () => {
  const page = await library()
  expect(lines(page, 'tbody tr').map((said) => said?.replace(/today \d\d:\d\d$/, '').replace(/today \d\d:\d\d/, 'TIME'))).toEqual([
    'Lake layoutdata modelcapturednonenone yetnone yet0 of /10 ticked',
    'Orders <b>extract</b>data pipelinedesignednoneorders-lakev2 · TIME1 of /13 ticked',
    'Personal read-only here Watermarkssystemcapturednonenone yetnone yet1 of /12 ticked',
    'Personal read-only here Refundssystemcapturednonenone yetnone yet0 of /12 ticked',
    'Refunds at Contososystemcapturednonenone yetnone yet0 of /12 ticked',
    'Billing on ORA7systemcapturedMove <b>billing</b>none yetnone yet0 of /12 ticked',
  ])
  expect(page.the('td a', 'Orders').getAttribute('href')).toBe(`/l/acme/design/${ID}`)
  expect(page.text).toContain('6 designs in acme and Personal · 1 designed with checklist lines still open')
  expect(page.text).toContain('6 of 6 shown')
})

it('is filtered by stage, project, level and title, and an address keeps all but the title', async () => {
  const page = await library()
  await page.click(page.the('button', 'designed 1'))
  await page.click(page.the('button', 'captured 5'))
  expect(page.the('button', 'designed 1').getAttribute('aria-pressed')).toBe('true')
  await page.fill('Project', 'named orders-lake')
  await page.click(page.the('.choice', 'Personal').querySelector('input') as HTMLElement)
  await page.click(page.button('Checklist'))
  await page.type('Filter designs', 'orders')
  expect(page.of('/designs').at(-1)?.query).toEqual({ stages: 'captured,designed', project: 'orders-lake', level: 'personal', sort: 'checklist', title: 'orders', limit: '50' })
  const address = new URLSearchParams(window.location.search)
  expect([address.get('stages'), address.get('project'), address.get('level'), address.get('title')]).toEqual(['captured,designed', 'orders-lake', 'personal', null])
  await page.fill('Project', 'none')
  expect(page.of('/designs').at(-1)?.query).toMatchObject({ implemented: 'no' })
  expect(page.of('/designs').at(-1)?.query).not.toHaveProperty('project')
  await page.fill('Project', 'named orders-lake')
  await page.press('Alt+X')
  expect(page.of('/designs').at(-1)?.query).toEqual({ sort: 'checklist', limit: '50' })
  expect(page.the('th[aria-sort]', 'Checklist').getAttribute('aria-sort')).toBe('descending')
})

const MOVING = 'Move <b>billing</b>'
const [AUDIT, MOVED] = REALS.initiatives.initiatives.map(({ id }) => id)
const NAMES = '/api/levels/acme/initiatives/names'
const choices = (page: ShownPage, label: string) => [...page.the('select', label).querySelectorAll('option')].map((one) => one.textContent)

it('says which initiatives a design belongs to, each a link, and when that is not known', async () => {
  const [one, ...others] = REALS.list.designs
  const both = [{ id: 'A', name: 'Audit' }, { id: 'personal:B', name: 'personal:Audit' }]
  const page = await library('', { [AT]: { ...REALS.list, designs: [{ ...one, initiatives: both }, { ...others[0], initiatives: null }] } })
  expect(page.all('tbody td:nth-child(3) a').map((a) => [a.textContent, a.getAttribute('href')])).toEqual([
    ['Audit', '/l/acme/initiatives/A'], ['Audit', '/l/acme/initiatives/personal%3AB'],
  ])
  expect(lines(page, 'tbody td:nth-child(3)')).toEqual(['Audit, Personal read-only here Audit', 'not known']) // the sign tells the two apart
})

it('is filtered by an initiative, or by none, and keeps one that is not there any more', async () => {
  const page = await library('', { [NAMES]: REALS.initiatives })
  expect(choices(page, 'Initiative')).toEqual(['Any', 'No initiative', 'Audit · paused', `${MOVING} · done`, 'Learn Rust · Personal'])
  await page.fill('Initiative', MOVED ?? '')
  expect(page.of('/designs').at(-1)?.query).toEqual({ initiative: MOVED, limit: '50' })
  expect(new URLSearchParams(window.location.search).get('initiative')).toBe(MOVED)
  await page.fill('Initiative', 'none')
  expect(page.of('/designs').at(-1)?.query).toEqual({ initiative: 'none', limit: '50' })
  await page.press('Alt+X')
  expect(page.of('/designs').at(-1)?.query).toEqual({ limit: '50' })
  close()
  const gone = await library('?initiative=GONE', { [NAMES]: REALS.initiatives, [AT]: refused(404, 'INITIATIVE_NOT_FOUND', 'there is no such initiative', 'See toft work initiatives.') })
  expect(choices(gone, 'Initiative').at(-1)).toBe('One that is not listed any more')
  expect(gone.text).toContain('there is no such initiative')
  await gone.press('Alt+X')
  expect(gone.of('/designs').at(-1)?.query).toEqual({ limit: '50' })
})

it('shows them by stage as well, without asking again, archived ones only when they are picked', async () => {
  const page = await library()
  const asked = page.of('/designs').length
  await page.press('Alt+B')
  expect(page.of('/designs').length).toBe(asked)
  expect(lines(page, '.board .column').map((said) => said?.replace(/ ?\d.*/, ''))).toEqual(['captured', 'researching', 'designed', 'building', 'validated', 'reusable', 'in use'])
  expect(page.the('.column', 'designed: 1').querySelector('a')?.textContent).toBe('Orders <b>extract</b>')
  expect(page.the('.column', 'designed: 1').textContent).toMatch(/baseline v2 · today \d\d:\d\d/)
  await page.click(page.the('button', 'archived 0'))
  expect(page.all('.board .column').length).toBe(1)
  expect(new URLSearchParams(window.location.search).get('show')).toBe('stages')
})

it('says what there is of none, of none that match, and of more than it shows', async () => {
  const empty = { designs: [], found: 0, open: 0, counts: [], projects: [] }
  const none = await library('', { [AT]: empty })
  expect(none.text).toContain('No designs in acme yet')
  expect(none.text).toContain('toft --tenant acme docs new TITLE --kind design')
  close()
  const no = await library('?stages=in_use', { [AT]: empty })
  expect(no.text).toContain('No design matches these filters')
  close()
  const page = await library('', { [AT]: { ...REALS.list, found: 90 } })
  await page.press('Alt+M')
  expect(page.of('/designs').at(-1)?.query).toEqual({ limit: '100' })
})

it('says nothing of designs before it knows of any, and keeps what it showed when an answer fails', async () => {
  let answer: (it: object) => void = () => {}
  let down = false
  const page = await library('', { [AT]: () => (down ? refused(500, 'X', 'the catalog is locked', 'Try again.') : new Promise((ok) => { answer = ok })) })
  expect(page.text).toContain('Asking for the designs of acme…')
  expect(page.text).not.toMatch(/No design|0 design|0 of|captured 0/)
  answer(REALS.list)
  await settled()
  close()
  const again = await library()
  down = true
  again.answers[AT] = refused(500, 'X', 'the catalog is locked', 'Try again.')
  await later(11_000)
  expect(again.text).toContain('the catalog is locked')
  expect(again.all('tbody tr').length).toBe(6)
})

it('does not let the late answer of an earlier filter take the place of the last one', async () => {
  const waiting: Record<string, (it: object) => void> = {}
  const page = await library('', {
    [AT]: ({ query }: Asked) => (query.stages ? new Promise((ok) => { waiting[query.stages ?? ''] = ok }) : REALS.list),
  })
  await page.click(page.the('button', 'designed'))
  await page.click(page.the('button', 'building'))
  waiting['designed,building']?.({ ...REALS.list, designs: [REALS.list.designs[1]], found: 1 })
  await settled()
  waiting.designed?.({ ...REALS.list, designs: REALS.list.designs.slice(2), found: 3 })
  await settled()
  expect(page.all('tbody tr').length).toBe(1)
  expect(page.text).toContain('1 of 1 shown')
})

it('has no level to pick in Personal, and says what an archived tenant is', async () => {
  const page = await show('/l/personal/designs', { '/api/levels/personal/designs': { ...REALS.list, designs: [] } })
  expect(page.all('.choices')).toEqual([])
  close()
  const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
  const old = await library('', { '/api/start': { ...START, levels } })
  expect(old.the('.personal-note', 'archived')).toBeTruthy()
})

it('counts them by stage for each level in Global, and names none', async () => {
  const counts = REALS.counts.counts.map((one) => (one.stage === 'archived' ? { ...one, designs: 7 } : one))
  const page = await show('/global/designs', { [`${AT}/counts`]: { ...REALS.counts, counts } })
  expect(page.text).toContain('acme4 designs · 3 captured · 1 designed · 7 archived')
  expect(page.shown).not.toContain('Orders')
  expect(page.of('/designs')).toEqual([])
})

// -- a new design ------------------------------------------------------------------------------

const idea = { ...DOCS.document, kind: 'idea', title: 'Read <b>less</b>' }
const made = { ...REALS.made, id: ID, title: 'Orders extract' }
const NEW: Answers = {
  [`${AT}/templates`]: REALS.templates,
  [TEXTS]: ({ query }: Asked) => ({ documents: query.kind === 'idea' ? [{ ...DOCS.list.documents[0], ...idea }] : [], more: false }),
  [`${TEXTS}/${IDEA}`]: idea,
  [`POST ${TEXTS}/new`]: made,
}
/** What its text is while nobody wrote in it. */
const MADE = made.runs_made?.[0]?.run_id ?? ''
const asMade: Answers = { [`POST /api/levels/acme/changes/${MADE}/undo`]: {}, [`${TEXTS}/${ID}`]: { ...DOCS.document, id: ID, kind: 'design', status: 'active', latest: 1, draft: false } }
const fresh = (at = '', more: Answers = {}) => show(`/l/acme/designs/new${at}`, { ...ofDesign(), ...NEW, ...more })
const template = (page: ShownPage, name: string) => page.all('.template-card').find((one) => one.querySelector('b')?.textContent === name)?.querySelector('input') as HTMLElement
const isAt = (path: string) => vi.waitFor(async () => { await settled(); expect(window.location.pathname).toBe(path) }, { timeout: 5000 })

it('offers the five templates, and shows the sections, diagrams and checklist of the one picked', async () => {
  const page = await fresh()
  expect(lines(page, '.template-card b')).toEqual(['system', 'data pipeline', 'api', 'data model', 'decision record'])
  expect(page.the('.template-preview', 'Preview: system').textContent).toContain('Goals and non-goals')
  await change(template(page, 'data pipeline'))
  const said = page.the('.template-preview', 'Preview: data pipeline').textContent
  expect(said).toContain('Sources and targets')
  expect(said).toContain('data flow')
  expect(said).toContain('Credentials come from a vault entry')
  await page.press('Alt+K')
  expect(document.activeElement).toBe(template(page, 'data pipeline'))
})

it('makes one from a template and opens it; its Undo puts it in the trash', async () => {
  const page = await fresh('', asMade)
  expect(page.button('Create and open').getAttribute('aria-disabled')).toBe('true')
  await change(template(page, 'api'))
  await page.press('Alt+N')
  expect(document.activeElement?.closest('label')?.textContent).toContain('Title')
  await page.fill('Title', '  Orders extract ')
  await page.press('Ctrl+Enter')
  await isAt(`/l/acme/design/${ID}`)
  expect(page.of('/documents/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Orders extract', template: 'api' }])
  expect(page.text).toContain('Made “Orders extract”, an api design (docs.new).')
  expect(page.text).not.toContain('Open it') // it is open
  await page.press('Alt+Z')
  expect(page.of(`/changes/${MADE}/undo`, 'POST').map(({ body }) => body)).toEqual([{}])
})

it('starts from an idea: it is linked to it', async () => {
  const page = await fresh(`?from=${IDEA}`)
  expect(page.text).toContain('Read <b>less</b> · idea')
  expect(page.text).toContain('It gets the link derived_from to that one')
  await page.fill('Title', 'Orders extract')
  await page.press('Ctrl+Enter')
  await isAt(`/l/acme/design/${ID}`)
  expect(page.of('/documents/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Orders extract', template: 'system', derived_from: IDEA }])
})

it('starts from any document that the address names, also one in no list', async () => {
  const page = await fresh(`?from=${IDEA}`, { [TEXTS]: { documents: [], more: false } })
  expect(page.text).toContain('Read <b>less</b> · idea')
  await page.fill('Title', 'Orders extract')
  await page.press('Ctrl+Enter')
  await isAt(`/l/acme/design/${ID}`)
  expect(page.of('/documents/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Orders extract', template: 'system', derived_from: IDEA }])
})

it('says so when what it is to start from is not here, and goes on without it', async () => {
  const page = await fresh('?from=GONE', { [`${TEXTS}/GONE`]: refused(404, 'DOCUMENT_NOT_FOUND', 'there is no such document', 'See toft docs list.') })
  await page.fill('Title', 'Orders extract')
  expect(page.text).toContain('there is no such document')
  await page.press('Ctrl+Enter')
  expect(page.of('/documents/new', 'POST')).toEqual([])
  await page.fill('Start from', '')
  await page.press('Ctrl+Enter')
  await isAt(`/l/acme/design/${ID}`)
})

it('leads to the one that has the title already, and keeps what was typed', async () => {
  const page = await fresh('', {
    [`POST ${TEXTS}/new`]: Response.json(REALS.taken, { status: 409 }),
    [TEXTS]: ({ query }: Asked) => ({ documents: query.title ? [{ ...DOCS.list.documents[0], id: ID, title: 'ORDERS extract', kind: 'design' }] : [], more: false }),
  })
  await page.fill('Title', 'Orders extract')
  await page.press('Ctrl+Enter')
  expect(page.text).toContain('another document has that title already')
  expect(page.link('Open “ORDERS extract”').getAttribute('href')).toBe(`/l/acme/design/${ID}`)
  expect(page.the('.name-it input', '')).toMatchObject({ value: 'Orders extract' })
})

it('puts it in an initiative of the level that goes on, in the same change, which its Undo takes back', async () => {
  const page = await fresh('', { [NAMES]: REALS.initiatives, ...asMade })
  expect(choices(page, 'Initiative')).toEqual(['None', 'Audit · paused']) // not one that is done, nor personal's
  await page.fill('Title', 'Orders extract')
  await page.fill('Initiative', AUDIT ?? '')
  await page.press('Ctrl+Enter')
  await isAt(`/l/acme/design/${ID}`)
  expect(page.of('/documents/new', 'POST').map(({ body }) => body)).toEqual([{ title: 'Orders extract', template: 'system', initiative: AUDIT }])
  expect(page.of('/link', 'POST')).toEqual([])
  expect(page.text).toContain('Made “Orders extract”, a system design, in “Audit” (docs.new).')
  await page.press('Alt+Z')
  const [undone, ...more] = page.asked.filter(({ method, path }) => method === 'POST' && path.endsWith('/undo'))
  expect([undone?.path, more]).toEqual([`/api/levels/acme/changes/${MADE}/undo`, []])
})

it('makes no design when it could not be put in its initiative, and keeps what was typed', async () => {
  const page = await fresh('', { [NAMES]: REALS.initiatives, [`POST ${TEXTS}/new`]: refused(409, 'LEVEL_BUSY', 'the document could not be put in the initiative, so it is in the trash', 'Try again.') })
  await page.fill('Title', 'Orders extract')
  await page.fill('Initiative', AUDIT ?? '')
  await page.press('Ctrl+Enter')
  await later(300)
  expect(window.location.pathname).toBe('/l/acme/designs/new')
  expect(page.text).toContain('the document could not be put in the initiative, so it is in the trash')
  expect(page.the('.name-it input', '')).toMatchObject({ value: 'Orders extract' })
  expect(page.the('select[aria-label=Initiative]', '')).toMatchObject({ value: AUDIT })
})

it('offers personal’s initiatives in Personal, and no field where there is none', async () => {
  const personal = '/api/levels/personal'
  const own = { initiatives: [{ ...REALS.initiatives.initiatives[2], id: 'R', name: 'Learn Rust', level: 'personal' }] }
  const page = await show('/l/personal/designs/new', { [`${personal}/designs/templates`]: REALS.templates, [`${personal}/initiatives/names`]: own, [`${personal}/documents`]: { documents: [], more: false } })
  expect(choices(page, 'Initiative')).toEqual(['None', 'Learn Rust'])
  close()
  expect((await fresh('', { [NAMES]: { initiatives: [] } })).all('select[aria-label=Initiative]')).toEqual([])
})

it('makes one design of two presses, and takes nobody back who left while it was made', async () => {
  let answer: (it: object) => void = () => {}
  const page = await fresh('', { [`POST ${TEXTS}/new`]: () => new Promise((ok) => { answer = ok }) })
  await page.fill('Title', 'Orders extract')
  await page.press('Ctrl+Enter')
  await page.press('Ctrl+Enter')
  expect(page.of('/documents/new', 'POST').length).toBe(1)
  await page.click(page.the('.crumbs a', 'Design library'))
  await vi.dynamicImportSettled()
  answer(made)
  await settled()
  expect(window.location.pathname).toBe('/l/acme/designs')
  expect(page.text).toContain('Made “Orders extract”')
  await page.press('Alt+D')
  await isAt(`/l/acme/design/${ID}`)
})

it('makes none in an archived tenant, and says why', async () => {
  const levels = START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one))
  const page = await fresh('', { '/api/start': { ...START, levels } })
  await page.fill('Title', 'Orders extract')
  expect(page.button('Create and open').getAttribute('aria-disabled')).toBe('true')
  expect(page.the('.name-it', '').textContent).toMatch(/archived/)
})

// -- a design ----------------------------------------------------------------------------------

let its: Design
/** A server of one design, which it takes ticks, lines and a baseline of. */
function ofDesign(about: Partial<Design> = {}, document: Partial<Document> = {}): Answers {
  its = { ...REALS.design, ...about }
  const before: Design[] = []
  const now = (to: Partial<Design>) => {
    before.push(its)
    its = { ...its, ...to }
    its.ticked = its.checklist.filter((one) => one.ticked_at).length
    its.lines = its.checklist.length
    return { ...madeBy(`R${before.length}`, { operation: 'docs.checklist_tick' }), ticked: its.ticked, lines: its.lines }
  }
  let text: Document = { ...REALS.document, ...document }
  const said = () => ({ edit: text.edit, draft: text.draft, draft_at: null, latest: text.latest })
  const take = ({ text: typed }: { text?: string }) => {
    if (typed !== undefined && typed !== text.text) text = { ...text, text: typed, edit: text.edit + 1, draft: true }
  }
  return {
    [`${AT}/templates`]: REALS.templates,
    [`${AT}/${ID}`]: () => its,
    [`POST ${AT}/${ID}/tick`]: ({ body }: Asked) => {
      const { line, off } = body as { line: number; off: boolean }
      return now({ checklist: its.checklist.map((one) => (one.line === line ? { ...one, ticked_at: off ? null : '2026-12-22T15:00:00.000+00:00' } : one)) })
    },
    [`POST ${AT}/${ID}/lines/add`]: ({ body }: Asked) => {
      const { text, topic = 'This design' } = body as { text: string; topic?: string }
      return now({ checklist: [...its.checklist, { line: its.checklist.length + 1, topic, text, ticked_at: null, own: true }] })
    },
    [`POST ${AT}/${ID}/lines/remove`]: ({ body }: Asked) => now({ checklist: its.checklist.filter(({ line }) => line !== (body as { line: number }).line) }),
    [`POST ${AT}/${ID}/baseline`]: ({ body }: Asked) => {
      const { to_version = null } = body as { to_version?: number }
      return { ...now({ baseline: to_version, baseline_name: null, since: to_version && its.latest - to_version }), baseline: to_version }
    },
    ...Object.fromEntries([1, 2, 3, 4].map((run) => [`POST /api/levels/acme/changes/R${run}/undo`, () => { its = before[run - 1] as Design; return {} }])),
    [`${TEXTS}/words`]: DOCS.words,
    [`${TEXTS}/${ID}`]: ({ query }: Asked) => (query.unless_edit === String(text.edit) ? { ...text, text: null } : text),
    [`${TEXTS}/${ID}/versions`]: DOCS.versions,
    [`${TEXTS}/${ID}/diff`]: DOCS.diff,
    [`POST ${TEXTS}/${ID}/fields`]: ({ body }: Asked) => {
      const was = text.fields
      text = { ...text, fields: { ...was, ...(body as { fields: Record<string, string> }).fields } }
      return { ...DOCS.fielded, ...undoneBy(() => { text = { ...text, fields: was }; return {} }) }
    },
    [`POST ${TEXTS}/${ID}/draft`]: ({ body }: Asked) => { take(body as object); its = { ...its, draft: text.draft }; return { ...DOCS.drafted, ...said() } },
    [`POST ${TEXTS}/${ID}/save`]: ({ body }: Asked) => {
      take(body as object)
      const isNew = text.draft
      text = { ...text, latest: text.latest + (isNew ? 1 : 0), draft: false }
      its = { ...its, latest: text.latest, draft: false, since: its.baseline && text.latest - its.baseline }
      return { ...DOCS.saved, ...said(), version: text.latest, name: null, new: isNew }
    },
    [`POST /api/levels/acme/artifacts/${ID}/visit`]: {},
    [`/api/levels/acme/artifacts/${ID}`]: { ...artifactOf('linked'), artifact: { ...artifactOf('linked').artifact, id: ID, type: 'document' } },
  }
}
const editor = (page: ShownPage): EditorView => {
  const view = EditorView.findFromDOM(page.all('.editor')[0]?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  if (!view) throw new Error(`no editor: ${page.text}`)
  return view
}
async function design(answers: Answers = ofDesign(), id = ID): Promise<ShownPage> {
  const page = await show(`/l/acme/design/${encodeURIComponent(id)}`, answers)
  await vi.waitFor(async () => { await settled(); editor(page) }, { timeout: 5000 })
  return page
}
const posted = (page: ShownPage, what: string) => page.of(`${ID}/${what}`, 'POST').map(({ body }) => body)
const line = (page: ShownPage, text: string) => page.the('.checklist-line', text).querySelector('input') as HTMLInputElement

it('opens the design that was changed last', async () => {
  const page = await show('/l/acme/design', { ...ofDesign(), [AT]: REALS.list })
  await isAt(`/l/acme/design/${REALS.list.designs[0]?.id}`)
  expect(page.of('/designs')[0]?.query).toEqual({ limit: '1' })
  close()
  const none = await show('/l/acme/design', {})
  expect(none.text).toContain('No design to open yet')
  expect(none.the('h1', '').textContent).toBe('Design page')
})

it('shows its stage, its baseline, its sections and its checklist around the text', async () => {
  const page = await design()
  expect(page.the('.crumbs', '').textContent).toContain('Design library›data pipeline')
  expect(page.the('.design-stages [aria-current]', '').textContent).toContain('designed')
  expect(page.the('.design-base', '').textContent).toContain('baseline v2')
  expect(page.the('.design-base', '').textContent).toMatch(/agreed <with> the DBA, today \d\d:\d\d · 1 version since/)
  expect(page.the('.design-base', '').textContent).toContain('1 of /13 ticked')
  expect(page.button('Checklist').getAttribute('aria-current')).toBe('true')
  expect(lines(page, '.topic .row:first-child')).toEqual(['Security1 of 3', 'Failure handling0 of 3', 'Operability0 of 3', 'Data0 of 3', 'This design0 of 1'])
  expect(page.all('.topic b').length).toBe(5)
  expect(page.the('.design-section', 'Decision').textContent).toContain('empty')
  await page.press('Alt+B')
  expect(page.all('.checklist-line')).toEqual([])
})

it('ticks a line at once, records it as a change that can be undone, and says so when it is refused', async () => {
  const page = await design()
  await change(line(page, 'The source account'))
  await change(line(page, 'Credentials'))
  expect(posted(page, 'tick')).toEqual([{ line: 2, off: false }, { line: 1, off: true }])
  expect([line(page, 'The source account').checked, line(page, 'Credentials').checked]).toEqual([true, false])
  await page.press('Alt+Z')
  expect(line(page, 'Credentials').checked).toBe(true)
  page.answers[`POST ${AT}/${ID}/tick`] = Response.json(REALS.no_line, { status: 404 })
  await change(line(page, 'Runbook'))
  expect(page.text).toContain('that design\'s checklist has no line of that number')
  expect(line(page, 'Runbook').checked).toBe(false)
})

it('says so when the line it ticks was taken away meanwhile, shows it no more, and ticks no other', async () => {
  const page = await design()
  its = { ...its, checklist: its.checklist.map((one) => (one.own ? { ...one, line: one.line + 1, text: 'The budget is signed' } : one)) }
  const gone = 'that line was taken away from the design’s checklist'
  page.answers[`POST ${AT}/${ID}/tick`] = refused(404, 'LINE_NOT_FOUND', gone, 'See its lines.')
  const mine = REALS.design.checklist.find((one) => one.own)?.text ?? ''
  await change(line(page, mine))
  expect(page.text).toContain(gone)
  expect(page.text).not.toContain(`Ticked “${mine}”`)
  expect(page.all('.checklist-line').some((one) => one.textContent?.includes(mine))).toBe(false)
  expect(line(page, 'The budget is signed').checked).toBe(false)
})

it('shows a tick before its answer comes, and takes a second line’s meanwhile', async () => {
  const answers = ofDesign()
  const tick = answers[`POST ${AT}/${ID}/tick`] as (asked: Asked) => object
  const waiting: (() => void)[] = []
  answers[`POST ${AT}/${ID}/tick`] = (asked: Asked) => new Promise((ok) => { waiting.push(() => ok(tick(asked))) })
  const page = await design(answers)
  await change(line(page, 'The source account'))
  await change(line(page, 'Runbook'))
  expect([line(page, 'The source account').checked, line(page, 'Runbook').checked]).toEqual([true, true])
  expect(posted(page, 'tick').length).toBe(1) // one after the other
  waiting[0]?.()
  await settled()
  expect([line(page, 'The source account').checked, line(page, 'Runbook').checked]).toEqual([true, true])
  waiting[1]?.()
  await settled()
  expect(its.checklist.filter((one) => one.ticked_at).map((one) => one.line)).toEqual([1, 2, 7])
  expect([line(page, 'The source account').checked, line(page, 'Runbook').checked]).toEqual([true, true])
})

it('shows the last of two presses on one line while the first is on its way', async () => {
  const answers = ofDesign()
  const tick = answers[`POST ${AT}/${ID}/tick`] as (asked: Asked) => object
  const waiting: (() => void)[] = []
  answers[`POST ${AT}/${ID}/tick`] = (asked: Asked) => new Promise((ok) => { waiting.push(() => ok(tick(asked))) })
  const page = await design(answers)
  await change(line(page, 'The source account'))
  await change(line(page, 'The source account'))
  expect(line(page, 'The source account').checked).toBe(false)
  waiting[0]?.()
  await settled()
  expect(line(page, 'The source account').checked).toBe(false) // the server has it ticked, for now
  waiting[1]?.()
  await settled()
  expect(posted(page, 'tick')).toEqual([{ line: 2, off: false }, { line: 2, off: true }])
  expect(line(page, 'The source account').checked).toBe(false)
})

it('takes lines of its own, gives back the text of one that was refused, and takes them out again', async () => {
  const page = await design()
  await page.fill('Under', 'Data')
  await page.fill('Add a line for this design', 'Retention <agreed>')
  await page.press('Enter')
  expect(posted(page, 'lines/add')).toEqual([{ text: 'Retention <agreed>', topic: 'Data' }])
  expect(page.the('.topic', 'Schema change').textContent).toContain('Retention <agreed>')
  expect(page.the('.add-line input', '')).toMatchObject({ value: '' })
  expect(document.activeElement?.getAttribute('aria-label')).toBe('Add a line for this design')
  page.answers[`POST ${AT}/${ID}/lines/add`] = Response.json(REALS.secret, { status: 400 })
  await page.fill('Add a line for this design', 'password=x')
  await page.press('Enter')
  expect(page.text).toContain('looks like it holds a secret')
  expect(page.the('.add-line input', '')).toMatchObject({ value: 'password=x' })
  // only its own lines can go
  expect(page.all('.checklist-line button').length).toBe(2)
  await page.click(page.button('Remove The <b>DBA</b>'))
  expect(posted(page, 'lines/remove')).toEqual([{ line: 13 }])
  expect(document.activeElement?.getAttribute('aria-label')).toBe('Add a line for this design')
})

it('asks before any later stage while something is open still, names it, and leads to it', async () => {
  const page = await design()
  const stage = (name: string) => page.the('.design-stages button', name)
  await page.press('Alt+S')
  stage('validated').focus()
  await page.click(stage('validated'))
  const said = page.the('dialog', '').textContent
  expect(said).toContain('12 checklist lines are still open.')
  expect(said).toContain('“validated” usually means that the checklist is done.')
  expect(said).toContain('Checklist: “The source account is read-only”, “No connection strings or bound values in output”, “Rerunning a window gives the same table”, and 9 more')
  expect(said).not.toContain('Open questions')
  await later(600)
  await page.press('Alt+F') // the question's, not the page's
  expect(page.all('dialog')).toEqual([])
  expect(page.button('Checklist').getAttribute('aria-current')).toBe('true')
  expect(focused()).toContain('Checklist')
  expect(posted(page, 'fields')).toEqual([])
  await page.click(stage('validated'))
  await later(600)
  await page.press('Enter')
  expect(posted(page, 'fields')).toEqual([{ fields: { stage: 'validated' } }])
})

it('names the open questions first, and of a tick that was just made nothing', async () => {
  const questions = [{ line: 3, text: 'Which <b>schema</b>?' }]
  const page = await design(ofDesign({ questions }))
  await change(line(page, 'The source account'))
  await page.click(page.the('.design-stages button', 'reusable'))
  const said = page.the('dialog', '').textContent
  expect(said).toContain('1 open question and 11 checklist lines are still open.')
  expect(said).toContain('Open questions: “Which <b>schema</b>?”')
  expect(said).not.toContain('The source account')
})

it('asks nothing of a move back, of putting it away or of taking it out again', async () => {
  const page = await design()
  const press = async (name: string) => { await page.click(page.the('.design-stages button', name)); await later(1000) }
  for (const name of ['researching', 'archived', 'building']) await press(name)
  expect(page.all('dialog')).toEqual([])
  expect(posted(page, 'fields').map((body) => (body as { fields: { stage: string } }).fields.stage)).toEqual(['researching', 'archived', 'building'])
})

it('says once what is open: the notice of a move that was made anyway tells only of what is new', async () => {
  const answers = ofDesign()
  const open = { code: 'CHECKLIST_OPEN', message: '12 lines of its review checklist are open', hint: null }
  answers[`POST ${TEXTS}/${ID}/fields`] = { ...DOCS.fielded, warnings: [open, { code: 'SEARCH_BEHIND', message: 'the search is behind', hint: null }] }
  const page = await design(answers)
  await page.click(page.the('.design-stages button', 'reusable'))
  await later(600)
  await page.press('Enter')
  expect(page.the('.notice', '').textContent).toContain('the search is behind')
  expect(page.the('.notice', '').textContent).not.toContain('review checklist are open')
  // one that was asked nothing of hears all of it
  await page.click(page.the('.design-stages button', 'captured'))
  expect(page.the('.notice', '').textContent).toContain('review checklist are open')
})

/** One with every line of its checklist ticked. */
const done = () => {
  const checklist = REALS.design.checklist.map((one) => ({ ...one, ticked_at: one.ticked_at ?? '2026-12-22T14:00:00.000+00:00' }))
  return { checklist, ticked: checklist.length }
}
it('asks nothing of a design whose checklist is done', async () => {
  const page = await design(ofDesign(done()))
  await page.click(page.the('.design-stages button', 'reusable'))
  expect(page.all('dialog')).toEqual([])
  expect(posted(page, 'fields')).toEqual([{ fields: { stage: 'reusable' } }])
})

it('says which initiatives it belongs to, and puts it in one, in place of the one it was in', async () => {
  const at = '/api/levels/acme/initiatives'
  let its = [{ id: MOVED, name: MOVING, link_id: 'L' }]
  const found = { artifacts: [{ id: AUDIT, name: 'Audit', type: 'initiative', read_only: false }], more: false }
  const page = await design({
    ...ofDesign(), [`${at}/of/${ID}`]: () => ({ id: ID, initiatives: its }), '/api/levels/acme/artifacts': found,
    [`POST ${at}/${AUDIT}/link`]: () => { its = [{ id: AUDIT, name: 'Audit', link_id: 'M' }]; return { ...REAL.initiatives.linked, name: 'Audit' } },
  })
  const field = () => page.the('[role=group]', 'Initiative')
  expect(field().querySelector('a')?.getAttribute('href')).toBe(`/l/acme/initiatives/${MOVED}`)
  await page.press('Alt+N')
  await settled()
  const box = page.the('.picker input', '')
  await later(300)
  box.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', bubbles: true }))
  await settled()
  await page.press('Enter')
  expect(page.of(`${AUDIT}/link`, 'POST').map(({ body }) => body)).toEqual([{ things: [ID], instead: true }])
  expect(field().textContent).toContain('Audit')
  expect(field().textContent).not.toContain('billing')
  // the key is the menu's while that is open
  const copied = vi.fn(() => Promise.resolve())
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
  await page.press('Alt+U')
  expect(page.the('.menu button', 'Copy link')).toBeTruthy()
  await page.press('Alt+C')
  expect(copied).toHaveBeenCalledTimes(1)
  expect(page.all('.form-row')).toEqual([])
  vi.stubGlobal('navigator', window.navigator)
})

/** A design whose moves are answered as the test says so. */
async function moving(about: Partial<Design> = done()) {
  const answers = ofDesign(about, { fields: { stage: 'captured' } })
  const taken = answers[`POST ${TEXTS}/${ID}/fields`] as (asked: Asked) => object
  const going: ((refusal?: object) => Promise<void>)[] = []
  answers[`POST ${TEXTS}/${ID}/fields`] = (asked: Asked) => new Promise<object>((ok) => {
    going.push(async (refusal) => { ok(refusal ?? taken(asked)); await settled() })
  })
  const page = await design(answers)
  return {
    page, going,
    press: (name: string) => page.click(page.the('.design-stages button', name)),
    shows: () => page.all('.design-stages [aria-current]').map((one) => one.textContent?.replace(/✓|Enter.*/g, '').trim()),
    asked: () => posted(page, 'fields').map((body) => (body as { fields: { stage: string } }).fields.stage),
  }
}

it('takes a stage that is pressed while another is on its way, after that one', async () => {
  const { page, going, press, shows, asked } = await moving()
  await press('researching')
  expect(shows()).toEqual(['researching']) // at once, as a tick does
  expect(page.all('.design-stages [aria-disabled]')).toEqual([])
  await press('designed')
  expect([asked(), shows()]).toEqual([['researching'], ['designed']])
  await going[0]?.()
  expect([asked(), shows()]).toEqual([['researching', 'designed'], ['designed']])
  await going[1]?.()
  expect(shows()).toEqual(['designed'])
  expect(page.the('.notice', '').textContent).toContain('stage designed (docs.set_fields)')
  await page.press('Alt+Z') // takes back the second alone
  expect(shows()).toEqual(['researching'])
})

it('goes back to the stage it had when that is pressed at once, and moves once for two presses on one', async () => {
  const { going, press, shows, asked } = await moving()
  await press('researching')
  await press('researching')
  await press('captured')
  await going[0]?.()
  await going[1]?.()
  expect([asked(), shows()]).toEqual([['researching', 'captured'], ['captured']])
})

it('asks for the open lines by the stage that was pressed last', async () => {
  const { page, press, asked } = await moving({})
  await press('researching')
  await press('validated')
  expect(page.the('dialog', '').textContent).toContain('“validated” usually means')
  await press('captured') // the one it has
  expect([page.all('dialog'), asked()]).toEqual([[], []])
})

it('shows the stage it has when a move is refused, and why', async () => {
  const { page, going, press, shows } = await moving()
  await press('researching')
  await going[0]?.(refused(409, 'LEVEL_BUSY', 'something else writes in acme', 'Try again.'))
  expect(shows()).toEqual(['captured'])
  expect(page.the('.notice', '').textContent).toContain('something else writes in acme')
})

it('makes another change of the document after a move that is on its way, and lets no stage be pressed meanwhile', async () => {
  const { page, going, press, asked } = await moving()
  page.answers[`POST ${TEXTS}/${ID}/archive`] = {}
  await press('researching')
  await page.press('Alt+U')
  await page.click(page.button('Archive'))
  expect(page.of(`${ID}/archive`, 'POST')).toEqual([])
  expect(page.the('.design-stages button', 'designed').textContent).toContain('A change of it is being made')
  await press('designed')
  await going[0]?.()
  expect([page.of(`${ID}/archive`, 'POST').length, asked()]).toEqual([1, ['researching']])
})

it('compares the baseline with the version that was made just now', async () => {
  const page = await design()
  await type(page, ' More.')
  await later(1000 * DOCS.words.settings.version_after_s - 500) // in one step: 240 small ones take as long as a test may
  expect(posted(page, 'save')).toEqual([])
  for (let i = 0; i < 4 && !posted(page, 'save').length; i += 1) await later(250)
  expect(posted(page, 'save').length).toBe(1)
  expect(bar(page)).toContain('2 versions since') // at once, and not when the page asks again
  await page.press('Alt+W')
  expect(page.of('/diff').at(-1)?.query).toMatchObject({ a: '2', b: '4' })
})

it('has one baseline: another version takes it over, it can be taken off, and what came since is a diff', async () => {
  const page = await design()
  await page.press('Alt+W')
  expect(page.of('/diff')[0]?.query).toMatchObject({ a: '2', b: '3' })
  expect(page.the('dialog', 'The baseline, version 2 → version 3').textContent).not.toContain('Bring back')
  await page.press('Escape')
  await page.press('Alt+S')
  expect(page.all('.version .pill').length).toBe(1)
  await page.click(page.button('Mark as baseline: version 3'))
  expect(posted(page, 'baseline')).toEqual([{ to_version: 3 }])
  expect(page.all('.version .pill')[0]?.closest('.version')?.textContent).toContain('v3')
  expect(page.the('.design-base', '').textContent).toContain('the last version')
  await page.press('Alt+Z')
  await settled()
  expect(page.the('.version', 'Take it off').textContent).toContain('v2')
  await later(1000)
  await page.click(page.button('Take it off: version 2'))
  expect(posted(page, 'baseline').at(-1)).toEqual({ clear: true })
  expect(page.text).toContain('No baseline yet')
  await later(1000)
  await page.click(page.button('Mark version'))
  expect(posted(page, 'baseline').at(-1)).toEqual({ to_version: 3 })
})

async function type(page: ShownPage, text: string): Promise<void> {
  const { state } = editor(page)
  editor(page).dispatch({ changes: { from: state.doc.length, insert: text }, userEvent: 'input.type' })
  await settled()
}
const bar = (page: ShownPage) => page.the('.design-base', '').textContent?.replace(/\s+/g, ' ')

it.each([['just now', 0], ['a while ago, and is a draft', 2500]])('marks what was typed %s too: it is a version first', async (_, ms) => {
  const page = await design(ofDesign({ baseline: null, since: null }))
  const { latest } = REALS.document
  expect(bar(page)).toContain(`Mark version ${latest}`)
  await type(page, ' More.')
  if (ms) await later(ms)
  expect(bar(page)).toContain(`Mark version ${latest + 1}`) // the one that is made of it
  await page.press('Alt+W')
  expect((posted(page, 'save').at(-1) as { text: string }).text).toMatch(/ More\.$/)
  expect(posted(page, 'baseline')).toEqual([{ to_version: latest + 1 }])
  expect(page.the('.notice', '').textContent).toContain(`Version ${latest + 1} is the baseline`)
  expect(bar(page)).toContain('the last version')
})

it('keeps the focus in its place when the key that had it goes with what it did', async () => {
  const page = await design(ofDesign({ baseline: null, since: null, latest: 4 }))
  page.button('Mark version 4').focus()
  await page.click(page.button('Mark version 4'))
  expect(focused()).toContain('See what changed')
  await page.press('Alt+Z')
  await settled()
  expect(focused()).toContain('Mark version 4')
})

it('marks nothing when what was typed can’t be kept', async () => {
  const page = await design({ ...ofDesign({ baseline: null, since: null }), [`POST ${TEXTS}/${ID}/draft`]: refused(500, 'DISK_FULL', 'the disk is full', 'Make room.') })
  await type(page, ' More.')
  await page.press('Alt+W')
  expect(posted(page, 'baseline')).toEqual([])
  expect(page.text).toContain('the disk is full')
  expect(bar(page)).toContain('No baseline yet')
})

it('never says that nothing changed since while something has', async () => {
  const { latest } = REALS.document
  const page = await design(ofDesign({ baseline: latest, since: 0 }))
  expect(bar(page)).toContain('the last version')
  expect(page.button('See what changed').querySelector('.tip')?.textContent).toContain('nothing changed since')
  await type(page, ' More.')
  for (const ms of [0, 2500]) { // typed, then a draft
    if (ms) await later(ms)
    expect(bar(page)).toContain('changed since, in no version yet')
    expect(bar(page)).not.toContain('the last version')
    expect(page.button('See what changed').querySelector('.tip')?.textContent).toMatch(/no version yet.*Save version/)
  }
  await later(61_000)
  expect(bar(page)).toContain('1 version since')
  expect(page.button('See what changed').getAttribute('aria-disabled')).not.toBe('true')
})

it('says what the server says of a draft that is no part of the version marked', async () => {
  const answers = ofDesign()
  const mark = answers[`POST ${AT}/${ID}/baseline`] as (asked: Asked) => object
  const page = await design({ ...answers, [`POST ${AT}/${ID}/baseline`]: (asked: Asked) => ({ ...mark(asked), note: 'its draft is no part of that version' }) })
  await page.press('Alt+S')
  await type(page, ' More.')
  await page.click(page.button('Mark as baseline: version 3'))
  expect(posted(page, 'draft').length).toBe(1) // so that the server knows of it
  expect(posted(page, 'baseline')).toEqual([{ to_version: 3 }])
  expect(page.the('.notice', '').textContent).toContain('Its draft is no part of that version')
})

it('keeps a text its design no longer takes as a new design, with its template, its ticks and its lines', async () => {
  const two = { ...REALS.design.checklist[0], topic: 'Security' } as Design['checklist'][number]
  const checklist = [{ ...two, text: 'One', ticked_at: '2026-12-22T15:00:00.000+00:00' }, { ...two, line: 2, text: 'Two', ticked_at: null }, { ...two, line: 90, topic: 'This design', text: 'Ask Ana', own: true, ticked_at: null }]
  const page = await design({
    ...ofDesign({ template: 'api', baseline: 2, checklist }),
    [`POST ${TEXTS}/${ID}/draft`]: refused(409, 'DOCUMENT_TRASHED', 'that document is in the trash', 'Restore it first.'),
    [`POST ${TEXTS}/new`]: { ...DOCS.made, id: ID },
  })
  await type(page, ' More.')
  await later(2500)
  await page.press('Alt+N')
  expect(page.of('/new', 'POST').map(({ body }) => body)).toEqual([{
    title: expect.stringMatching(/\(kept /), kind: 'design', text: expect.stringMatching(/ More\.$/),
    template: 'api', checklist: '## Security\n- [x] One\n- [ ] Two\n## This design\n- [ ] Ask Ana\n',
  }])
  expect(page.the('.notice', '').textContent).toMatch(/template, its ticks and its own lines came along.*baseline did not/)
})

it('leads from a section to its place in the text, and says which are written', async () => {
  const text = `${REALS.document.text ?? ''}`.replace('## Decision', '## Decision\n\nRead by SCN.').replace('## Diagrams', '## Drawings')
  const page = await design(ofDesign({}, { text }))
  const state = (name: string) => page.all('.design-section').find((one) => one.textContent?.includes(name))?.textContent
  expect(state('Decision')).toContain('written')
  expect(state('Options')).toContain('empty')
  expect(state('Diagrams')).toContain('not in the text')
  const ticked = page.all('.design-section').filter((one) => one.querySelector('.icon')).map((one) => one.className)
  expect([new Set(ticked), page.all('.design-section.is-written').length]).toEqual([new Set(['design-section is-written']), ticked.length])
  await page.click(page.the('.design-section button', 'Decision'))
  const { doc, selection } = editor(page).state
  expect(doc.lineAt(selection.main.head).text).toBe('## Decision')
})

it('shows personal’s read-only in a tenant: nothing of it can be changed', async () => {
  const id = REALS.of_personal.id
  const page = await design({
    ...ofDesign(), [`${AT}/${encodeURIComponent(id)}`]: REALS.of_personal, [`${TEXTS}/${encodeURIComponent(id)}/versions`]: DOCS.versions,
    [`${TEXTS}/${encodeURIComponent(id)}`]: { ...REALS.document, id, title: REALS.of_personal.title, level: 'personal', read_only: true },
  }, id)
  expect(page.text).toContain('Personal · read-only in acme.')
  expect(page.link('Open in Personal').getAttribute('href')).toBe(`/l/personal/design/${id.replace('personal:', '')}`)
  expect(page.all('.checklist-line').length).toBe(12)
  expect(page.all<HTMLInputElement>('.checklist-line input').every((box) => box.disabled)).toBe(true)
  expect(page.all('.add-line, .checklist-line button')).toEqual([])
  expect(page.the('[role=group]', 'Initiative').querySelectorAll('button').length).toBe(0)
  expect(page.all('.design-stages button').every((one) => one.getAttribute('aria-disabled') === 'true')).toBe(true)
  await page.press('Alt+W') // marks a version of one's own
  await page.press('Alt+S')
  expect(page.all('.version-mark button')).toEqual([])
  expect(page.asked.filter(({ method, path }) => method === 'POST' && !path.endsWith('/visit'))).toEqual([])
})

it('can only be read in the trash, and its key brings it back', async () => {
  const page = await design({ ...ofDesign({}, { status: 'trashed', restore_by: '2027-01-21' }), [`POST ${TEXTS}/${ID}/restore`]: {} })
  expect(page.all<HTMLInputElement>('.checklist-line input').every((box) => box.disabled)).toBe(true)
  await page.press('Alt+W')
  expect(page.of('/restore', 'POST').length).toBe(1)
  expect(page.of('/diff')).toEqual([])
})

it('looks at the baseline again when another version is kept, and no more once it is no design', async () => {
  let text: Document = REALS.document
  const page = await design({ ...ofDesign(), [`${TEXTS}/${ID}`]: () => text })
  its = { ...its, latest: 4, since: 2 }
  text = { ...text, latest: 4 }
  await later(5100)
  expect(page.the('.design-base', '').textContent).toContain('2 versions since')
  const asked = page.of(`/designs/${ID}`).length
  text = { ...text, kind: 'note', fields: {} }
  await later(5100)
  expect(page.all('.design-base, .design-sections, .checklist-line')).toEqual([])
  expect(page.button('Outline').getAttribute('aria-current')).toBe('true') // it is long, as a design is
  await later(25_000)
  expect(page.of(`/designs/${ID}`).length).toBe(asked)
})

it('asks nothing about a design of a note, and leads from it to a new design', async () => {
  const page = await show(`/l/acme/documents/${ID}`, { ...ofDesign(), [`${TEXTS}/${ID}`]: { ...REALS.document, kind: 'note', fields: {} } })
  await later(25_000)
  expect(page.of(`/designs/${ID}`)).toEqual([])
  expect(page.text).toContain('Knowledge base')
  expect(page.all('.design-base, .design-sections, .design-stages')).toEqual([])
  await page.press('Alt+U')
  expect(page.link('Make a design of it…').getAttribute('href')).toBe(`/l/acme/designs/new?from=${ID}`)
})

it('asks for nothing after the page was left', async () => {
  const page = await design()
  await page.click(page.the('.crumbs a', 'Design library'))
  await vi.dynamicImportSettled()
  await settled()
  const asked = page.of(`/designs/${ID}`).length
  await later(60_000)
  expect(page.of(`/designs/${ID}`).length).toBe(asked)
  expect(focused()).toBeNull()
})

// -- the parts ---------------------------------------------------------------------------------

it('tells a section that says more than its template from one that does not', () => {
  const sections = [{ title: 'Context' }, { title: 'Options' }, { title: 'Decision' }, { title: 'Diagrams' }]
  const begun = '## Context\n\n## Options\n\n| A | B |\n\n## Decision\n\n## Diagrams\n\n### Context\n\n```mermaid\nflowchart LR\n```\n'
  expect(statesOf(begun, sections, begun)).toEqual(['empty', 'empty', 'empty', 'empty'])
  const text = '## Context\r\n\r\n### Now\r\n\r\nSlow.\r\n\r\n## Options\r\n\r\n|  A | B |\r\n\r\n## Diagrams\r\n\r\n```mermaid\r\nerDiagram\r\n## Decision\r\n```\r\n'
  expect(statesOf(text, sections, begun)).toEqual(['written', 'empty', 'gone', 'written'])
})

it('reads a text of very many headings once, not once for each', () => {
  const many = Array.from({ length: 60_000 }, (_, i) => `${'#'.repeat(3 + i % 3)} ${i}`).join('\n')
  const text = `# All\n\n## Options\n\nOne.\n\n## Context\n${many}\n\n## Context\n\n# Decision\n`
  const began = performance.now()
  expect(statesOf(text, [{ title: 'Context' }, { title: 'Options' }, { title: 'Decision' }, { title: 'All' }], '')).toEqual(['written', 'written', 'empty', 'written'])
  expect(performance.now() - began).toBeLessThan(1500) // it took 5.7 s when each looked for its end by itself
})
