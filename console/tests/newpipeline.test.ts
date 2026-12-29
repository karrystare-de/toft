// New pipeline, the form on screen 22 (ticket 141): what is known of its answers as they are typed,
// what is wrong at its field, and one notebook made of them, which is said with an Undo.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { copyText } from '../src/copy'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, open, refused, type ShownPage, START, undoneBy } from './page'
import type { DraftServer } from './typing'

vi.mock('../src/copy', () => ({ copyText: vi.fn(() => Promise.resolve()) }))
afterEach(() => { close(); vi.mocked(copyText).mockClear() })
const AT = '/api/levels/acme'
const LOOKS = REAL.pipelines.new
const NAMES: Record<string, string[]> = { query: ['orders', 'orders_by_day', 'personal:orders'], profile: ['erp'], scope: ['raw'], file: ['2026/', 'rates.csv', 'notes.txt'], table: ['sales.by_region', 'sales.orders'] }
/** What the server knows of what was asked: the file's or the query's answers, and nothing before. */
const known = ({ query }: Asked) => {
  if (query.whole && !query.name) return LOOKS.missing
  if (query.file) return LOOKS.file
  return query.query ? { ...LOOKS.query, follows: `sales.${query.name ?? 'orders'}` } : LOOKS.nothing
}
/** How making it ended, with a run that `back` takes back. */
const made = (back?: () => unknown) => ({ ...REAL.pipelines.made, ...undoneBy(back, { operation: 'pipeline.new' }) })
/** The same when it made none. */
const none = (code: string, message: string, hint: string) => ({ ...REAL.pipelines.taken, errors: [{ code, message, hint, field: null }] })
const answers = (more: Answers = {}): Answers => ({
  [`${AT}/pipelines`]: { pipelines: [], more: 0 }, [`${AT}/pipelines/new`]: known,
  [`${AT}/commands/pipeline.new/names`]: ({ query }: Asked) => ({ names: (NAMES[query.field ?? ''] ?? []).filter((one) => one.startsWith(query.typed ?? '')), more: false }),
  [`POST ${AT}/pipelines/new`]: { started: 'NEW' }, [`${AT}/started/NEW`]: made(),
  ...more,
})
async function show(more: Answers = {}, drafts?: DraftServer): Promise<ShownPage> {
  const page = await open('/l/acme/pipelines', answers(more), {}, drafts)
  await page.press('Alt+N')
  await later(500) // its first look, and no yes for half a second
  return page
}
const field = (page: ShownPage, param: string) => page.all<HTMLInputElement>(`dialog input[data-param=${param}]`)[0] as HTMLInputElement
async function type(page: ShownPage, param: string, text: string): Promise<void> {
  const input = field(page, param)
  input.focus()
  input.value = text
  input.dispatchEvent(new Event('input', { bubbles: true }))
  await later(500)
}
async function fill(page: ShownPage): Promise<void> {
  await type(page, 'name', 'orders_month')
  await type(page, 'query', 'orders')
  await type(page, 'profile', 'erp')
}
const said = (page: ShownPage, param: string) => (page.all(`#${CSS.escape(field(page, param).getAttribute('aria-describedby') ?? '')}`)[0]?.textContent ?? '').replace(/\s+/g, ' ').trim()
const box = (page: ShownPage) => page.the('dialog', '').textContent?.replace(/\s+/g, ' ') ?? ''
const sent = (page: ShownPage) => page.of('/pipelines/new', 'POST').map(({ body }) => {
  const { draft, once, ...given } = body as Record<string, unknown>
  expect([!!draft, !!once]).toEqual([true, true])
  return given
})
const keys = (page: ShownPage) => page.of('/pipelines/new', 'POST').map(({ body }) => (body as { once: string }).once)
const sentDraft = (page: ShownPage) => (page.of('/pipelines/new', 'POST').at(-1)?.body as { draft: Parameters<DraftServer['saved']>[1] }).draft
const looked = (page: ShownPage) => page.of('/pipelines/new').at(-1)?.query
const noticed = (page: ShownPage) => page.all('.notice').map((one) => one.textContent).join()
const archived = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }

