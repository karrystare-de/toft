// The names of a profile's tables and columns beside a SQL box (ticket 126), on the Scratch page and on a
// query's: loaded when their reader says so, offered, and forgotten. How the box offers them is in
// tablenames.test.ts and offers.test.ts.
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { notice } from '../src/notices'
import { forgetGiven } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import { when } from '../src/time'
import { REAL } from './answers'
import { pressIn, typeIn } from './hands'
import { NamesServer, READ_AT, TABLES } from './keeper'
import { type Answers, close, later, level, open, type ShownPage, START } from './page'

beforeEach(() => { vi.spyOn(document, 'hasFocus').mockReturnValue(true) })
afterEach(() => {
  forgetKeepers()
  forgetGiven()
  close()
})
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
const { scratch: said, queries: QUERIES } = REAL
const AT = '/api/levels/acme'
const LOAD = 'Load the names'

/** The Scratch page, on `profile`. */
function scratch(profile: string, sql = 'select 1 from ', more: Answers = {}, at = AT): Answers {
  return {
    [`${at}/queries`]: { ...QUERIES.library, own: 2, personal: 1 },
    [`${at}/queries/scratch/typed`]: { typed: { ...QUERIES.typed.none.typed, of: 'scratch', name: null, status: null, engine: null, sql, edit: 1, run: { profile, size: 200, kinds: {} } } },
    [`POST ${at}/queries/scratch/draft`]: QUERIES.typed.drafted, [`POST ${at}/queries/scratch/remember`]: {}, [`POST ${at}/scratch/binds`]: { binds: [] },
    [`${at}/scratch`]: said.page, [`POST ${at}/scratch`]: { ...said.page, left_s: 1800 }, [`${at}/scratch/ran`]: { texts: [] }, [`POST ${at}/scratch/ask_again`]: {}, [`${at}/scratch/names`]: said.names, ...more,
  }
}
async function editorOf(page: ShownPage): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all('.sql').at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await later(0); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
interface Shown { page: ShownPage; server: NamesServer; editor: EditorView }
/** The Scratch page on `profile`, whose tenant keeps the names of it that `server` has. */
async function onScratch(server = new NamesServer(AT, 'erp', 'erp-prod'), profile = 'erp', more: Answers = {}): Promise<Shown> {
  const page = await open('/l/acme/scratch', { ...scratch(profile), ...server.answers, ...more })
  server.answers = page.answers
  const editor = await editorOf(page)
  await later(0)
  return { page, server, editor }
}
const line = (page: ShownPage) => page.all('.sql-names')[0]?.textContent?.replace(/\s+/g, ' ').trim()
/** What is offered once `text` is typed at the end: each name with what it is, or what the list says. */
async function offeredAfter(editor: EditorView, text: string): Promise<string[]> {
  editor.focus()
  editor.dispatch({ selection: { anchor: editor.state.doc.length } })
  await typeIn(editor, text)
  await later(50)
  return offered(editor)
}
const offered = (editor: EditorView) => {
  const rows = [...editor.dom.querySelectorAll('.cm-names [role=option]')].map((row) => `${row.firstChild?.textContent} (${row.lastChild?.textContent})`)
  const says = editor.dom.querySelector('.cm-names [role=status]')?.textContent
  return rows.length || !says ? rows : [says]
}
const asked = (page: ShownPage, what: string) => page.of(what, 'POST').map(({ body }) => body as Record<string, unknown>)
const questions = (page: ShownPage) => page.all('[role=alertdialog]').map((one) => one.textContent?.replace(/\s+/g, ' ') ?? '')
/** Answer the question that stands; it takes no answer for half a second. */
async function answer(page: ShownPage, button: string): Promise<void> {
  await later(600)
  await page.click(page.button(button))
  await later(300)
}

