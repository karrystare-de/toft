// Who types on without waiting for the cursor, or without seeing that their field is gone, goes nowhere:
// on the pages where that is. The rule itself is in letters.test.ts.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { isTextAwaited, isTyped } from '../src/letters'
import { openAt, openedAt } from '../src/screens/documents/fresh'
import { going } from '../src/shell/going'
import { SAMPLES } from './addresses'
import { initiativeOf, REAL } from './answers'
import { type Answers, later, open, refused, settled, type ShownPage, undoneBy } from './page'
import { leave } from './states'

afterEach(leave)
const AT = '/api/levels/acme'
const DOC = REAL.documents.document.id
const at = () => location.pathname
/** Type `text`, a letter each 110 ms, wherever the focus is. */
async function type(page: ShownPage, text: string): Promise<void> {
  for (const one of text) {
    await page.press(one.toUpperCase())
    await later(110)
  }
}
/** `great` is G R, and `going to Gdansk` ended on Tools. */
const WORDS = 'great going to gdansk'
/** An answer that comes when the test says so. */
function late(answer: unknown) {
  let give: () => void = () => {}
  const until = new Promise<void>((ok) => { give = ok })
  return { answer: () => until.then(() => answer), come: async () => { give(); await settled() } }
}
const inText = (box = '.editor') => vi.waitFor(async () => { await settled(); expect(document.activeElement?.matches(box)).toBe(true) }, { timeout: 5000 })
/** Words that are typed now are no jump, and G and Q are one once the reader does something on purpose. */
async function goesNowhere(page: ShownPage, where = at()): Promise<void> {
  await type(page, WORDS)
  expect([at(), going.value]).toEqual([where, null])
}
async function thenGoes(page: ShownPage): Promise<void> {
  await page.press('Escape')
  await page.press('G')
  await page.press('Q')
  expect(at()).toBe('/l/acme/scratch')
}

describe('a text that is on its way', () => {
  const aDocument = SAMPLES['documents/:id']?.answers ?? {}
  it('a new document: until the cursor is in it', async () => {
    const one = late(REAL.documents.document)
    const page = await open('/l/acme/knowledge', { ...SAMPLES.knowledge?.answers, ...aDocument, [`${AT}/documents/${DOC}`]: one.answer, [`POST ${AT}/documents/new`]: () => ({ ...REAL.documents.made, id: DOC, ...undoneBy() }) })
    await page.press('Alt+N')
    await page.fill('Title', 'Trip')
    await page.press('Ctrl+Enter')
    await goesNowhere(page, `/l/acme/documents/${DOC}`)
    await one.come()
    await inText()
  })
  it('a new design: from the press that makes it, and not once it was not made', async () => {
    const answers = { ...SAMPLES['designs/new']?.answers, ...SAMPLES['design/:id']?.answers }
    const id = SAMPLES['design/:id']?.at.split('/')[1] ?? ''
    const [made, no] = [late({ ...REAL.documents.made, id }), late(refused(409, 'LEVEL_BUSY', 'something else writes', 'Try again.'))]
    const page = await open('/l/acme/designs/new', { ...answers, [`POST ${AT}/documents/new`]: no.answer })
    await page.fill('Title', 'Orders extract')
    page.button('Create and open').focus() // and not in the title any more, which would take the letters
    await page.press('Ctrl+Enter')
    await goesNowhere(page, '/l/acme/designs/new')
    await no.come()
    await later(1001)
    expect(isTyped()).toBe(false)
    page.answers[`POST ${AT}/documents/new`] = made.answer
    await page.press('Ctrl+Enter')
    await goesNowhere(page, '/l/acme/designs/new')
    await made.come()
    await goesNowhere(page, `/l/acme/design/${id}`)
    await inText()
  })
  it('today’s log, from the press that starts it', async () => {
    const daily = SAMPLES.daily?.answers ?? {}
    const { before, offered, started, log } = REAL.daily
    const start = late(started)
    const page = await open('/l/acme/daily', { ...daily, [`${AT}/daily/today`]: before, [`POST ${AT}/daily/start`]: start.answer, [`${AT}/documents/${offered.id}`]: log })
    const button = page.button('Start today’s log')
    button.focus()
    await page.click(button)
    await goesNowhere(page)
    page.answers[`${AT}/daily/today`] = page.answers[`${AT}/daily/${offered.day}`] = offered
    await start.come()
    await inText()
  })
  it('Alt+E on the way to a document takes the cursor into its text, and F2 does not', async () => {
    for (const [keys, isIn] of [['Alt+E', true], ['F2', false]] as const) {
      const one = late(REAL.documents.document)
      const page = await open(`/l/acme/documents/${DOC}`, { ...aDocument, [`${AT}/documents/${DOC}`]: one.answer })
      await page.press(keys)
      await goesNowhere(page)
      await one.come()
      await vi.waitFor(async () => { await settled(); expect(page.all('.editor-foot')).toHaveLength(1) }, { timeout: 5000 })
      expect(document.activeElement?.className === 'editor', keys).toBe(isIn)
      leave()
    }
  })
  it('a section of another document, which a [[link#section]] names', () => {
    openAt('ID', 'Plan')
    expect([isTyped(), isTextAwaited('intoText'), openedAt('ID')]).toEqual([true, true, 'Plan'])
  })
  it('F6 on the way to a query takes it into the SQL', async () => {
    const one = late(REAL.queries.typed.query)
    const page = await open('/l/acme/queries/orders', { [`${AT}/query/orders`]: one.answer })
    await page.press('F6')
    await goesNowhere(page)
    await one.come()
    await inText('.sql')
  })
  it('a new initiative: until the cursor is where its first task is typed', async () => {
    const its = initiativeOf('moving')
    const one = late({ ...its, tasks: [] })
    const page = await open('/l/acme/initiatives', {
      ...SAMPLES.initiatives?.answers, [`${AT}/initiatives/${its.id}`]: one.answer, [`${AT}/commands/work.initiative_create`]: REAL.initiatives.form.create,
      [`POST ${AT}/commands/work.initiative_create/start`]: { problems: [], asks: [], started: 'S' },
      [`${AT}/started/S`]: { operation: 'work.initiative_create', ended: true, run_id: 'RUN', status: 'success', report: { id: its.id, name: 'x' }, errors: [], warnings: [] },
    })
    await page.press('Alt+N')
    await page.fill('name', 'x')
    await page.press('Ctrl+Enter')
    await later(1000)
    await goesNowhere(page, `/l/acme/initiatives/${its.id}`)
    await one.come()
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Add a task to it')
  })
})