describe('the form', () => {
  it('opens on its name, says what it makes, and asks for nothing that is not there yet as wrong', async () => {
    const page = await show()
    expect(focused()).toBeNull()
    expect(document.activeElement).toBe(field(page, 'name'))
    expect(box(page)).toContain('toft makes a notebook with these steps in it. It saves no pipeline and runs nothing')
    expect(page.all('dialog .error')).toEqual([])
    expect(page.all('dialog code').at(-1)?.textContent).toBe(LOOKS.nothing.command)
    expect(page.all('dialog input').map((one) => [one.getAttribute('autocomplete'), one.getAttribute('form')])).toEqual(Array.from({ length: 4 }, () => ['one-time-code', 'nowhere']))
  })
  it('offers none of Personal’s in a tenant, which would be refused', async () => {
    const page = await show()
    expect([...field(page, 'query').list?.options ?? []].map((one) => one.value)).toEqual(['orders', 'orders_by_day'])
  })
  it('asks for no names of the pipeline’s own name, which is a new one', async () => {
    const page = await show()
    await type(page, 'name', 'orders_month')
    expect(page.of('/names').map(({ query }) => query.field)).not.toContain('name')
  })
  it('offers what there is, and says what is known of each answer', async () => {
    const page = await show()
    await fill(page)
    const listed = [...field(page, 'query').list?.options ?? []].map((one) => one.value)
    expect(listed).toEqual(['orders', 'orders_by_day'])
    expect(said(page, 'name')).toBe('Free. Its notebook will be notebooks/orders_month.ipynb.')
    expect(said(page, 'query')).toBe('The orders of each <b>day</b>.')
    expect(said(page, 'profile')).toBe('sqlite, prod')
    expect(page.the('dialog [role=status]', 'prod').textContent).toContain('opens a prod session for it. Its dry run reads prod too.')
    expect(said(page, 'table')).toContain('New: its first run makes it')
    expect(looked(page)).toEqual({ name: 'orders_month', query: 'orders', profile: 'erp', reads: 'query' })
  })
  it('has the table follow the name until it is changed, and again when it is emptied and the name changes', async () => {
    const page = await show()
    await fill(page)
    expect(field(page, 'table').value).toBe('sales.orders_month')
    await type(page, 'name', 'orders_year')
    expect(field(page, 'table').value).toBe('sales.orders_year')
    await type(page, 'table', 'sales.mine')
    await type(page, 'name', 'orders_day')
    expect(field(page, 'table').value).toBe('sales.mine')
    await type(page, 'table', '')
    expect(field(page, 'table').value).toBe('') // who empties it to type another is not typed over
    await type(page, 'name', 'orders_days')
    expect(field(page, 'table').value).toBe('sales.orders_days')
  })
  it('says of a table that is there how many rows it has and who writes it, which is no mistake', async () => {
    const page = await show()
    await page.press('Alt+F')
    await type(page, 'scope', 'raw')
    expect(page.all('.new-pipeline-files button').map((one) => one.textContent?.replace('Enter', '').trim())).toEqual(['rates.csv', 'notes.txt'])
    await type(page, 'file', '2026/rates.csv')
    await type(page, 'table', 'sales.by_region')
    expect(said(page, 'file')).toBe('It is there: 5 B.')
    expect(said(page, 'table')).toBe('sales.by_region is there already: 2 rows, written by by_region. The notebook adds rows to it: change mode in its cell if you want another way.')
    expect(page.all('dialog .error')).toEqual([])
    expect(looked(page)).toMatchObject({ reads: 'file', scope: 'raw', file: '2026/rates.csv' })
  })
  it('keeps the answers of one source for who goes back to it, and sends those of one alone', async () => {
    const page = await show()
    await fill(page)
    await page.press('Alt+F')
    expect(document.activeElement).toBe(field(page, 'scope'))
    await later(500)
    expect(looked(page)).toEqual({ name: 'orders_month', reads: 'file' })
    await page.press('Alt+S')
    expect([field(page, 'query').value, field(page, 'profile').value]).toEqual(['orders', 'erp'])
  })
  it('says that there is no query and no profile yet', async () => {
    const page = await show({ [`${AT}/commands/pipeline.new/names`]: { names: [], more: false } })
    expect(box(page)).toContain('acme has no saved query and no profile yet. Save one on the Queries screen, or take a file.')
  })
  it('tells the binds of a query', async () => {
    const page = await show({ [`${AT}/pipelines/new`]: { ...LOOKS.query, binds: ['since', 'low'] } })
    await fill(page)
    expect(box(page)).toContain('It asks for since, low: give the values in the notebook’s source cell.')
  })
  it('says what is wrong at its field, with a button for each name that would do', async () => {
    const page = await show({ [`${AT}/pipelines/new`]: ({ query }: Asked) => (query.name === 'nightly' ? LOOKS.wrong : known({ query } as Asked)) })
    await page.press('Alt+F')
    await type(page, 'scope', 'raw')
    await type(page, 'file', 'rates.csv')
    await type(page, 'name', 'nightly')
    expect(field(page, 'name').getAttribute('aria-invalid')).toBe('true')
    expect(said(page, 'name')).toContain('PIPELINE_EXISTS')
    expect(said(page, 'file')).toContain('no such file or folder')
    expect(said(page, 'table')).toContain('LAKE_NOT_FOUND')
    await page.click(page.the('dialog button', 'Use nightly_2'))
    expect(field(page, 'name').value).toBe('nightly_2')
    expect(said(page, 'name')).not.toContain('PIPELINE_EXISTS') // it was said of the other name
    await later(500)
    expect(page.all('dialog .error')).toEqual([])
  })
  it('says nothing of an answer that changed since it was looked at', async () => {
    const page = await show()
    await fill(page)
    const input = field(page, 'name')
    input.value = 'orders'
    input.dispatchEvent(new Event('input', { bubbles: true }))
    await later(50)
    expect(said(page, 'name')).toBe('The pipeline and its notebook are both called so.')
  })
  it('copies the command that does the same, of what is typed now', async () => {
    const page = await show()
    await fill(page)
    await page.press('Alt+G')
    expect(vi.mocked(copyText).mock.calls[0]?.[0]).toBe(LOOKS.query.command)
  })
})