describe('loading them', () => {
  it('is a button and a key: nothing is loaded that nobody asked for', async () => {
    const { page, editor } = await onScratch()
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    expect(await offeredAfter(editor, 'ord')).toEqual(['order by (SQL word)'])
    await offeredAfter(editor, 'ers o where o.')
    await later(65_000)
    expect([asked(page, '/load'), asked(page, '/columns')]).toEqual([[], []])
  })
  it('says how many there are and when they were read, and offers them', async () => {
    const { page, editor } = await onScratch()
    await page.press('Alt+K')
    await later(1500)
    expect(line(page)).toBe(`Names of 3 tables and views of erpRead ${when(READ_AT)}.Load them againAltKForget themEnter`)
    expect(asked(page, '/load')).toEqual([{ once: expect.any(String), runs: true }])
    expect(await offeredAfter(editor, 'ord')).toEqual(['orders (table)', 'order by (SQL word)', 'open_orders (view)'])
    expect(page.of('/started/S1').length).toBe(1)
  })
  it('says how far it is, and can be cancelled: what was there before stays', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    server.ends = false
    const { page, editor } = await onScratch(server, 'erp', { [`POST ${AT}/runs/RUNS1/cancel`]: () => { server.end({ status: 'cancelled' }); return {} } })
    await page.click(page.button('Load them again'))
    server.calls.set('S1', { ...server.calls.get('S1'), report: { tables: 3000 } })
    await later(2500)
    expect(line(page)).toBe('Names of 3 tables and views of erpReading them again: 3,000 so farCancelAltC')
    expect(await offeredAfter(editor, 'cust')).toEqual(['customers (table)'])
    await page.press('Alt+C')
    await later(1500)
    expect(line(page)).toContain(`Read ${when(READ_AT)}.`)
    expect(notice.value?.text).toBe('Cancelled: the names from before are still offered')
    expect(page.all('.names-failed').length).toBe(0)
  })
  it('its button keeps the focus as it turns to “Cancel” and back, and the line never says that there are none', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    const button = page.button(LOAD)
    button.focus()
    await page.click(button)
    await later(1500)
    expect([page.button('Cancel') === button, document.activeElement === button]).toEqual([true, true])
    const lines = new Set<string | undefined>()
    const watcher = new MutationObserver(() => lines.add(line(page)))
    watcher.observe(document.body, { childList: true, subtree: true, characterData: true })
    server.end()
    await later(2500)
    watcher.disconnect()
    expect([line(page)?.includes('Names of 3 tables'), [...lines].filter((one) => one?.includes(LOAD)), document.activeElement === button]).toEqual([true, [], true])
  })
  it('that another page started, or that went on through a reload, shows here too', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1200)
    close()
    const again = await onScratch(server)
    await later(1200)
    expect(line(again.page)).toContain('Reading the names of erp…')
    server.end()
    await later(1500)
    expect(line(again.page)).toContain('Names of 3 tables and views of erp')
  })
  it('that fails says why, and how to fix it, and offers the names from before', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    server.fails = { code: 'DB_UNREACHABLE', message: 'the database did not answer', hint: 'Look at the network.' }
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    expect(page.the('.names-failed', 'DB_UNREACHABLE').textContent).toMatch(/did not answer.*Look at the network\..*names from before are still offered/)
    expect(line(page)).toContain('Names of 3 tables and views of erp')
    server.fails = null
    await page.press('Alt+K')
    await later(1500)
    expect(page.all('.names-failed').length).toBe(0)
  })
  it('finds no table, one, or more than are kept, and says so', async () => {
    const server = new NamesServer(AT, 'erp')
    server.tables = []
    server.keep('erp')
    const { page } = await onScratch(server)
    expect(line(page)).toBe(`SQL words, and the names in the textRead ${when(READ_AT)}. The profile’s login sees no table.Load them againAltKForget themEnter`)
    server.tables = TABLES.slice(0, 1)
    server.keep('erp')
    await later(31_000) // from a terminal
    expect(line(page)).toContain('Names of 1 table of erp')
    server.keep('erp', { count: 100_000, more: true })
    await later(31_000)
    expect(line(page)).toContain('Names of the first 100,000 tables and views of erp')
  })
})

