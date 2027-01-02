// What a notice says while another level, or Global, is open: whose it is, what kind of thing happened and whether
// something is left to do. What a level calls its things is said in that level alone, and so is why something in it
// was not done, as the server's words may say a name too (`on` in notices.ts).
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { forgetGiven } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import { REAL, setOf, taskOf, VAULT } from './answers'
import { type Answers, type Asked, carrying, close, hand, later, open, refused, settled, type ShownPage, undoneBy } from './page'

afterEach(() => {
  held.come = [] // an answer that one test held is none of the next one's
  forgetKeepers()
  forgetGiven()
  close()
  vi.unstubAllGlobals()
})
const AT = '/api/levels/acme'
const ELSEWHERE = [['another level', 'Alt+3'], ['Global', 'Alt+0']] as const
const plain = (one: Element | null | undefined) => (one?.textContent ?? '').replace(/\s+/g, ' ').trim()
/** What the notice says, without its buttons. */
const said = (page: ShownPage) => page.all('.notice-said').map(plain).join()
/** That, its buttons, and what is read out of it. */
const all = (page: ShownPage) => page.all('.notice, [aria-live] span').map(plain).join(' ')

/** The button in `box` that says `name` first. */
function buttonIn(page: ShownPage, box: string, name: string): HTMLElement {
  const found = [...page.the(box, '').querySelectorAll('button')].find((one) => plain(one).startsWith(name))
  if (!found) throw new Error(`no ${name} in ${page.the(box, '').textContent}`)
  return found
}

/** An answer that comes when its test says so. */
const held: { come: (() => void)[] } = { come: [] }
const later_ = (answer: unknown) => () => new Promise((come) => { held.come.push(() => come(answer)) })
async function comes(): Promise<void> {
  for (const one of held.come.splice(0)) one()
  await later(50)
}

// -- the places, one of each kind ------------------------------------------------------------------

const TASK = { ...taskOf('waiting'), title: 'Call the bank', description: 'Ask Ana.' }
const TASKS = `${AT}/tasks`
const onTask = (more: Answers) => open(`/l/acme/tasks/${TASK.id}`, { [`${TASKS}/${TASK.id}`]: TASK, [`${AT}/artifacts/words`]: REAL.words, ...more })
const NOT_DONE = refused(409, 'TASK_CHANGED', 'the task “Call the bank” is another one by now', 'Look at “Call the bank” again.')
const SET = `POST ${TASKS}/status`
const same = { ...setOf('done'), changed: 0, unchanged: 1, tasks: [], undo: null, runs_made: [], warnings: [] }
const toDone = (page: ShownPage) => page.click(buttonIn(page, '.part[aria-label=Status]', 'Done'))

const ORDERS = { ...REAL.lakes.table['sales.orders'], level: 'acme' }
const TABLE = `${AT}/lakes/table/sales.orders`
const onTable = (more: Answers, query = '') => open(`/l/acme/lakes/sales.orders${query}`, {
  [TABLE]: ORDERS, [`${TABLE}/history`]: REAL.lakes.history, [`${TABLE}/links`]: REAL.lakes.links, [`${AT}/lakes/last`]: REAL.lakes.last, ...more,
})

const TESTED = `${AT}/started/S1`
const onVault = (more: Answers) => open('/l/acme/vault', {
  [`${AT}/vault`]: { profiles: VAULT.profiles }, [`${AT}/vault/forms`]: VAULT.forms, [`POST ${AT}/commands/vault.test/start`]: { problems: [], asks: [], started: 'S1' }, ...more,
})
const test = (name: string) => (page: ShownPage) => page.click(buttonIn(page, `[data-row="${VAULT.profiles.find((one) => one.name === name)?.id}"]`, 'Test'))

const onLibrary = (more: Answers) => open('/l/acme/library', {
  [`${AT}/library`]: REAL.library.list, [`POST ${AT}/library/plan`]: ({ body }: Asked) => ({
    files: (body as { files: { name: string }[] }).files.map(({ name }) => ({ title: name, free: null, there: null, same_size: false, asks: false, refused: null, title_refused: null, takes_over: null })), most: 1e10, asks_above: 1e9,
  }), ...more,
})