describe('making it', () => {
  it('sends the answers once, with the table that follows, and goes to the notebook', async () => {
    const page = await show()
    await fill(page)
    await later(2500)
    expect(page.drafts.texts('pipeline.new')).toMatchObject({ name: 'orders_month' })
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Enter')
    await later(100)
    expect(sent(page)).toEqual([{ name: 'orders_month', query: 'orders', profile: 'erp', table: 'sales.orders_month' }])
    expect(location.pathname).toBe('/l/acme/notebooks')
    expect(noticed(page)).toContain('Made notebooks/orders_month.ipynb. No pipeline is saved, and nothing ran.')
    expect(page.drafts.texts('pipeline.new')).toBeNull()
  })
  it('sends the table that was typed, and not the one that follows the name', async () => {
    const page = await show()
    await type(page, 'table', 'sales.by_region')
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(500)
    expect(sent(page)).toEqual([{ name: 'orders_month', query: 'orders', profile: 'erp', table: 'sales.by_region' }])
  })
  it('sends a file with its scope, and nothing that was typed for a query', async () => {
    const page = await show()
    await fill(page)
    await page.press('Alt+F')
    await type(page, 'scope', 'raw')
    await type(page, 'file', '2026/rates.csv')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(sent(page)).toEqual([{ name: 'orders_month', scope: 'raw', file: '2026/rates.csv', table: LOOKS.file.follows ?? 'sales.by_region' }])
  })
  it('sends each answer as the command shows it: without the blanks around it', async () => {
    const page = await show()
    await type(page, 'name', ' orders_month ')
    await type(page, 'query', 'orders ')
    await type(page, 'profile', ' erp')
    await type(page, 'table', 'sales.blank_one ')
    expect(field(page, 'table').value).toBe('sales.blank_one ') // while it is written in, as any field
    await page.press('Ctrl+Enter')
    await later(500)
    expect(sent(page)).toEqual([{ name: 'orders_month', query: 'orders', profile: 'erp', table: 'sales.blank_one' }])
    expect(looked(page)).toMatchObject({ name: 'orders_month', query: 'orders', profile: 'erp', table: 'sales.blank_one' }) // what the command is of
  })
  it('needs a table when nothing but blanks stands there', async () => {
    const page = await show()
    await fill(page)
    await type(page, 'table', '  ')
    await page.press('Ctrl+Enter')
    await later(400)
    expect([sent(page), said(page, 'table').includes('it needs a table to write to')]).toEqual([[], true])
  })
  it('makes nothing while an answer is missing or wrong, and goes to the first of them', async () => {
    const page = await show()
    await page.press('Ctrl+Enter')
    await later(400)
    expect(sent(page)).toEqual([])
    expect(['name', 'query', 'table'].map((param) => said(page, param).includes('VALUE_REQUIRED'))).toEqual([true, true, true])
    expect(document.activeElement).toBe(field(page, 'name'))
    await fill(page)
    await type(page, 'table', '')
    await page.press('Ctrl+Enter')
    await later(400)
    expect(sent(page)).toEqual([])
    expect(said(page, 'table')).toContain('it needs a table to write to')
    await page.click(page.the('dialog button', 'Use sales.orders_month'))
    await later(500)
    await page.press('Ctrl+Enter')
    await later(100)
    expect(sent(page)).toHaveLength(1)
  })
  it('says why it was refused meanwhile, and keeps what was typed', async () => {
    let taken = false
    const page = await show({
      [`${AT}/pipelines/new`]: (asked: Asked) => (taken ? { ...LOOKS.query, problems: [{ ...LOOKS.wrong.problems[0], code: 'FILE_EXISTS' }] } : known(asked)),
      [`${AT}/started/NEW`]: () => { taken = true; return REAL.pipelines.taken },
    })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(200)
    expect(said(page, 'name')).toContain('FILE_EXISTS')
    expect(field(page, 'name').value).toBe('orders_month')
    expect(location.pathname).toBe('/l/acme/pipelines')
    await later(2500)
    expect(page.drafts.texts('pipeline.new')).toMatchObject({ name: 'orders_month' })
    taken = false
    page.answers[`${AT}/started/NEW`] = made()
    await page.press('Ctrl+Enter')
    await later(500)
    expect(new Set(keys(page)).size).toBe(2) // that one ended: this is another
  })
  it('asks again with the same key when its answer was lost, and goes on to what that made', async () => {
    let lost = 1
    const page = await show({ [`POST ${AT}/pipelines/new`]: () => {
      if ((lost -= 1) >= 0) throw new TypeError('Failed to fetch')
      return { started: 'NEW' }
    } })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(2000)
    expect(location.pathname).toBe('/l/acme/notebooks')
    expect([keys(page).length, new Set(keys(page)).size]).toEqual([2, 1])
    expect(noticed(page)).toContain('Undo')
  })
  it('finds it too when it is pressed again, and does not say that its own name is taken', async () => {
    let [isAway, isMade] = [true, false]
    const page = await show({
      [`${AT}/pipelines/new`]: (asked: Asked) => (isMade ? { ...LOOKS.query, problems: [{ ...LOOKS.wrong.problems[0], code: 'FILE_EXISTS' }] } : known(asked)),
      [`POST ${AT}/pipelines/new`]: () => { if (isAway) throw new TypeError('Failed to fetch'); return { started: 'NEW' } },
    })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(6000)
    expect(page.the('dialog > .error', '').textContent).toContain('the connection broke before the console said what came of this')
    ;[isAway, isMade] = [false, true]
    await page.press('Ctrl+Enter')
    await later(500)
    expect(location.pathname).toBe('/l/acme/notebooks')
    expect(new Set(keys(page)).size).toBe(1)
  })
  it('is another request after one that ended without a notebook, whatever ended it', async () => {
    const page = await show({ [`${AT}/started/NEW`]: none('CATALOG_BUSY', 'something else writes in storage.sqlite', 'Try again.') })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('dialog > .error', '').textContent).toContain('something else writes')
    page.answers[`${AT}/started/NEW`] = made()
    await page.press('Ctrl+Enter')
    await later(500)
    expect(new Set(keys(page)).size).toBe(2)
    expect(location.pathname).toBe('/l/acme/notebooks')
  })
  it('is another request after one that the console did not start, and looks at the answers again before', async () => {
    const page = await show({ [`POST ${AT}/pipelines/new`]: refused(409, 'TOO_MANY_STARTED', '20 calls started here still run', 'Start it again when one has ended.') })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(500)
    page.answers[`POST ${AT}/pipelines/new`] = { started: 'NEW' }
    const before = page.of('/pipelines/new').length
    await page.press('Ctrl+Enter')
    await later(500)
    expect(new Set(keys(page)).size).toBe(2)
    expect(page.of('/pipelines/new').length).toBeGreaterThan(before)
    expect(location.pathname).toBe('/l/acme/notebooks')
  })
  it('asks once alone when the console answers, whatever it says', async () => {
    let asked = 0 // and no more than some, or this test would not end either
    const page = await show({ [`POST ${AT}/pipelines/new`]: () => { if ((asked += 1) > 5) throw new Error('asked without end'); return {} } })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(asked).toBe(1)
    expect(page.the('dialog > .error', '').textContent).not.toBe('')
  })
  it('is another request once an answer is changed', async () => {
    const page = await show({ [`POST ${AT}/pipelines/new`]: () => { throw new TypeError('Failed to fetch') } })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(6000)
    page.answers[`POST ${AT}/pipelines/new`] = { started: 'NEW' }
    await type(page, 'name', 'orders_week')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(new Set(keys(page)).size).toBe(2)
    expect(sent(page).at(-1)).toMatchObject({ name: 'orders_week', table: 'sales.orders_week' })
  })
  it('goes on when the connection drops while it is made', async () => {
    let lost = 1
    const page = await show({ [`${AT}/started/NEW`]: () => { if ((lost -= 1) >= 0) throw new TypeError('Failed to fetch'); return made() } })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('dialog > .error', '').textContent).toContain('the console does not answer')
    await later(6000)
    expect(location.pathname).toBe('/l/acme/notebooks')
  })
  it('leaves its reader where they are when they went on before it was made', async () => {
    let end: (said: unknown) => void = () => undefined
    const page = await show({ [`${AT}/started/NEW`]: () => new Promise((done) => { end = done }) })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(300)
    await page.press('Escape')
    end(made())
    await later(500)
    expect(location.pathname).toBe('/l/acme/pipelines')
    expect(noticed(page)).toContain('Made notebooks/orders_month.ipynb')
    await page.click(page.the('.notice button', 'Open it'))
    expect(location.pathname).toBe('/l/acme/notebooks')
  })
  it('tells its reader that none was made when they went on before that was known', async () => {
    let end: (said: unknown) => void = () => undefined
    const page = await show({ [`${AT}/started/NEW`]: () => new Promise((done) => { end = done }) })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(300)
    await page.press('Escape')
    end(none('DISK_FULL', 'the disk is full', 'Make room.'))
    await later(500)
    expect(noticed(page)).toContain('No notebook was made: the disk is full')
  })
  it('tells them that one may be made when no answer came at all', async () => {
    const page = await show({ [`POST ${AT}/pipelines/new`]: () => { throw new TypeError('Failed to fetch') } })
    await fill(page)
    await page.press('Ctrl+Enter')
    await page.press('Escape')
    await later(6000)
    expect(noticed(page)).toContain('The notebook may be made or not: the connection broke before the console said what came of this')
  })
  it('knows by its draft that one was made whose answer was lost, and goes on to it', async () => {
    let lose = () => undefined as unknown
    const page = await show({ [`${AT}/started/NEW`]: () => lose() })
    await fill(page)
    await later(2500)
    expect(page.drafts.texts('pipeline.new')).toMatchObject({ name: 'orders_month' })
    // the console was started again meanwhile, and knows none of its calls
    lose = () => { page.drafts.saved('pipeline.new', sentDraft(page)); return refused(404, 'STARTED_NOT_FOUND', 'the console knows no such call', 'Look in Runs.') }
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(location.pathname).toBe('/l/acme/notebooks')
    expect(noticed(page)).toContain('Made notebooks/orders_month.ipynb.')
  })
  it('makes none when its answer was lost before it came to anything, and says so', async () => {
    const page = await show({ [`POST ${AT}/pipelines/new`]: () => { throw new TypeError('Failed to fetch') } })
    await fill(page)
    await later(2500)
    await page.press('Ctrl+Enter')
    await later(6000)
    expect(location.pathname).toBe('/l/acme/pipelines')
    expect(page.the('dialog > .error', '').textContent).toContain('the connection broke before the console said what came of this')
    expect(field(page, 'name').value).toBe('orders_month')
  })
  it('says what is wrong with none of the fields under them', async () => {
    const page = await show({ [`${AT}/started/NEW`]: none('STORAGE_FULL', 'the disk is full', 'Make room.') })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(500)
    expect(page.the('dialog > .error', '').textContent).toContain('the disk is full')
    page.answers[`POST ${AT}/pipelines/new`] = refused(409, 'TOO_MANY_STARTED', '8 calls started here still run', 'Start it again when one has ended.')
    await page.press('Ctrl+Enter')
    await later(500)
    expect(page.the('dialog > .error', '').textContent).toContain('8 calls started here still run')
  })
})