describe('the names of a profile', () => {
  it('that points somewhere else since are not offered, and it says so', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp', { state: 'elsewhere', tables: [] })
    const { page, editor } = await onScratch(server)
    expect(line(page)).toContain(`erp points somewhere else since the names of 3 tables and views were read ${when(READ_AT)}, so they are not offered.`)
    expect(await offeredAfter(editor, 'ord')).toEqual(['order by (SQL word)'])
    expect([page.button('Load them again'), page.button('Forget them')]).toHaveLength(2)
  })
  it('are forgotten with one press, and how many is said', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page, editor } = await onScratch(server)
    await page.click(page.button('Forget them'))
    await later(300)
    expect([asked(page, '/names/erp/forget').length, questions(page), notice.value?.text]).toEqual([1, [], 'Forgot the names of 3 tables and views of erp'])
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    expect(await offeredAfter(editor, 'ord')).toEqual(['order by (SQL word)'])
  })
  it('are those of the profile that is picked, and none over the lakes', async () => {
    const server = new NamesServer(AT, 'erp', 'erp-prod')
    server.keep('erp')
    const { page, editor } = await onScratch(server)
    await page.fill('Run on', '@lakes')
    expect([line(page), await offeredAfter(editor, 'cust')]).toEqual(['Names of 1 lake table', []])
    await page.fill('Run on', 'erp-prod')
    await later(100)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    await page.fill('Run on', 'erp')
    await later(100)
    expect([line(page)?.includes('Names of 3 tables'), await offeredAfter(editor, ' cust')]).toEqual([true, ['customers (table)']])
  })
  it('that a run missed may be gone: it says so beside the button that loads them', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const failed = { ...QUERIES.rows.failed, error: { code: 'NO_SUCH_TABLE', message: 'line 1: customers: there is no such table', hint: 'See its tables.' } }
    const { page } = await onScratch(server, 'erp', { [`POST ${AT}/scratch/rows`]: { ...said.begun, started: 'C' }, [`${AT}/cursors/C`]: failed })
    await page.press('Ctrl+Enter')
    await later(400)
    expect(line(page)).toContain('The run found no such name: it may be gone since.Load them again')
  })
  it('of Personal are none: the page says so, and asks nobody', async () => {
    const at = '/api/levels/personal'
    const page = await open('/l/personal/scratch', scratch('erp', 'select 1', {}, at))
    await editorOf(page)
    await later(0)
    expect(line(page)).toBe('SQL words, and the names in the textPersonal keeps no names of a database’s tables: a tenant does, for its own profiles.')
    await page.press('Alt+K')
    expect(page.asked.filter(({ path }) => path.includes(`${at}/names`))).toEqual([])
  })
  it('of a tenant in the archive are offered, and nothing of it is loaded', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page, editor } = await onScratch(server, 'erp', { '/api/start': { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? level('acme', 2, 'blue', { status: 'archived' }) : one)) } })
    expect(page.button('Load them again').getAttribute('aria-disabled')).toBe('true')
    expect(await offeredAfter(editor, 'cust')).toEqual(['customers (table)'])
    expect((await offeredAfter(editor, 'omers where customers.'))[0]).toMatch(/^Nobody has read the columns of customers\. Acme is archived/i)
    await page.press('Alt+K')
    await later(300)
    expect([asked(page, '/load'), asked(page, '/columns')]).toEqual([[], []])
  })
})