const typed = { of: REAL.queries.query.orders.query.id, edit: 3, sql: 'SELECT mine', typed_at: '2026-12-22T15:00:00Z' }
const onQuery = (more: Answers = {}) => {
  let now = { ...REAL.queries.typed.none.typed, ...typed }
  held.come.push(() => { now = { ...now, sql: 'SELECT theirs', edit: 7 } })
  return open('/l/acme/queries/orders', {
    [`${AT}/query/orders`]: () => ({ ...REAL.queries.query.orders, typed: now }), [`${AT}/queries/${typed.of}/typed`]: () => ({ typed: now }), [`POST ${AT}/queries/binds`]: { binds: [] }, ...more,
  })
}

interface Place {
  what: string
  shows: () => Promise<ShownPage>
  /** What its reader does, which the answer that is held comes to. */
  does: (page: ShownPage) => Promise<unknown>
  /** What it says in its own level, in parts. */
  own: string[]
  /** All that it says in another one. */
  away: string
  /** What it must not say there. */
  names: string[]
  /** It comes only once its page was left. */
  isLate?: boolean
}
const PLACES: Place[] = [
  {
    what: 'why a change was refused', shows: () => onTask({ [SET]: later_(NOT_DONE) }), does: toDone,
    own: ['the task “Call the bank” is another one by now', 'Look at “Call the bank” again.'],
    away: 'In acme: something was not done. A page of acme says why here.', names: ['bank'],
  },
  {
    what: 'a change of which nobody knows what came', does: toDone,
    shows: () => onTask({ [SET]: later_(refused(500, 'ANSWER_UNKNOWN', 'nobody can tell what came of “Call the bank”', 'Look at it.')) }),
    own: ['nobody can tell what came of “Call the bank”'], away: 'In acme: something may be done or not. A page of acme says why here.', names: ['bank'],
  },
  {
    what: 'a change that changed nothing, and has a warning', does: toDone,
    shows: () => onTask({ [SET]: later_({ ...same, warnings: [{ code: 'TASK_ODD', message: '“Call the bank” repeats', hint: 'Look at “Call the bank”.' }] }) }),
    own: ['Nothing changed: it was so already.', '“Call the bank” repeats'], away: 'Nothing changed: it was so already. A page of acme says more here.', names: ['bank'],
  },
  {
    what: 'a change that left some as they were, and made no run', shows: () => onTask({ [SET]: later_({ ...same, left: 1 }) }), does: toDone,
    own: ['Nothing changed.'], away: 'In acme: not all of it was done. A page of acme says why here.', names: [],
  },
  {
    what: 'several files that were not added', shows: () => onLibrary({ [`POST ${AT}/library/send`]: later_(refused(409, 'FILE_CHANGED', 'another “budget.csv” was there', 'Look at “budget.csv”.')) }),
    async does(page) {
      hand('drop', page.the('h1', 'Library'), carrying(['budget.csv', 'budget.txt'].map((name) => new File([name], name))))
      await later(500)
      await page.press('Ctrl+Enter')
      await later(100)
      await comes() // the first of them: the other is sent after it
    },
    own: ['another “budget.csv” was there'], away: 'In acme: not all of it was done. A page of acme says why here.', names: ['budget'],
  },
  {
    what: 'a text whose page was left before it was refused', isLate: true,
    shows: () => onTask({ [`POST ${TASKS}/${TASK.id}/update`]: later_(refused(503, 'LEVEL_BUSY', 'something else writes “Call the bank”', 'Try “Call the bank” again.')) }),
    async does(page) { await page.press('Alt+E'); await page.fill('Description', 'Ask Bo.'); await page.press('Ctrl+Enter') },
    own: ['something else writes “Call the bank”'], away: 'In acme: what you sent was not done. A page of acme says why here.', names: ['bank', 'Bo'],
  },
  {
    what: 'a text that was changed elsewhere', shows: onQuery, does: async () => { await comes(); await later(10_000) },
    own: ['orders was typed on elsewhere, and that text shows now', 'Undo has back'],
    away: 'In acme: what was open there was changed elsewhere. Undo has back what was here, for as long as this shows.', names: ['orders'],
  },
  {
    what: 'rows that were left', shows: () => onTable({ [`POST ${TABLE}/rows`]: { problems: [], asks: [], started: 'C' }, [`${AT}/cursors/C`]: { ...REAL.queries.rows.opened, idle_s: 480 }, [`POST ${AT}/cursors/C/end`]: {} }, '?tab=rows'),
    async does(page) { await page.press('Ctrl+Enter'); await later(100) }, isLate: true,
    own: [], away: 'In acme: you left the rows of a table, so their cursor was closed.', names: ['orders'],
  },
  {
    what: 'what was changed last, which could not be told', shows: () => onTask({ [`${AT}/changes`]: later_(refused(503, 'LEVEL_BUSY', '“Call the bank” is being written', 'Look at “Call the bank”.')) }), does: (page) => page.press('Ctrl+Z'),
    own: ["Nothing was undone: toft can't tell now what was changed last.", '“Call the bank” is being written'], away: 'In acme: nothing was undone. A page of acme says why here.', names: ['bank'],
  },
  {
    what: 'a line that was not added',
    shows: () => onTask({ [`POST ${TASKS}/add`]: later_(refused(503, 'LEVEL_BUSY', 'something else writes “Ask Ana” now', 'Try “Ask Ana” again.')) }),
    does: async (page) => { await page.fill('Add a subtask', 'Ask Ana'); await page.press('Enter') },
    own: ['“Ask Ana” was not added: something else writes “Ask Ana” now', 'Try “Ask Ana” again.'],
    away: 'In acme: what you sent was not done. A page of acme says why here.', names: ['Ana'],
  },
  {
    what: 'a name that was copied', shows: () => { copies(); return onTable({}) }, does: async (page) => { await page.click(page.button('Copy name')); await comes() },
    own: ['Copied sales.orders.'], away: 'In acme: the name of a table was copied.', names: ['orders'],
  },
  {
    what: 'what was typed for a task that is gone, and was copied',
    async shows() {
      copies()
      const page = await onTask({ [`${TASKS}/${TASK.id}`]: refused(404, 'TASK_NOT_FOUND', 'there is no such task', 'Look at the tasks.') })
      page.drafts.other({ description: 'Ask Ana twice' }, `work.update:${TASK.id}`)
      await later(11_000) // it is asked for now and then
      return page
    },
    does: async (page) => { await page.click(page.button('Copy what you typed')); await comes() },
    own: ['Copied what you typed for the description of this task.'], away: 'In acme: what was typed was copied.', names: ['this task'],
  },
  {
    what: 'a test that failed', shows: () => onVault({ [TESTED]: later_(REAL.vault.tested['lost-file']) }), does: test('lost-file'),
    own: ['lost-file failed its test (FILE_NOT_FOUND): the database file of profile', 'toft vault edit lost-file'],
    away: 'In acme: the test of a profile failed. A page of acme says why here.', names: ['lost-file', 'database file'],
  },
  {
    what: 'a test that went well', shows: () => onVault({ [TESTED]: later_(REAL.vault.tested.tills) }), does: test('tills'),
    own: ['tills is good: it opened and answered'], away: 'In acme: the test of a profile went well.', names: ['tills'],
  },
]
let copied: string[] = []
/** A clipboard, which takes a text when the test says so. */
function copies(): void {
  copied = []
  vi.stubGlobal('navigator', Object.create(window.navigator, { clipboard: { value: { writeText: (text: string) => new Promise<void>((done) => { held.come.push(() => { copied.push(text); done() }) }) } } }))
}