describe('a field that is gone', () => {
  it('as the task is archived elsewhere while its next subtask is typed', async () => {
    const page = await open('/l/acme/tasks/W', SAMPLES['tasks/:id']?.answers)
    await page.fill('Add a subtask', 'ask about ')
    const was = page.answers[`${AT}/tasks/W`] as object
    page.answers[`${AT}/tasks/W`] = { ...was, archived: true }
    await type(page, 'the')
    await later(10_000)
    expect(page.all('input[aria-label="Add a subtask"]')).toEqual([])
    await later(5000)
    await goesNowhere(page)
    await thenGoes(page)
  })
  it.each(['the button that opens it', 'nothing'])('as a new task was made, when %s had the focus before', async (had) => {
    const FIELD = { flag: '', required: true, default: null, help: '', choices: [], secret: false, confirm: false, asked: true, names: false, names_need: [], names_typed: false, kind: 'text' }
    const made = { operation: 'work.create', ended: true, run_id: 'R', status: 'success', errors: [], warnings: [], report: { title: 'Trip', due: null }, ...undoneBy() }
    const one = late(made)
    const page = await open('/l/acme/tasks', {
      ...SAMPLES.tasks?.answers, [`POST ${AT}/commands/work.create/start`]: { problems: [], asks: [], started: 'S1' }, [`${AT}/started/S1`]: one.answer,
      [`${AT}/commands/work.create`]: { name: 'work.create', usage: '', help: 'Make a task.', about: '', tier: 'S1', does: 'changes', in: 'main', dry_run: false, fields: [{ ...FIELD, name: 'title' }] },
    })
    if (had === 'nothing') (document.activeElement as HTMLElement | null)?.blur()
    else page.button('New task…').focus()
    await page.press('Alt+N')
    await vi.waitFor(async () => { await settled(); expect(page.all('dialog .param')).toHaveLength(1) })
    await page.fill('title', 'Trip')
    await page.press('Ctrl+Enter')
    await later(3000)
    await one.come()
    await vi.waitFor(async () => { await settled(); expect(page.all('dialog')).toEqual([]) })
    await later(600)
    await goesNowhere(page)
    await thenGoes(page)
  })
  it.each([
    ['a letter before its form closes', { from: 8, insert: 'A' }, 'A'],
    ['an input method before its form closes', 'compositionstart', ''],
    ['Backspace before its form closes', { from: 7, to: 8 }, ''],
    ['a paste over all of it before its form closes', { from: 0, to: 8, insert: 'SELECT 2' }, 'SELECT 2'],
    ['a letter after it', null, ''],
  ])('as a new query was saved, and the SQL is typed on: %s', async (_, change, next) => {
    const saved = late({ ...REAL.queries.saved, name: 'trip', rev: 1, ...undoneBy() })
    const page = await open('/l/acme/queries', { ...SAMPLES.queries?.answers, [`POST ${AT}/query/trip/save`]: saved.answer })
    await page.press('Alt+N')
    const box = () => page.all('dialog .sql')[0]?.shadowRoot?.querySelector<HTMLElement>('.cm-content') ?? undefined
    await vi.waitFor(async () => { await settled(); expect(box()).toBeTruthy() }, { timeout: 5000 })
    await page.fill('Name', 'trip')
    box()?.focus()
    EditorView.findFromDOM(box() as HTMLElement)?.dispatch({ changes: { from: 0, insert: 'SELECT 1' }, userEvent: 'input.type' })
    await settled()
    await page.press('Ctrl+S', box())
    // the window hears of what is in a shadow root as of its host, which happy-dom does not do
    if (typeof change === 'string') page.all('dialog .sql')[0]?.dispatchEvent(new CompositionEvent(change, { bubbles: true }))
    else if (change) EditorView.findFromDOM(box() as HTMLElement)?.dispatch({ changes: change, userEvent: 'input.type' })
    await later(3000)
    await saved.come()
    if (change) { // it is the next one's
      await vi.waitFor(async () => { await settled(); expect(page.the('.notice', '').textContent).toContain('Saved trip as rev 1') })
      expect([at(), page.all<HTMLInputElement>('dialog input')[0]?.value, page.all('dialog').length]).toEqual(['/l/acme/queries', '', 1])
      expect(page.the('.notice', '').textContent).toContain('Open it')
      expect([EditorView.findFromDOM(box() as HTMLElement)?.state.doc.toString(), document.activeElement?.className]).toEqual([next, 'sql'])
      return
    }
    await vi.waitFor(async () => { await settled(); expect(page.all('dialog')).toEqual([]) })
    await goesNowhere(page, at())
    await thenGoes(page)
  })
  it('as a tag was put on, and the next one is typed', async () => {
    const page = await open('/l/acme/tasks/W', { ...SAMPLES['tasks/:id']?.answers, [`POST ${AT}/artifacts/W/tag`]: () => undoneBy() })
    await page.press('Alt+G')
    await page.fill('A tag; it may be nested: orders/daily', 'red')
    await page.press('Enter')
    await later(800)
    await goesNowhere(page)
    expect(page.of('/tag', 'POST')).toHaveLength(1)
    await thenGoes(page)
  })
})