describe('on a query’s page', () => {
  const QUERY = QUERIES.query.orders
  const ID = QUERY.query.id
  /** The page of `orders`, whose tenant keeps the names that `server` has. */
  async function onQuery(server: NamesServer, more: Answers = {}): Promise<Shown> {
    const page = await open('/l/acme/queries/orders', {
      [`${AT}/query/orders`]: QUERY, [`${AT}/queries/${ID}/typed`]: { typed: QUERIES.typed.none.typed }, [`POST ${AT}/queries/${ID}/draft`]: QUERIES.typed.drafted, [`POST ${AT}/queries/${ID}/left`]: {},
      [`POST ${AT}/queries/${ID}/remember`]: {}, [`POST ${AT}/queries/binds`]: { binds: ['region'] }, [`POST ${AT}/scratch/ask_again`]: {}, ...server.answers, ...more,
    })
    server.answers = page.answers
    const editor = await editorOf(page)
    await later(0)
    return { page, server, editor }
  }
  const [DEV = '', PROD = ''] = [false, true].map((is) => QUERY.profiles.find(({ production }) => production === is)?.name)
  it('they are those of its profile, loaded and offered in the same way', async () => {
    const { page, editor } = await onQuery(new NamesServer(AT, DEV, PROD))
    await page.fill('Profile', DEV)
    await later(100)
    await page.press('Alt+K')
    await later(1500)
    expect(line(page)).toContain(`Names of 3 tables and views of ${DEV}`)
    expect(asked(page, '/load')).toEqual([{ once: expect.any(String), runs: false }])
    await offeredAfter(editor, ' and customers.')
    await later(1500)
    expect(offered(editor)).toEqual(['id (INTEGER)', 'region (TEXT)'])
  })
  it('a yes to production is for the names alone, and says until when: a run asks all the same', async () => {
    const { page } = await onQuery(new NamesServer(AT, DEV, PROD), { [`POST ${AT}/query/orders/rows`]: QUERIES.asks })
    await page.fill('Profile', PROD)
    await later(100)
    await page.press('Alt+K')
    await later(300)
    expect(questions(page)[0]).toMatch(/this page reads names of .* without asking until .* A run still asks each time\./)
    expect(questions(page)[0]).not.toContain('runs on it')
    await answer(page, 'Read the names')
    await later(1500)
    expect(line(page)).toMatch(/Production, open for its names until (today|tomorrow) \d\d:\d\d\./)
    await page.fill(':region', 'EU')
    await page.press('Ctrl+Enter')
    await later(300)
    expect(questions(page)).toHaveLength(1)
    expect(asked(page, '/orders/rows')[0]).not.toHaveProperty('yes')
  })
  it('while a cursor is open its key is the cursor’s, and a load is cancelled with its button', async () => {
    const server = new NamesServer(AT, DEV, PROD)
    server.ends = false
    const { page } = await onQuery(server, { [`POST ${AT}/query/orders/rows`]: { ...QUERIES.begun, started: 'C' }, [`${AT}/cursors/C`]: QUERIES.rows.opened, [`POST ${AT}/cursors/C/end`]: {}, [`POST ${AT}/runs/RUNS1/cancel`]: () => { server.end({ status: 'cancelled' }); return {} } })
    await page.fill('Profile', DEV)
    await page.fill(':region', 'EU')
    await page.press('Ctrl+Enter')
    await later(400)
    await page.press('Alt+K')
    await later(1500)
    expect(page.button('Cancel').textContent).not.toContain('Alt')
    await page.click(page.button('Cancel'))
    await later(2500)
    expect(notice.value?.text).toBe('Cancelled: no name is kept')
    expect(asked(page, '/cursors/C/end')).toEqual([])
  })
})

describe('the columns of a table', () => {
  const kept = () => {
    const server = new NamesServer(AT, 'erp', 'erp-prod')
    server.keep('erp')
    server.keep('erp-prod')
    return server
  }
  it('are read at its first dot, once, and then offered at each', async () => {
    const { page, editor, server } = await onScratch(kept())
    server.ends = false
    expect(await offeredAfter(editor, 'orders o where o.')).toEqual(['Reading the columns of orders…'])
    expect(asked(page, '/columns')).toEqual([{ table: 1, once: expect.any(String), runs: true }])
    server.end()
    await later(1500)
    expect(offered(editor)).toEqual(['id (INTEGER)', 'region (TEXT)'])
    expect(await offeredAfter(editor, 'id = 1 and o.')).toEqual(['id (INTEGER)', 'region (TEXT)'])
    expect([asked(page, '/columns').length, asked(page, '/load').length]).toEqual([1, 0])
    expect(page.of('/names/erp').at(-1)?.query).toEqual({ mark: '1.0' })
  })
  it('that can’t be read are said so, and a dot does not try again: Ctrl+Space does', async () => {
    const server = kept()
    server.fails = { code: 'DB_UNREACHABLE', message: 'the database did not answer', hint: '' }
    const { page, editor } = await onScratch(server)
    await offeredAfter(editor, 'orders o where o.')
    await later(500)
    expect(offered(editor)).toEqual(['The columns of orders can’t be read: the database did not answer. Ctrl+Space tries again'])
    await offeredAfter(editor, 'id = 1 and o.')
    expect(asked(page, '/columns').length).toBe(1)
    server.fails = null
    pressIn(editor, 'Ctrl+Space')
    await later(1500)
    expect([offered(editor), asked(page, '/columns').length]).toEqual([['id (INTEGER)', 'region (TEXT)'], 2])
  })
  it('of a table that is gone since: the list says so, and what helps', async () => {
    const server = kept()
    server.fails = { code: 'NO_COLUMNS', message: 'the server gave no column of this table', hint: 'Load the names again.' }
    const { editor } = await onScratch(server)
    await offeredAfter(editor, 'orders o where o.')
    await later(500)
    expect(offered(editor)).toEqual(['The database gave no column of orders: it may be gone since. Load the names again'])
  })
  it('of names that another page loaded again are read of the new ones', async () => {
    const server = kept()
    const { page, editor } = await onScratch(server)
    server.tables = TABLES.map((one) => ({ ...one, number: one.number + 10 }))
    server.keep('erp')
    await offeredAfter(editor, 'orders o where o.')
    await later(2500)
    expect(asked(page, '/columns').map(({ table }) => table)).toEqual([1, 11])
    expect(offered(editor)).toEqual(['id (INTEGER)', 'region (TEXT)'])
  })
})