describe.each(PLACES)('a notice of $what', ({ shows, does, own, away, names, isLate }) => {
  const namesNothing = (page: ShownPage) => {
    expect(said(page)).toBe(away)
    for (const name of names) expect(all(page)).not.toContain(name)
  }
  if (!isLate) it('says all of it in its own level', async () => {
    const page = await shows()
    await does(page)
    await comes()
    for (const part of own) expect(said(page)).toContain(part)
  })
  if (!isLate) it.each(ELSEWHERE)('names nothing in %s, and all of it again where it was made', async (_, keys) => {
    const page = await shows()
    await does(page)
    await comes()
    await page.press(keys)
    namesNothing(page)
    await page.press('Alt+2')
    for (const part of own) expect(said(page)).toContain(part)
  })
  it.each(ELSEWHERE)('names nothing when %s was open before it came', async (_, keys) => {
    const page = await shows()
    await does(page)
    await page.press(keys)
    await comes()
    namesNothing(page)
    await page.press('Alt+2')
    for (const part of own) expect(said(page)).toContain(part)
  })
})

// -- what can be pressed in it ------------------------------------------------------------------
describe.each(ELSEWHERE)('pressed in a notice while %s is open', (_, keys) => {
  it('what it offers goes to its own level', async () => {
    const page = await onVault({ [TESTED]: later_(REAL.vault.tested['lost-file']) })
    await test('lost-file')(page)
    await comes()
    await page.press(keys)
    await page.click(buttonIn(page, '.notice', 'Open the run'))
    expect(window.location.pathname).toBe(`/l/acme/runs/${REAL.vault.tested['lost-file'].run_id}`)
  })
  it('its Undo takes back what was changed in its own level', async () => {
    const undone = vi.fn(() => ({}))
    const page = await onTask({ [SET]: later_({ ...setOf('done'), ...undoneBy(undone) }) })
    await toDone(page)
    await comes()
    await page.press(keys)
    expect(all(page)).not.toContain('bank')
    await page.click(buttonIn(page, '.notice', 'Undo'))
    expect(undone).toHaveBeenCalledOnce()
    expect(page.asked.filter(({ path }) => path.endsWith('/undo')).map(({ path }) => path.startsWith(`${AT}/changes/`))).toEqual([true])
    expect([said(page).includes('Undone in acme'), all(page).includes('bank')]).toEqual([true, false])
  })
})