describe('what was typed', () => {
  it('stays with Esc, and the page says so and has it again', async () => {
    const page = await show()
    await type(page, 'name', 'orders_month')
    await page.press('Escape')
    expect(page.all('dialog')).toEqual([])
    expect(page.the('.draft-line', '').textContent).toMatch(/What you typed for a new pipeline is not saved: “orders_month”.*“New pipeline” has it/)
    await later(2500)
    close()
    const again = await show({}, page.drafts)
    expect(field(again, 'name').value).toBe('orders_month')
  })
  it('of a file opens on the file’s fields', async () => {
    const page = await show()
    await page.press('Alt+F')
    await type(page, 'scope', 'raw')
    await page.press('Escape')
    await page.press('Alt+N')
    expect(field(page, 'scope').value).toBe('raw')
  })
  it('is there again with Undo, which takes the notebook back', async () => {
    const page = await show()
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(500)
    await page.press('Ctrl+Z')
    await later(500)
    expect(location.pathname).toBe('/l/acme/pipelines')
    expect(field(page, 'name').value).toBe('orders_month')
    expect([field(page, 'query').value, field(page, 'profile').value]).toEqual(['orders', 'erp'])
  })
})

describe('its notebook in JupyterLab', () => {
  const BOOK = 'orders_month.ipynb'
  /** JupyterLab of acme, with its notebook open there. */
  async function inLab(unsaved: string[] = [], more: Answers = {}) {
    const { running } = REAL.notebooks
    const page = await show({ [`${AT}/notebooks`]: running, [`${AT}/notebooks/beside`]: { session: null, jobs: [], others: [] }, ...more })
    await fill(page)
    await page.press('Ctrl+Enter')
    await later(500)
    await vi.dynamicImportSettled()
    const postMessage = vi.fn()
    /** JupyterLab's own page shows in the frame there is, and says what it has open. */
    const loads = async () => {
      const frame = page.all<HTMLIFrameElement>('iframe.lab')[0] as HTMLIFrameElement
      const inner = { src: 'http://127.0.0.1:8701/lab', contentWindow: { postMessage }, blur: vi.fn(), focus: vi.fn() }
      Object.defineProperty(frame, 'contentDocument', { configurable: true, value: { querySelector: () => inner } })
      window.dispatchEvent(Object.assign(new Event('message'), { data: { toft: 'lab', open: [BOOK, 'a.ipynb'], unsaved, notebook: null }, origin: 'http://127.0.0.1:8701', source: inner.contentWindow }))
      await later(100)
    }
    await loads()
    return { page, loads, told: () => postMessage.mock.calls.map(([said]) => said as object) }
  }
  const undo = async (page: ShownPage) => { await page.press('Ctrl+Z'); await later(300) }
  const undos = (page: ShownPage) => page.of('/undo', 'POST').map(({ body }) => body)
  /** The console that made it: it lists that, and takes it back as `back` says. */
  const making = (back: () => unknown) => {
    const its = made(back)
    return { [`${AT}/started/NEW`]: its, [`${AT}/changes`]: { changes: its.runs_made } }
  }
  it('is opened there, and closed again with Undo', async () => {
    const { page, told } = await inLab([], making(() => ({ notebook: BOOK })))
    expect(told()).toEqual([{ toft: 'console', open: BOOK }])
    await undo(page)
    expect(undos(page)).toEqual([{ lab: { open: [BOOK, 'a.ipynb'], unsaved: [] } }])
    expect(told().at(-1)).toEqual({ toft: 'console', close: BOOK })
  })
  it('stays with something written in it that is not saved, however often Undo is pressed', async () => {
    const { page, told } = await inLab([BOOK], making(() => refused(409, 'NOTEBOOK_UNSAVED', 'it has changes in JupyterLab that are not saved, so it stays', 'Save it there.')))
    await undo(page)
    expect(noticed(page)).toContain('has changes in JupyterLab that are not saved, so it stays')
    await undo(page)
    expect(undos(page)).toEqual(Array.from({ length: 2 }, () => ({ lab: { open: [BOOK, 'a.ipynb'], unsaved: [BOOK] } })))
    expect(told().some((said) => 'close' in said)).toBe(false)
    expect(location.pathname).toBe('/l/acme/notebooks')
  })
  it('stays when another page has it open, until Undo is pressed again', async () => {
    const back = vi.fn<() => unknown>(() => refused(409, 'NOTEBOOK_OPEN', 'JupyterLab has orders_month.ipynb open, where cells of it may not be saved', 'Look there first.'))
    const { page, told } = await inLab([], making(back))
    await undo(page)
    expect(noticed(page)).toMatch(/may not be saved\. Look there first\. Ctrl\+Z again undoes it all the same\./)
    expect(told().some((said) => 'close' in said)).toBe(false)
    back.mockReturnValue({ notebook: BOOK })
    await undo(page)
    expect(undos(page).at(-1)).toMatchObject({ sure: true })
    expect(noticed(page)).toContain('Undone')
    expect(told().at(-1)).toEqual({ toft: 'console', close: BOOK })
  })
  it('is closed there too when the answer to its undo was lost, and the next press asks for no more than was said', async () => {
    const back = vi.fn<() => unknown>(() => refused(409, 'NOTEBOOK_OPEN', 'JupyterLab has orders_month.ipynb open', 'Look there first.'))
    const { page, told, loads } = await inLab([], making(back))
    await undo(page)
    back.mockImplementation(() => { throw new TypeError('Failed to fetch') }) // it is taken back
    await undo(page)
    expect(undos(page).at(-1)).toMatchObject({ sure: true })
    expect(noticed(page)).toContain('Maybe undone')
    expect(told().some((said) => 'close' in said)).toBe(false)
    await loads() // a frame waits until the console proved itself again, and is a new one then
    back.mockImplementation(() => ({ undone_before: true, notebook: BOOK }))
    await undo(page)
    expect(undos(page).at(-1)).not.toHaveProperty('sure')
    expect(noticed(page)).toContain('Undone already')
    expect(told().at(-1)).toEqual({ toft: 'console', close: BOOK })
    expect(location.pathname).toBe('/l/acme/pipelines') // the form is back, as after any undo of it
  })
  it('is known to be open by a page that did not make it, too', async () => {
    const { page, told } = await inLab()
    const at = new Date(Date.now() + 1000).toISOString()
    page.answers[`${AT}/changes`] = { changes: [{ run_id: 'OLD', operation: 'pipeline.new', about: 'a.ipynb', at, undoable: true }] }
    page.answers[`POST ${AT}/changes/OLD/undo`] = { notebook: 'a.ipynb' }
    await later(7000)
    await undo(page)
    expect(page.of('/OLD/undo', 'POST').map(({ body }) => body)).toEqual([{ lab: { open: [BOOK, 'a.ipynb'], unsaved: [] } }])
    expect(told().at(-1)).toEqual({ toft: 'console', close: 'a.ipynb' })
  })
})

describe('the page', () => {
  it('of a level without one leads to the form, where the first notebook is made', async () => {
    const page = await open('/l/acme/pipelines', answers())
    expect(page.text).toContain('Say what it reads and where it writes, and toft makes a notebook with those steps.')
    await page.click(page.all('.empty button')[0] as HTMLElement)
    expect(page.all('dialog')).toHaveLength(1)
  })
  it('of an archived tenant makes none', async () => {
    const page = await open('/l/acme/pipelines', answers({ '/api/start': archived }))
    expect(page.the('.page > .row button', 'New pipeline').getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+N')
    expect(page.all('dialog')).toEqual([])
  })
})