describe('production', () => {
  const kept = () => {
    const server = new NamesServer(AT, 'erp-prod')
    server.keep('erp-prod')
    return server
  }
  it('is asked about before its names are read; “no” reads nothing', async () => {
    const { page } = await onScratch(new NamesServer(AT, 'erp-prod'), 'erp-prod')
    await page.press('Alt+K')
    await later(300)
    expect(questions(page)).toHaveLength(1)
    expect(questions(page)[0]).toMatch(/This reads production: `erp-prod` is a profile of prod\..*in batches that you can stop, and no row\..*reads names of erp-prod, and runs on it, without asking until .* \(30 minutes\), or until you leave it\./)
    expect(asked(page, '/load')).toEqual([{ once: expect.any(String), runs: true, said: false }])
    await answer(page, 'Don’t read them')
    expect([questions(page), asked(page, '/load').length, asked(page, '/scratch/ask_again')]).toEqual([[], 1, [{ yes: 'N1' }]])
  })
  it('a yes on the Scratch page is that of its runs: for 30 minutes neither asks', async () => {
    const { page, editor } = await onScratch(new NamesServer(AT, 'erp-prod'), 'erp-prod')
    await page.press('Alt+K')
    await answer(page, 'Read the names')
    await later(1500)
    expect(asked(page, '/load').at(-1)).toEqual({ once: expect.any(String), runs: true, yes: 'N1', said: true })
    expect(line(page)).toContain('Names of 3 tables and views of erp-prod')
    expect(page.the('.scratch-band', 'open until').textContent).toContain('Runs on erp-prod, and its names, do not ask until then')
    await offeredAfter(editor, 'orders where orders.')
    await later(1500)
    expect([questions(page), offered(editor)]).toEqual([[], ['id (INTEGER)', 'region (TEXT)']])
    expect(asked(page, '/columns')).toEqual([{ table: 1, once: expect.any(String), runs: true, yes: 'N1', said: false }])
    page.answers[`POST ${AT}/scratch/rows`] = { ...said.open, started: 'C' }
    await page.press('Ctrl+Enter')
    await later(300)
    expect(asked(page, '/scratch/rows')[0]).toMatchObject({ yes: 'N1' })
  })
  it('a dot reads nothing of it, and opens no question: the list says what does', async () => {
    const { page, editor } = await onScratch(kept(), 'erp-prod')
    expect(await offeredAfter(editor, 'orders o where o.')).toEqual(['erp-prod is production: Ctrl+Space asks before it reads the columns of orders'])
    expect([questions(page), asked(page, '/columns')]).toEqual([[], []])
    pressIn(editor, 'Ctrl+Space')
    await later(300)
    expect(questions(page)[0]).toContain('It reads the names and types of the columns of orders, and no row.')
    await answer(page, 'Read its columns')
    await later(1500)
    expect([questions(page), offered(editor)]).toEqual([[], ['id (INTEGER)', 'region (TEXT)']])
  })
})