it('who picked a page in Ctrl+K goes on from there at once', async () => {
  const page = await open('/l/acme/runs')
  await page.press('Ctrl+K')
  const field = document.activeElement as HTMLInputElement
  field.value = 'artifacts'
  field.dispatchEvent(new Event('input', { bubbles: true }))
  await later(300)
  await page.press('S')
  await page.press('Enter')
  await page.press('G')
  await page.press('Q')
  expect(at()).toBe('/l/acme/scratch')
})
it('G is heard on a row that the arrows walked to, and Space and Enter there end the wait and do their own', async () => {
  const page = await open('/l/acme/tasks?show=list', SAMPLES.tasks?.answers as Answers)
  await page.press('Alt+Q')
  await type(page, 'or')
  await later(1000)
  await page.press('ArrowDown')
  const row = document.activeElement as HTMLElement
  expect(row.closest('[data-row]')).toBeTruthy()
  const box = row.closest('[data-row]')?.querySelector<HTMLInputElement>('input[type=checkbox]')
  const was = box?.checked
  await page.press('G')
  expect(going.value).toBe('')
  row.dispatchEvent(new KeyboardEvent('keydown', { key: ' ', code: 'Space', bubbles: true, cancelable: true }))
  await settled()
  expect([going.value, box?.checked]).toEqual([null, !was])
  await page.press('G')
  const enter = new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true })
  row.dispatchEvent(enter)
  await settled()
  expect([going.value, enter.defaultPrevented]).toEqual([null, false]) // the link opens it
  await page.press('G')
  await page.press('Q')
  expect(at()).toBe('/l/acme/scratch')
})