// -- what the shell says above every page -------------------------------------------------------
describe('what was typed and is not kept, above the page of', () => {
  const BUSY = refused(503, 'LEVEL_BUSY', 'something else writes “orders”', 'Close “orders” there.')
  const sql = (page: ShownPage) => vi.waitFor(async () => {
    await settled()
    const found = EditorView.findFromDOM(page.the('.sql', '').shadowRoot?.querySelector('.cm-content') as HTMLElement)
    if (!found) throw new Error('no editor')
    return found
  }, { timeout: 5000 })
  /** Its page is left before it is kept, for that of the level that `keys` open. */
  async function typedAndLeft(keys: string): Promise<ShownPage> {
    const page = await onQuery({ [`POST ${AT}/queries/${typed.of}/draft`]: BUSY })
    const editor = await sql(page)
    editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: 'SELECT 1 FROM orders' }, userEvent: 'input.type' })
    await later(2000)
    await page.press(keys)
    return page
  }
  const above = (page: ShownPage) => page.all('.not-answered').map(plain).join()

  it('its own level, says of what it was and why', async () => {
    const page = await typedAndLeft('Alt+2')
    for (const part of ['what you typed for orders is not kept: something else writes “orders”', 'Close “orders” there.', 'What you typed for orders is on this page only.']) expect(above(page)).toContain(part)
  })
  it.each(ELSEWHERE)('%s, names nothing, and can still be copied and let go', async (_, keys) => {
    copies()
    const page = await typedAndLeft(keys)
    for (const part of ['In acme: what was typed is not kept.', 'A page of acme says why here.', 'What you typed in acme is on this page only.']) expect(above(page)).toContain(part)
    expect(above(page)).not.toContain('orders')
    await page.click(buttonIn(page, '.not-answered', 'Copy it'))
    await comes()
    expect(copied).toEqual(['SELECT 1 FROM orders'])
    expect(said(page)).toBe('In acme: what was typed was copied.')
    await page.click(buttonIn(page, '.not-answered', 'Let it go'))
    expect([above(page), all(page).includes('orders')]).toEqual(['', false])
    await page.press('Alt+Z')
    expect(above(page)).toContain('What you typed in acme is on this page only.')
    await page.press('Alt+2') // its own page, where it was left
    expect([above(page), (await sql(page)).state.doc.toString()]).toEqual(['', 'SELECT 1 FROM orders'])
  })
})
