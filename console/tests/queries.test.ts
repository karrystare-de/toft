// Screen 21, Queries: the library, a query with its text and revisions, and the rows it gives.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { COLOURED_MAX } from '../src/editor/tokens'
import { ROW } from '../src/grid'
import { start } from '../src/levels'
import { hide, notice } from '../src/notices'
import { failing } from '../src/poll'
import { forgetGiven } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import { KEPT } from '../src/screens/queries/rows'
import type { Cell, Told, Typed } from '../src/screens/queries/shapes'
import { beside } from '../src/tabs'
import { visible } from '../src/text'
import type { Run } from '../src/undos'
import { REAL } from './answers'
import { pressIn, typeIn } from './hands'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(() => {
  forgetKeepers()
  forgetGiven()
  close()
})
const { queries: said } = REAL
const AT = '/api/levels/acme'
const ONE = `${AT}/query/orders`
const LIBRARY = {
  [`${AT}/queries`]: ({ query }: Asked) => (query.text ? said.searched : said.library), [`${AT}/queries/last`]: said.last,
}
const ID = said.query.orders.query.id
/** The server's draft of orders, or of `of`: `typed` is what it has, and each text it is sent takes
 * that one's place. */
function drafting(typed: Typed = said.typed.none.typed, of = ID) {
  const drafts = { typed, answers: {} as Answers }
  const put = ({ body }: Asked) => {
    const { sql = null, ...more } = body as Partial<Typed>
    const is = sql === said.query.orders.query.sql ? null : sql
    drafts.typed = { ...drafts.typed, ...more, of, sql: is, edit: drafts.typed.edit + 1, typed_at: is === null ? null : '2026-12-22T15:00:00Z' }
    return { of, kept: true, draft: is !== null, edit: drafts.typed.edit, typed_at: drafts.typed.typed_at }
  }
  drafts.answers = {
    [`POST ${AT}/queries/${of}/draft`]: put, [`POST ${AT}/queries/${of}/left`]: put,
    [`${AT}/queries/${of}/typed`]: () => ({ typed: drafts.typed }), [`POST ${AT}/queries/${of}/remember`]: ({ body }) => ({ of, run: body }),
  }
  return drafts
}
const SENT = { base: expect.any(Number), writer: expect.any(String), number: expect.any(Number) }
const query = ({ query: { rev } }: Asked) => (rev === '1' ? said.earlier : said.query.orders)
const sql = said.query.orders.query.sql ?? ''
const binds = { [`POST ${AT}/queries/binds`]: ({ body }: Asked) => ({ binds: [...new Set(((body as { sql: string }).sql.match(/:\w+/g) ?? []).map((name) => name.slice(1)))] }) }
const field = (page: ShownPage, name: string) => {
  const [found] = page.all<HTMLInputElement>('input, textarea, select').filter((input) =>
    [input.getAttribute('aria-label'), ...[...input.labels ?? []].map((label) => label.textContent?.trim())].includes(name))
  if (!found) throw new Error(`no field is named ${name}`)
  return found
}

/** The editor of SQL that the page shows, once it is there. */
async function editorOf(page: ShownPage, which = '.sql'): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all(which).at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
const sqlIn = async (page: ShownPage, which?: string) => (await editorOf(page, which)).state.doc.toString()
const nameOf = async (page: ShownPage) => (await editorOf(page)).contentDOM.getAttribute('aria-label')
const isFixed = async (page: ShownPage) => (await editorOf(page)).state.readOnly
// happy-dom tells of a selection while it is being set; a browser does it afterwards, and the editor
// rightly refuses the first
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
/** Type `text` in place of all there is. */
async function write(page: ShownPage, text: string): Promise<void> {
  const editor = await editorOf(page)
  editor.focus()
  editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: text }, userEvent: 'input.type' })
  await settled()
}

// -- the library --------------------------------------------------------------------------------

it('the library shows each query’s name, engine, description, tags and latest revision, and records no run', async () => {
  const page = await open('/l/acme/queries', LIBRARY)
  expect(page.text).toContain('2 queries of acme, and 1 of Personal’s, read-only here.')
  const [orders, other, days] = page.all('table.queries tbody tr').map((row) => (row.textContent ?? '').replace(/\s+/g, ' '))
  for (const part of ['orders', 'Orders of one region.', '#orders', '#sales', 'sqlite', 'rev 2', '+ SELECT id, region, note, amount', 'from a script']) expect(orders).toContain(part)
  expect(other).toContain('postgres')
  expect(other).toContain('no run yet')
  expect(days).toContain('personal:days')
  expect(days).toContain('read-only here')
  expect(page.link('personal:days').getAttribute('href')).toBe('/l/acme/queries/personal%3Adays')
  await later(30_000)
  expect(page.asked.filter(({ method, path }) => method !== 'GET' && !path.endsWith('/visit'))).toEqual([])
})
it('the last run of each query is asked for as the page opens and is shown again, not each 10 s', async () => {
  const page = await open('/l/acme/queries', LIBRARY)
  await later(60_000)
  expect(page.of('/queries').length).toBeGreaterThan(3)
  expect(page.of('/queries/last')).toHaveLength(1)
  document.dispatchEvent(new Event('visibilitychange'))
  await settled()
  expect(page.of('/queries/last')).toHaveLength(2)
})
it('a last run that did not succeed says how it ended, and one that was not found says since when', async () => {
  const [orders] = said.library.queries
  const [ran] = Object.values(said.last.last)
  const last = (more: object) => ({ [`${AT}/queries/last`]: { ...said.last, last: {}, ...more } })
  const cell = (page: ShownPage, n: number) => page.all('table.queries tbody tr')[n]?.lastElementChild?.textContent?.replace(/\s+/g, ' ').trim()
  let page = await open('/l/acme/queries', { ...LIBRARY, ...last({ last: { [orders?.id ?? '']: { ...ran, status: 'cancelled' } } }) })
  expect(cell(page, 0)).toContain('cancelled')
  close()
  page = await open('/l/acme/queries', { ...LIBRARY, ...last({ since: '2025-03-04T05:06:07+00:00' }) })
  expect(cell(page, 0)).toBe('no run since 4 Mar 2025')
  expect(cell(page, 2)).toBe('–') // personal's
  close()
  page = await open('/l/acme/queries', { ...LIBRARY, [`${AT}/queries/last`]: refused(503, 'LEVEL_BUSY', 'acme is busy', 'Wait.') })
  expect(cell(page, 0)).toBe('–')
})
it('a search finds by the SQL too, marks where, and stays out of the address', async () => {
  const page = await open('/l/acme/queries', LIBRARY)
  await page.press('Alt+Q')
  expect(document.activeElement).toBe(field(page, 'Search queries'))
  await page.type('Search queries', "amount 'secret'")
  expect(page.of('/queries').at(-1)?.query).toMatchObject({ text: "amount 'secret'" })
  expect(page.the('mark', 'amount').textContent).toBe('amount')
  expect(page.all('table.queries tbody tr')).toHaveLength(1)
  expect(window.location.href).not.toContain('secret')
  expect(document.title).not.toContain('secret')
  await page.press('Alt+X')
  expect(page.all('table.queries tbody tr')).toHaveLength(3)
  expect(field(page, 'Search queries').value).toBe('')
})
it('a tag narrows the list, and a search that finds none says so', async () => {
  const page = await open('/l/acme/queries', { [`${AT}/queries`]: ({ query }: Asked) => (query.text ? { ...said.library, queries: [], found: 0 } : said.library) })
  await page.click(page.button('sales'))
  expect(page.of('/queries').at(-1)?.query).toMatchObject({ tag: 'sales' })
  expect(window.location.search).toBe('?tag=sales')
  await page.type('Search queries', 'nothing')
  expect(page.text).toContain('No query tagged sales has “nothing” in its name, its tags or its SQL.')
})
it('all of them show once the line over a kept tag is pressed, whatever is typed beside it', async () => {
  const { queries: [sales, ...more] } = said.library
  const page = await open('/l/acme/queries', {
    ...LIBRARY, [`${AT}/queries`]: ({ query: { tag, text } }: Asked) => (tag || text ? { ...said.library, queries: [sales], found: 1 } : said.library),
    [`${AT}/screens/queries`]: { kept: { tag: 'sales' }, names: {}, gone: [] },
  })
  await page.type('Search queries', 'orders')
  expect([page.all('.as-left').length, page.all('table.queries tbody tr').length]).toEqual([1, 1])
  await page.press('Alt+X')
  expect([page.all('.as-left').length, field(page, 'Search queries').value]).toEqual([0, ''])
  expect(page.all('table.queries tbody tr')).toHaveLength(more.length + 1)
  await later(1000)
  expect(page.of('/screens/queries', 'POST').map(({ body }) => (body as { changed: object }).changed)).toEqual([{ tag: '' }]) // no word of what was typed
})
it('a draft that this page threw away is not said of its query by a list from before', async () => {
  const drafts = drafting()
  const line = said.typed.library.drafts.find(({ of }) => of === ID)
  const page = await edit({ ...drafts.answers, [`${AT}/queries`]: { ...said.library, drafts: [line] } })
  await write(page, 'SELECT 1')
  await later(2000)
  await page.press('Alt+L')
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(page.the('table.queries', '').textContent).toContain('orders')
  expect(page.text).not.toContain('edited, not saved')
})
it('what is typed and not saved is said of its query, also of one that is not listed any more', async () => {
  const line = said.typed.library.drafts.find(({ of }) => of === ID)
  const page = await open('/l/acme/queries', { ...LIBRARY, [`${AT}/queries`]: { ...said.library, drafts: [line, { ...line, of: 'OLD', name: 'returns', status: 'archived' }] } })
  const [orders, other] = page.all('table.queries tbody tr').map((row) => row.textContent)
  expect(orders).toContain('edited, not saved')
  expect(other).not.toContain('edited, not saved')
  expect(page.text).toContain('Typed, and not saved, for queries that are not listed any more: returns (archived).')
  expect(page.link('returns').getAttribute('href')).toBe('/l/acme/artifacts/OLD')
  expect(page.text).not.toContain('What you typed for a new query')
})
it('an empty level says how to make a query', async () => {
  const page = await open('/l/acme/queries', { [`${AT}/queries`]: { queries: [], found: 0, own: 0, personal: 0, tags: [], drafts: [] } })
  expect(page.text).toContain('No queries in acme yet')
  expect(page.text).toContain('toft --tenant acme query save NAME --file FILE --engine oracle')
})
it('Global counts each level’s queries and names none', async () => {
  const page = await open('/global/queries', {
    '/api/levels/personal/queries/count': { queries: 1 }, [`${AT}/queries/count`]: { queries: 2 }, '/api/levels/borealis/queries/count': { queries: 0 },
  })
  expect(page.text).toContain('1 query')
  expect(page.text).toContain('2 queries')
  expect(page.of('/queries')).toEqual([])
})

// -- a new query --------------------------------------------------------------------------------

const NONE_NEW: Typed = { ...said.typed.none.typed, of: 'new', name: null, status: null, engine: null }
it('a new query is saved as rev 1, and its page opens', async () => {
  const page = await open('/l/acme/queries', { ...LIBRARY, [`POST ${AT}/query/days/save`]: () => ({ ...said.saved, name: 'days', rev: 1, ...undoneBy() }), [`${AT}/query/days`]: said.query.other })
  await page.press('Alt+N')
  expect(page.the('dialog', 'New query').textContent).toContain('It must be one SELECT')
  await page.fill('Name', 'days')
  await page.fill('Engine', 'sqlite')
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  expect(page.of('/query/days/save', 'POST').map(({ body }) => body)).toEqual([{ sql: 'SELECT 1', engine: 'sqlite', after: 0, draft: 'new', ...SENT }])
  expect(page.text).toContain('Saved days as rev 1')
  expect(page.text).not.toContain("can't be undone") // it can be archived
  expect(window.location.pathname).toBe('/l/acme/queries/days')
})
it('what was typed for a new query is there again after it was closed, or refused', async () => {
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafting(NONE_NEW, 'new').answers, [`POST ${AT}/query/days/save`]: refused(409, 'QUERY_EXISTS', 'there is a query `days`', 'Pick another name.') })
  await page.press('Alt+N')
  await page.fill('Name', 'days')
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  expect(page.the('dialog', 'New query').textContent).toContain('Pick another name.')
  await page.press('Escape')
  expect(page.all('dialog')).toEqual([])
  await page.press('Alt+N')
  expect(await sqlIn(page)).toBe('SELECT 1')
  expect(field(page, 'Name').value).toBe('days')
})

const NEWS = `${AT}/queries/new`
it('what is typed for a new query is kept as its draft, with its name and its engine, and a reload has it', async () => {
  const drafts = drafting(NONE_NEW, 'new')
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafts.answers })
  await page.press('Alt+N')
  await page.fill('Name', 'days')
  await page.fill('Engine', 'postgres')
  await write(page, 'SELECT 1')
  expect(page.the('dialog', 'New query').textContent).toContain('It is being kept…')
  expect(page.of('/new/draft', 'POST')).toEqual([])
  await later(2000)
  expect(page.of('/new/draft', 'POST').map(({ body }) => body)).toEqual([{ sql: 'SELECT 1', name: 'days', engine: 'postgres', description: '', ...SENT }])
  expect(page.the('dialog', 'New query').textContent).toContain('Kept as its draft')
  forgetKeepers()
  close()
  const again = await open('/l/acme/queries', { ...LIBRARY, [`${AT}/queries`]: { ...said.library, drafts: [said.typed.new.typed] }, ...drafts.answers })
  expect(again.text).toContain('What you typed for a new query, days, is not saved yet: New query has it.')
  await again.press('Alt+N')
  expect(await sqlIn(again)).toBe('SELECT 1')
  expect([field(again, 'Name').value, field(again, 'Engine').value]).toEqual(['days', 'postgres'])
  await later(5000)
  expect(again.of('/new/draft', 'POST')).toEqual([])
})
it('a new query’s draft goes with its first save, and Undo has both back', async () => {
  const drafts = drafting(said.typed.new.typed, 'new')
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafts.answers, [`POST ${AT}/query/days/save`]: () => {
    drafts.typed = { ...NONE_NEW, edit: drafts.typed.edit + 1 }
    return { ...said.saved, id: 'Q', rev: 1, latest: 1, ...undoneBy() }
  }, [`${AT}/query/days`]: said.query.orders })
  await page.press('Alt+N')
  await page.press('Ctrl+S')
  expect(page.of('/query/days/save', 'POST')[0]?.body).toMatchObject({ sql: 'SELECT 1', draft: 'new', base: 1 })
  await page.press('Alt+Z')
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  expect(notice.value).toMatchObject({ text: 'Undone: Saved days as rev 1', hint: 'days is archived. New query has what you typed.' })
  expect(window.location.pathname).toBe('/l/acme/queries')
  expect(drafts.typed).toMatchObject({ sql: 'SELECT 1', name: 'days', engine: 'oracle' })
  expect(page.text).toContain('What you typed for a new query, days, is not saved yet')
})
it.each([['a new query', 'has what you typed since'], ['the query itself', '']])('Undo of a first save loses nothing that was typed since: of %s', async (_, which) => {
  const [drafts, its] = [drafting(said.typed.new.typed, 'new'), drafting({ ...said.typed.none.typed, of: 'Q' }, 'Q')]
  const query = { ...said.query.orders.query, id: 'Q', name: 'days', rev: 1, latest: 1 }
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafts.answers, ...its.answers, ...binds,
    [`${AT}/query/days`]: () => ({ ...said.query.orders, query, typed: its.typed }), [`POST ${AT}/query/days/save`]: () => {
      drafts.typed = { ...NONE_NEW, edit: drafts.typed.edit + 1 }
      return { ...said.saved, id: 'Q', rev: 1, latest: 1, ...undoneBy() }
    } })
  await page.press('Alt+N')
  await page.press('Ctrl+S')
  if (which) {
    await page.click(page.the('#main a', 'Queries'))
    await page.press('Alt+N')
    await page.fill('Name', 'another')
  } else await write(page, 'SELECT 2')
  await page.press('Alt+Z')
  if (which) {
    expect(notice.value).toMatchObject({ text: 'Undone: Saved days as rev 1', hint: `days is archived. New query ${which}.` })
    expect(field(page, 'Name').value).toBe('another')
    return
  }
  expect(page.of('/changes/RUN1/undo', 'POST')).toEqual([])
  expect(notice.value).toMatchObject({ failed: true, text: 'Not undone: Saved days as rev 1' })
  expect(notice.value?.hint).toContain('an edit of it was typed since, and is not saved')
  await later(2000)
  expect([await sqlIn(page), its.typed.sql, window.location.pathname]).toEqual(['SELECT 2', 'SELECT 2', '/l/acme/queries/days'])
})
it('what was typed for a new query is thrown away on request, and Undo has it back', async () => {
  const drafts = drafting(said.typed.new.typed, 'new')
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafts.answers })
  await page.press('Alt+N')
  await page.press('Alt+L')
  expect(page.of('/new/draft', 'POST').map(({ body }) => body)).toEqual([{ discard: true, ...SENT }])
  expect(page.all('dialog')).toEqual([])
  expect(page.text).not.toContain('is not saved yet')
  await page.press('Alt+Z')
  await page.press('Alt+N')
  expect(await sqlIn(page)).toBe('SELECT 1')
  expect(drafts.typed.sql).toBe('SELECT 1')
})
it.each(['by its key', 'by a press'])('two new queries that are typed at once are both there, one is chosen, and Undo has mine again %s with the form open', async (how) => {
  const drafts = drafting(NONE_NEW, 'new')
  const page = await open('/l/acme/queries', { ...LIBRARY, ...drafts.answers })
  await page.press('Alt+N')
  await page.fill('Name', 'mine')
  await page.fill('Engine', 'postgres')
  await page.fill('What it answers, in a few words', 'What I ask')
  const draftIt = page.answers[`POST ${NEWS}/draft`]
  drafts.typed = said.typed.new.typed
  const stale = refused(409, said.typed.stale.error.code, said.typed.stale.error.message, said.typed.stale.error.hint ?? '')
  page.answers[`POST ${NEWS}/draft`] = stale
  await write(page, 'SELECT mine')
  await later(2000)
  expect(page.the('[role=alert]', 'A new query was typed on elsewhere too').textContent).toContain('of days')
  await page.press('Alt+N')
  expect(await sqlIn(page)).toBe('SELECT 1')
  expect(field(page, 'Name').value).toBe('days')
  page.answers[`POST ${NEWS}/draft`] = draftIt as object
  expect(page.the('dialog', 'New query').textContent).toContain('The other text of a new query goes on, in place of yours')
  if (how === 'by its key') await page.press('Alt+Z')
  else await page.click(page.button('Undo'))
  const mine = { sql: 'SELECT mine', name: 'mine', engine: 'postgres', description: 'What I ask' }
  expect(await sqlIn(page)).toBe(mine.sql)
  expect(['Name', 'Engine', 'What it answers, in a few words'].map((of) => field(page, of).value)).toEqual([mine.name, mine.engine, mine.description])
  expect(drafts.typed).toMatchObject(mine)
})

// -- its text -----------------------------------------------------------------------------------

const edit = async (more: Answers = {}, at = '/l/acme/queries/orders') => {
  const page = await open(at, { ...LIBRARY, [ONE]: query, ...binds, ...drafting().answers, ...more })
  return page
}

it('a query shows its text, what it is, and when it was saved', async () => {
  const page = await edit()
  expect(await sqlIn(page)).toBe(sql)
  for (const part of ['Orders of one region.', '#sales', 'rev 2', 'Saved', 'Click the text to edit it.']) expect(page.text).toContain(part)
  expect(document.title).toContain('orders')
  expect(page.text).not.toContain('Asking for')
  expect(page.asked.filter(({ method, path }) => method !== 'GET' && !path.endsWith('/visit'))).toEqual([])
})
it('an edit is saved as a new revision, made from the one it began with', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: () => ({ ...said.saved, rev: 3, latest: 3, ...undoneBy() }) })
  await write(page, `${sql}LIMIT 5`)
  expect(page.text).toContain('edited, not saved')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST').map(({ body }) => body)).toEqual([{ sql: `${sql}LIMIT 5`, engine: 'sqlite', after: 2, of: ID, ...SENT }])
  expect(page.text).toContain('Saved orders as rev 3')
  expect(page.text).toContain('Rev 2 is kept')
  expect(page.text).not.toContain('edited, not saved')
})
it('a letter that an exception kept out of the SQL is said, until the editor has it', async () => {
  const page = await open('/l/acme/queries', LIBRARY)
  await page.press('Alt+N')
  const view = await editorOf(page)
  await write(page, 'SELECT 1')
  const letter = async () => {
    view.contentDOM.querySelector('.cm-line')?.append('0')
    view.contentDOM.dispatchEvent(new InputEvent('input', { bubbles: true, composed: true }))
    await later(500)
  }
  const { dispatch } = view
  view.dispatch = () => { view.dispatch = dispatch; window.dispatchEvent(new ErrorEvent('error', { error: new RangeError('made to fail') })) }
  await letter()
  expect(page.threw()).toBeInstanceOf(RangeError)
  expect(page.the('.unkept', '').textContent).toBe('The editor did not take what you typed last: copy it, and reload the page.')
  await letter()
  expect([view.state.doc.toString(), page.all('.unkept')]).toEqual(['SELECT 10', []])
})
it('the line ends of the saved text stay as they were', async () => {
  const crlf = { ...said.query.orders, query: { ...said.query.orders.query, sql: 'SELECT 1\r\nFROM a\r\n' } }
  const page = await edit({ [ONE]: crlf, [`POST ${ONE}/save`]: said.saved })
  await write(page, 'SELECT 2\nFROM a\n')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST')[0]?.body).toMatchObject({ sql: 'SELECT 2\r\nFROM a\r\n' })
})
it('an edit changes only what was typed: every other line ends as it did', async () => {
  const was = 'SELECT 1\r\nFROM a\nWHERE b = 1\r\n'
  const orders = { ...said.query.orders, query: { ...said.query.orders.query, sql: was } }
  const page = await open('/l/acme/queries/orders', { [ONE]: orders, ...binds, ...drafting().answers })
  ;(await editorOf(page)).dispatch({ changes: { from: 7, to: 8, insert: '2' }, userEvent: 'input.type' })
  await settled()
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST')[0]?.body).toMatchObject({ sql: was.replace('SELECT 1', 'SELECT 2') })
})
it('what is typed while a save is under way is kept, as an edit of what was saved', async () => {
  let answer: (said: object) => void = () => undefined
  let now = said.query.orders
  const page = await edit({ [ONE]: () => now, [`POST ${ONE}/save`]: () => new Promise((done) => { answer = done }) })
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  await write(page, 'SELECT 1, 2')
  now = { ...now, query: { ...now.query, rev: 3, latest: 3, sql: 'SELECT 1' } }
  answer({ ...said.saved, rev: 3, latest: 3 })
  await settled()
  expect(await sqlIn(page)).toBe('SELECT 1, 2')
  expect(page.text).toContain('Edited from rev 3')
  await later(1000)
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST').at(-1)?.body).toMatchObject({ sql: 'SELECT 1, 2', after: 3 })
})
it('a poll never replaces an edit, and a revision saved meanwhile is said before a save goes over it', async () => {
  let newest = said.query.orders
  const page = await edit({ [ONE]: () => newest, [`POST ${ONE}/save`]: { ...said.saved, rev: 4, latest: 4 } })
  await write(page, 'SELECT 1')
  newest = { ...newest, query: { ...newest.query, rev: 3, latest: 3, sql: 'SELECT theirs' } }
  await later(15_000)
  expect(await sqlIn(page)).toBe('SELECT 1')
  expect(page.the('[role=alert]', 'Rev 3').textContent).toContain('from rev 2')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST')).toEqual([])
  await page.press('Alt+Y')
  expect(page.of('/save', 'POST')[0]?.body).toMatchObject({ sql: 'SELECT 1', after: 3 })
})
it('an earlier revision made the latest meanwhile is said too, and a save goes over that one', async () => {
  const three = { ...said.query.orders.query, rev: 3, latest: 3, count: 3, revisions: [{ ...said.query.orders.query.revisions[0], rev: 3 }, ...said.query.orders.query.revisions] }
  let newest = { ...said.query.orders, query: three }
  const page = await edit({ [ONE]: () => newest, [`POST ${ONE}/save`]: { ...said.saved, rev: 4, latest: 4 } })
  await write(page, 'SELECT 1')
  newest = { ...newest, query: { ...three, rev: 1, latest: 1, sql: said.earlier.query.sql } }
  await later(15_000)
  expect(page.the('[role=alert]', 'Rev 1').textContent).toContain('is the latest now, and your edit began from rev 3')
  expect(page.button('Save as rev 4').getAttribute('aria-disabled')).not.toBe('true')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST')).toEqual([])
  await page.press('Alt+Y')
  expect(page.of('/save', 'POST')[0]?.body).toMatchObject({ sql: 'SELECT 1', after: 1 })
})
it('a save that the server refuses keeps the edit, and says why', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: refused(409, said.conflict.error.code, said.conflict.error.message, said.conflict.error.hint ?? '') })
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  expect(page.the('[role=alert]', 'QUERY_CHANGED').textContent).toContain('nothing was saved')
  expect(await sqlIn(page)).toBe('SELECT 1')
})
const asks = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented }
it('an edit is there when its reader comes back, and is in no storage and no address', async () => {
  const page = await edit()
  await write(page, "SELECT 'typed-here'")
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(page.of('/draft', 'POST')).toHaveLength(1) // at once: nobody types there any more
  expect(page.text).toContain('edited, not saved')
  await page.click(page.link('orders'))
  expect(await sqlIn(page)).toBe("SELECT 'typed-here'")
  expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }, window.history.state, window.location.href, document.title])).not.toContain('typed-here')
})
it('an edit is kept as the query’s draft two seconds after the last letter, and is told as kept only then', async () => {
  const drafts = drafting()
  let answer: (said: unknown) => void = () => undefined
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: () => new Promise((done) => { answer = done }) })
  const line = () => page.the('section[aria-label=SQL]', '').textContent
  await write(page, 'SELECT 1')
  expect(line()).toContain('Edited from rev 2, not saved. It is being kept…')
  await later(2000)
  expect(page.of('/draft', 'POST').map(({ body }) => body)).toEqual([{ sql: 'SELECT 1', after: 2, rev: 2, ...SENT }])
  expect(line()).toContain('It is being kept…')
  answer(said.typed.drafted)
  await settled()
  expect(line()).toContain('Edited from rev 2, not saved. Kept as its draft')
  expect(page.text).toContain('edited, not saved')
  expect(page.text).not.toContain('only')
  expect(asks()).toBe(false)
  await later(30_000)
  expect(page.of('/draft', 'POST')).toHaveLength(1)
})
it('a page that is opened anew has the text back, marked as not saved, with when it was typed', async () => {
  const drafts = drafting(said.typed.some.typed)
  const page = await edit({ ...drafts.answers, [ONE]: said.typed.query })
  expect(await sqlIn(page)).toBe(said.typed.some.typed.sql)
  expect(page.the('.title-line', '').parentElement?.textContent).toContain('edited, not saved')
  expect(page.the('section[aria-label=SQL] [title^="2026-12-22"]', '').textContent).toMatch(/^today \d\d:00$/)
  expect([field(page, 'Showing').value, asks()]).toEqual(['edited', false])
  await write(page, 'SELECT 1')
  await later(2000)
  expect(page.of('/draft', 'POST')[0]?.body).toMatchObject({ sql: 'SELECT 1', after: 2, rev: 2, base: 1 })
  await page.press('Alt+L')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual([sql, null])
  await page.press('Alt+Z')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT 1', 'SELECT 1'])
})
it('a text with a credential is not kept, and the page says so and has it still', async () => {
  const { code, message, hint } = said.typed.secret.error
  const drafts = drafting()
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: refused(400, code, message, hint ?? '') })
  await write(page, "SELECT 'password=x'")
  await later(2000)
  const said_ = page.the('.unkept', '').textContent
  for (const part of ['it was not kept', 'Take it out', 'on this page only', 'once you change it']) expect(said_).toContain(part)
  expect(page.text).toContain('Not kept')
  expect(page.text).not.toContain('Kept as its draft')
  await later(60_000)
  expect(page.of('/draft', 'POST')).toHaveLength(1)
  expect([await sqlIn(page), asks()]).toEqual(["SELECT 'password=x'", true])
  Object.assign(page.answers, drafts.answers)
  await write(page, 'SELECT :password')
  await later(2000)
  expect(page.all('.unkept')).toEqual([])
  expect(page.text).toContain('Kept as its draft')
})
it('a text is kept without the line that a password stands on, and the page says which one', async () => {
  const drafts = drafting()
  const { partly } = said.typed
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: () => partly })
  await write(page, `${sql}LIMIT 5\n-- postgres://scott:x@db7`)
  await later(2000)
  const box = page.the('.unkept', '').textContent
  for (const part of [partly.warnings[0]?.message, 'Take it out', 'The rest is kept', 'on this page only']) expect(box).toContain(part)
  expect(page.text).toContain('Not all of it is kept')
  expect(page.text).not.toContain('Kept as its draft')
  expect(await sqlIn(page)).toContain('postgres://scott:x@db7')
  expect(asks()).toBe(true)
  Object.assign(page.answers, drafts.answers)
  await write(page, `${sql}LIMIT 5`)
  await later(2000)
  expect([page.all('.unkept'), page.text.includes('Kept as its draft')]).toEqual([[], true])
})
it('one that no answer comes for is on the page only, says so everywhere, and is sent again', async () => {
  const drafts = drafting()
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') })
  await write(page, 'SELECT 1')
  await later(2000)
  expect(page.the('.unkept', '').textContent).toContain('by itself until it is kept')
  expect(asks()).toBe(true)
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(page.the('.not-answered', '').textContent).toContain('what you typed for orders is not kept: the level is busy')
  Object.assign(page.answers, drafts.answers)
  await later(20_000)
  expect([failing.size, drafts.typed.sql, asks()]).toEqual([0, 'SELECT 1', false])
})
it('two tabs that edit one query both keep their text, and one says which goes on', async () => {
  const drafts = drafting()
  const page = await edit({ ...drafts.answers, [ONE]: () => ({ ...said.query.orders, typed: drafts.typed }) })
  const theirs = said.typed.some.typed
  const take = drafts.answers[`POST ${AT}/queries/${ID}/draft`] as (asked: Asked) => object
  const stale = said.typed.stale.error
  page.answers[`POST ${AT}/queries/${ID}/draft`] = (asked: Asked) =>
    ((asked.body as { base: number }).base === drafts.typed.edit ? take(asked) : refused(409, stale.code, stale.message, stale.hint ?? ''))
  await write(page, 'SELECT mine')
  drafts.typed = theirs
  await later(2000)
  const box = page.the('.unkept', '')
  expect(box.textContent).toContain('This query was typed on elsewhere too')
  expect([await sqlIn(page), await sqlIn(page, '.unkept .sql'), drafts.typed.sql]).toEqual(['SELECT mine', theirs.sql, theirs.sql])
  expect(page.the('section[aria-label=SQL]', '').textContent).toContain('Not kept')
  expect(asks()).toBe(true)
  await page.press('Alt+Y')
  expect([await sqlIn(page), drafts.typed.sql, page.all('.unkept').length]).toEqual(['SELECT mine', 'SELECT mine', 0])
  expect(document.activeElement).not.toBe(document.body)
  await page.press('Alt+Z')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual([theirs.sql, theirs.sql])

  await write(page, 'SELECT mine again')
  drafts.typed = { ...theirs, sql: 'SELECT theirs', edit: 9 }
  await later(2000)
  await page.press('Alt+N')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT theirs', 'SELECT theirs'])
  await page.press('Alt+Z')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT mine again', 'SELECT mine again'])
})
it('what another tab typed on shows here once nothing waits, and is said, with Undo', async () => {
  const drafts = drafting()
  const page = await edit({ ...drafts.answers, [ONE]: () => ({ ...said.query.orders, typed: drafts.typed }) })
  await write(page, 'SELECT mine')
  await later(2000)
  drafts.typed = { ...drafts.typed, sql: 'SELECT theirs', edit: 7 }
  await later(10_000)
  expect(await sqlIn(page)).toBe('SELECT theirs')
  expect(notice.value?.text).toBe('orders was typed on elsewhere, and that text shows now')
  await page.press('Alt+Z')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT mine', 'SELECT mine'])
  drafts.typed = { ...said.typed.none.typed, edit: 20 }
  await later(10_000)
  expect(await sqlIn(page)).toBe(sql)
  expect(notice.value?.text).toBe('The edit of orders was saved or thrown away elsewhere')
  await page.press('Alt+Z')
  expect(await sqlIn(page)).toBe('SELECT mine')
})
it('what another tab typed is no change of this one: Ctrl+Z does not come to it once its notice went', async () => {
  const { page, drafts, other } = await saving()
  await write(page, 'SELECT mine')
  await later(2000)
  other.types('SELECT theirs')
  await later(10_000)
  const first = notice.value?.undo
  other.types('SELECT theirs, and more')
  await later(10_000)
  // one whose text is gone by now is refused, and no press tries it again
  await expect(first?.back(async () => ({}))).rejects.toMatchObject({ code: 'EDITED_SINCE', over: true })
  hide()
  page.the('select', 'Showing').focus()
  await page.press('Ctrl+Z')
  expect(notice.value?.text).toBe('Nothing to undo in acme')
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT theirs, and more', 'SELECT theirs, and more'])
})

/** orders is open, and becomes another query (`replace`) that was saved under its name. */
async function replaced(status = 'archived', name = 'orders') {
  const [old, theirs] = [drafting(), drafting({ ...said.typed.none.typed, of: 'OTHER' }, 'OTHER')]
  const other = { ...said.query.orders, query: { ...said.query.orders.query, id: 'OTHER', rev: 1, latest: 1, sql: "SELECT 'theirs'" } }
  let isTheirs = false
  const page = await edit({ ...old.answers, ...theirs.answers,
    [ONE]: () => (isTheirs ? { ...other, typed: theirs.typed } : { ...said.query.orders, typed: old.typed }),
    [`POST ${ONE}/save`]: ({ body }: Asked) => ((body as { of: string }).of === (isTheirs ? 'OTHER' : ID) ? said.saved : refused(409, 'QUERY_REPLACED', 'the name `orders` is another query’s by now', 'Save it under another name.')),
  })
  const replace = () => { isTheirs = true; old.typed = { ...old.typed, status, name } }
  const box = () => page.the('.unkept', 'orders is another query now')
  return { page, old, theirs, replace, box }
}
it.each(['a save', 'the page’s own look'])('a text typed for a query whose name another one has now goes into none, and is kept beside it: found by %s', async (how) => {
  const { page, old, theirs, replace, box } = await replaced()
  await write(page, 'SELECT mine')
  if (how !== 'a save') await later(2000)
  replace()
  if (how === 'a save') await page.press('Ctrl+S')
  else await later(10_000)
  expect(page.of('/save', 'POST').map(({ body }) => (body as { of: string }).of)).toEqual(how === 'a save' ? [ID] : [])
  expect(box().textContent).toContain('was renamed or archived')
  expect([await sqlIn(page, '.unkept .sql'), await sqlIn(page, 'section[aria-label=SQL] .sql')]).toEqual(['SELECT mine', "SELECT 'theirs'"])
  expect(page.text).not.toContain('edited, not saved')
  await later(2000)
  expect([old.typed.sql, theirs.typed.sql]).toEqual(['SELECT mine', null])
  expect(box().textContent).toContain('Kept as its draft')
  // an edit of the one that shows is a draft of that one
  const editor = await editorOf(page, 'section[aria-label=SQL] .sql')
  editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: 'SELECT new' }, userEvent: 'input.type' })
  await later(2000)
  expect([old.typed.sql, theirs.typed.sql]).toEqual(['SELECT mine', 'SELECT new'])
})
it.each(['', 'SELECT more'])('it is saved under a new name with its draft, and Undo has it back, unless that one has an edit by then: %j', async (more) => {
  const { page, old, replace } = await replaced()
  await write(page, 'SELECT mine')
  await later(2000)
  replace()
  await later(10_000)
  await page.press('Alt+N')
  page.answers[`POST ${AT}/query/days/save`] = refused(409, 'QUERY_EXISTS', 'there is a query `days` here already', 'Pick another name.')
  await page.fill('Its name', 'days')
  await page.press('Enter')
  expect(page.the('dialog', '').textContent).toContain('there is a query `days` here already')
  page.answers[`POST ${AT}/query/mine/save`] = () => { old.typed = { ...said.typed.none.typed, edit: old.typed.edit + 1 }; return { ...said.saved, id: 'MINE', rev: 1, latest: 1, ...undoneBy() } }
  const its = drafting({ ...said.typed.none.typed, of: 'MINE' }, 'MINE')
  Object.assign(page.answers, its.answers, { [`${AT}/query/mine`]: () => ({ ...said.query.orders, query: { ...said.query.orders.query, id: 'MINE', name: 'mine' }, typed: its.typed }) })
  await later(400) // two quick presses are one
  await page.fill('Its name', 'mine')
  await page.press('Enter')
  expect(page.of('/query/mine/save', 'POST').map(({ body }) => body)).toEqual([{ sql: 'SELECT mine', engine: 'sqlite', after: 0, draft: ID, ...SENT }])
  expect([window.location.pathname, page.all('dialog'), notice.value?.text]).toEqual(['/l/acme/queries/mine', [], 'Saved mine as rev 1'])
  if (more) {
    await write(page, more)
    await page.press('Alt+Z')
    expect([page.of('/changes/RUN1/undo', 'POST'), notice.value?.text, await sqlIn(page)]).toEqual([[], 'Not undone: Saved mine as rev 1', more])
    return
  }
  await page.press('Alt+Z')
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  expect(notice.value?.hint).toBe('mine is archived. The orders of before has your text as its draft again: Queries lists it.')
  expect([old.typed.sql, window.location.pathname]).toEqual(['SELECT mine', '/l/acme/queries'])
})
it('a press that takes the text of another query from the page gives the focus to the one that shows', async () => {
  const { page, replace } = await replaced()
  await write(page, 'SELECT mine')
  await later(2000)
  replace()
  await later(10_000)
  page.button('Discard it').focus()
  await page.click(page.button('Discard it'))
  expect([page.all('.unkept'), document.activeElement?.closest('section')?.getAttribute('aria-label')]).toEqual([[], 'SQL'])
})
it('it is discarded on request, with Undo, and one that has another name now is gone on with there', async () => {
  const { page, old, replace, box } = await replaced('active', 'orders.old')
  await write(page, 'SELECT mine')
  await later(2000)
  replace()
  await later(10_000)
  expect(box().textContent).toContain('is called orders.old')
  expect(page.link('Go on with it in orders.old').getAttribute('href')).toBe('/l/acme/queries/orders.old')
  await page.press('Alt+L')
  expect([page.all('.unkept'), old.typed.sql]).toEqual([[], null])
  await page.press('Alt+Z')
  expect([await sqlIn(page, '.unkept .sql'), old.typed.sql]).toEqual(['SELECT mine', 'SELECT mine'])
})
it('a query that another one takes the name of says so when nothing was typed too', async () => {
  const { page, replace } = await replaced()
  replace()
  await later(10_000)
  expect([notice.value?.text, page.all('.unkept')]).toEqual(['orders is another query now', []])
})
it.each(['Send it now', 'Discard the edit'])('%s goes from the page once it is done, and the focus goes to the text', async (name) => {
  const drafts = drafting()
  const busy = { [`POST ${AT}/queries/${ID}/draft`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') }
  const page = await edit({ ...drafts.answers, ...(name === 'Send it now' ? busy : {}) })
  await write(page, 'SELECT 1')
  await later(2000)
  Object.assign(page.answers, drafts.answers)
  page.button(name).focus()
  await page.click(page.button(name))
  expect([page.all('.unkept'), document.activeElement?.closest('section')?.getAttribute('aria-label')]).toEqual([[], 'SQL'])
  expect(document.activeElement?.closest('.sql')).toBeTruthy()
})
/** orders, of which each save drops the draft, and its Undo has rev 2 as the latest again. */
async function saving() {
  const drafts = drafting()
  const is = { saved: null as string | null, runs: [] as Run[] }
  const page = await edit({ ...drafts.answers, [`${AT}/changes`]: () => ({ changes: is.runs.map((run) => ({ ...run, about: 'orders' })) }),
    [ONE]: () => ({ ...said.query.orders, typed: drafts.typed, ...(is.saved === null ? {} : { query: { ...said.query.orders.query, rev: 3, latest: 3, sql: is.saved } }) }),
    [`POST ${ONE}/save`]: ({ body }: Asked) => {
      is.saved = (body as { sql: string }).sql
      drafts.typed = { ...said.typed.none.typed, edit: drafts.typed.edit + 1 }
      const made = undoneBy(() => { Object.assign(is, { saved: null, runs: [] }); return {} }, { operation: 'query.save' })
      is.runs = made.runs_made
      return { ...said.saved, rev: 3, latest: 3, new: true, ...made }
    } })
  /** Another tab types on, or saves what is typed. */
  const other = {
    types: (text: string) => { drafts.typed = { ...drafts.typed, sql: text, after: 3, rev: 3, edit: drafts.typed.edit + 1, typed_at: '2026-12-22T15:00:00Z' } },
    saves: () => { is.saved = drafts.typed.sql; drafts.typed = { ...said.typed.none.typed, edit: drafts.typed.edit + 1 } },
  }
  return { page, drafts, is, other }
}
it('a save drops the draft, and Undo has the revision before it and the edit back', async () => {
  const { page, drafts } = await saving()
  await write(page, 'SELECT 1')
  await later(2000)
  await page.press('Ctrl+S')
  expect(notice.value).toMatchObject({ text: 'Saved orders as rev 3', hint: 'Rev 2 is kept, and what used it still has it.' })
  expect(page.of('/save', 'POST')[0]?.body).toMatchObject({ after: 2, base: 1, number: 3, writer: (page.of('/draft', 'POST')[0]?.body as { writer: string }).writer })
  expect(page.text).not.toContain('edited, not saved')
  await page.press('Alt+Z')
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  expect(notice.value).toMatchObject({ text: 'Undone: Saved orders as rev 3', hint: null })
  expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT 1', 'SELECT 1'])
  expect(page.text).toContain('Edited from rev 2, not saved')
  await later(10_000)
  expect(page.text).toContain('edited, not saved')
  expect(page.all('.changed-since')).toEqual([])
})
const STAYS = 'What was typed since is still the edit of orders. The text that was saved is its rev 3.'
describe('Undo of a save takes back the save alone while a further edit waits', () => {
  it.each([['before it was sent', 0], ['once it is kept', 2000]])('that was typed here, %s', async (_, wait) => {
    const { page, drafts, is } = await saving()
    await write(page, 'SELECT 1')
    await page.press('Ctrl+S')
    await write(page, 'SELECT 2')
    await later(wait)
    await page.press('Alt+Z')
    expect([is.saved, notice.value?.text, notice.value?.hint]).toEqual([null, 'Undone: Saved orders as rev 3', STAYS])
    await later(10_000)
    expect([await sqlIn(page), drafts.typed.sql]).toEqual(['SELECT 2', 'SELECT 2'])
    expect(page.the('.changed-since', '').textContent).toContain('Rev 2 is the latest now')
  })
  it.each([['before this one heard of it', 0], ['once it shows here', 10_000]])('that was typed in another tab, %s', async (_, wait) => {
    const { page, drafts, is, other } = await saving()
    await write(page, 'SELECT 1')
    await page.press('Ctrl+S')
    other.types('SELECT theirs')
    await later(wait)
    if (wait) { // its notice went by then, and a text has a Ctrl+Z of its own
      page.the('select', 'Showing').focus()
      await page.press('Ctrl+Z')
    } else await page.press('Alt+Z')
    expect([is.saved, notice.value?.text, notice.value?.hint]).toEqual([null, 'Undone: Saved orders as rev 3', STAYS])
    await later(10_000)
    expect([await sqlIn(page), drafts.typed.sql, page.all('.unkept')]).toEqual(['SELECT theirs', 'SELECT theirs', []])
  })
  it('that comes while it is undone', async () => {
    const { page, drafts, other } = await saving()
    await write(page, 'SELECT 1')
    await page.press('Ctrl+S')
    let isAsked = false
    page.answers[`${AT}/queries/${ID}/typed`] = () => {
      const now = { typed: drafts.typed }
      if (!isAsked) other.types('SELECT theirs') // right after the answer
      isAsked = true
      return now
    }
    page.answers[`POST ${AT}/queries/${ID}/draft`] = refused(409, said.typed.stale.error.code, said.typed.stale.error.message, said.typed.stale.error.hint ?? '')
    await page.press('Alt+Z')
    expect(notice.value).toMatchObject({ text: 'Undone: Saved orders as rev 3' })
    expect(page.the('.unkept', '').textContent).toContain('was typed on elsewhere too')
    expect([await sqlIn(page, 'section[aria-label=SQL] .sql'), drafts.typed.sql]).toEqual(['SELECT 1', 'SELECT theirs'])
  })
})
it('an edit that another tab saved is no draft any more, and has no Undo of its own here', async () => {
  const { page, other } = await saving()
  await write(page, 'SELECT 1')
  await later(2000)
  other.saves()
  await later(10_000)
  expect(notice.value).toMatchObject({ text: 'orders was saved elsewhere: this text is its rev 3' })
  expect(notice.value?.undo).toBeUndefined()
  expect([await sqlIn(page), page.text.includes('edited, not saved')]).toEqual(['SELECT 1', false])
})
it('a discard that is refused leaves the edit, and says why', async () => {
  const page = await edit({ [`POST ${AT}/queries/${ID}/draft`]: ({ body }: Asked) => ('discard' in (body as object) ? refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') : said.typed.drafted) })
  await write(page, 'SELECT 1')
  await later(2000)
  await page.press('Alt+L')
  expect(notice.value).toMatchObject({ failed: true, text: 'the level is busy' })
  expect(await sqlIn(page)).toBe('SELECT 1')
})
it('an edit typed back to what is saved is no edit', async () => {
  const page = await edit()
  await write(page, 'SELECT 1')
  await write(page, sql)
  expect(page.text).not.toContain('edited, not saved')
})
it('an earlier revision’s text is an edit though it is typed back at once, before the latest is there', async () => {
  let isSlow = false
  const page = await edit({ [ONE]: (asked: Asked) => (isSlow && asked.query.rev !== '1' ? new Promise(() => {}) : query(asked)) }, '/l/acme/queries/orders?rev=1')
  isSlow = true
  const earlier = said.earlier.query.sql ?? ''
  await write(page, `${earlier} `)
  await write(page, earlier)
  expect(await sqlIn(page)).toBe(earlier)
  expect(page.text).toContain('edited, not saved')
})
it('an earlier revision is read, made the latest again, or edited', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: () => ({ ...said.saved, rev: 1, latest: 1, new: false, ...undoneBy() }) }, '/l/acme/queries/orders?rev=1')
  expect(await sqlIn(page)).toBe(said.earlier.query.sql)
  expect(page.text).toContain('Not the latest text.')
  await page.press('Alt+W')
  expect(page.of('/save', 'POST')[0]?.body).toEqual({ sql: said.earlier.query.sql, engine: 'sqlite', after: 2, of: ID })
  expect(window.location.search).toBe('')
  expect(notice.value?.text).toBe('Rev 1 of orders is the latest now')
  await page.press('Alt+Z') // the one that was the latest is again
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
})
it('an edit that says what an earlier revision has makes that one the latest', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: () => ({ ...said.saved, rev: 1, latest: 1, new: false, ...undoneBy() }) })
  await write(page, said.earlier.query.sql ?? '')
  await page.press('Ctrl+S')
  expect(notice.value?.text).toBe('Rev 1 of orders has this text already, and is the latest now')
  expect(notice.value?.undo).toBeDefined()
})
it('an edit back to the text that is the latest makes nothing, and there is nothing to take back', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: { ...said.saved, rev: 2, latest: 2, new: false } })
  await write(page, `${sql} `)
  await page.press('Ctrl+S')
  expect(notice.value?.text).toBe('Rev 2 of orders has this text already')
  expect(notice.value?.undo).toBeUndefined()
})
it('an edit of an earlier revision goes on while the address follows', async () => {
  const page = await edit({}, '/l/acme/queries/orders?rev=1')
  await write(page, 'SELECT 1')
  expect(window.location.search).toBe('')
  expect(page.text).toContain('Edited from rev 1')
  await write(page, 'SELECT 1, 2')
  expect(await sqlIn(page)).toBe('SELECT 1, 2')
  await page.fill('Showing', '1') // the edit is kept while another text is looked at
  expect(await sqlIn(page)).toBe(said.earlier.query.sql)
  expect(await isFixed(page)).toBe(true)
  await page.fill('Showing', 'edited')
  expect(await sqlIn(page)).toBe('SELECT 1, 2')
})
it('a query is renamed, and Undo gives it its name back', async () => {
  const page = await edit({ [`POST ${ONE}/rename`]: () => ({ name: 'sales', ...undoneBy() }), [`${AT}/query/sales`]: said.query.orders })
  await page.press('F2')
  await page.fill('The new name', 'sales')
  await page.press('Enter')
  expect(page.of('/orders/rename', 'POST')[0]?.body).toEqual({ to: 'sales' })
  expect(window.location.pathname).toBe('/l/acme/queries/sales')
  await page.press('Alt+Z')
  expect(page.of('/changes/RUN1/undo', 'POST')).toHaveLength(1)
  expect(window.location.pathname).toBe('/l/acme/queries/orders')
})
it('a letter after Enter goes on in the new name of a query, also on its page under the one it got', async () => {
  const slow = async () => { await new Promise((ok) => setTimeout(ok, 500)); return { name: 'sales', ...undoneBy() } }
  const { query, ...rest } = said.query.orders
  const page = await edit({ [`POST ${ONE}/rename`]: slow, [`${AT}/query/sales`]: { ...rest, query: { ...query, name: 'sales' } } })
  await page.press('F2')
  await page.fill('The new name', 'sales')
  await page.press('Enter')
  await page.fill('The new name', 'sales_all')
  await later(600)
  const its = page.the('dialog input', '') as HTMLInputElement
  expect([window.location.pathname, its.value, document.activeElement === its]).toEqual(['/l/acme/queries/sales', 'sales_all', true])
  expect(page.the('dialog', '').textContent).toContain('Rename sales')
  expect(page.the('.notice', '').textContent).toContain('Renamed orders to sales')
})
it('a query says which pipelines run it, and again before it is renamed', async () => {
  const uses = { pipelines: [{ id: 'P', name: 'daily', reads: ['db'], writes: [], through: [] }], may: [], contracts: [], queries: [], said: ['One pipeline uses it: `daily` runs it in step db.'] }
  const page = await edit({ [`${AT}/pipelines/uses`]: uses, [`POST ${ONE}/rename`]: () => ({ name: 'sales' }) })
  expect(page.of('/pipelines/uses').map(({ query }) => query)).toEqual([{ query: 'orders' }])
  expect(page.the('ul', 'Pipelines that use this query').textContent).toContain('daily runs it in step db')
  let found: (answer: object) => void = () => undefined
  page.answers[`${AT}/pipelines/uses`] = () => new Promise((done) => { found = done })
  await page.press('F2')
  await page.fill('The new name', 'sales')
  await page.press('Enter') // before anybody could know
  expect(page.of('/orders/rename', 'POST')).toEqual([])
  expect(page.the('dialog button', 'Rename').textContent).toContain('Looking for the pipelines')
  found(uses)
  await settled()
  expect(page.the('dialog [role=alert]', '').textContent).toBe('One pipeline uses it: `daily` runs it in step db. A pipeline that runs it fails until it has the new name.')
  await page.press('Enter')
  expect(page.of('/orders/rename', 'POST')).toHaveLength(1)
})
it('a query whose pipelines can’t be looked up says so, and is renamed all the same', async () => {
  const page = await edit({ [`${AT}/pipelines/uses`]: refused(500, 'CATALOG_CORRUPT', 'the pipelines are damaged', 'Restore them.'), [`POST ${ONE}/rename`]: () => ({ name: 'sales' }) })
  expect(page.text).toContain('Which pipelines use it is not known')
  expect(page.text).not.toContain('No pipeline runs it')
  await page.press('F2')
  expect(page.the('dialog [role=alert]', '').textContent).toContain('Whether a pipeline uses it is not known: the pipelines are damaged.')
  expect(page.text.split('the pipelines are damaged')).toHaveLength(3) // the page behind it says so, and the question, each once
  await page.fill('The new name', 'sales')
  await page.press('Enter')
  expect(page.of('/orders/rename', 'POST')).toHaveLength(1)
})
it.each([
  ['renamed', { name: 'orders_every', status: 'active' }, ['This query is called orders_every now', 'What you typed is kept with it, and shows there.']],
  ['archived', { name: 'orders', status: 'archived' }, ['This query is not here any more', 'It was archived: its artifact page says more.']],
  ['put in the trash', null, ['This query is not here any more', 'It was renamed, archived or superseded, or it is of another level.', 'personal:orders']],
])('a query that a terminal has %s says what became of it', async (_, now, says) => {
  let here = true
  const { id } = said.query.orders.query
  const page = await edit({
    [ONE]: () => (here ? said.query.orders : refused(404, 'QUERY_NOT_FOUND', 'there is no query `orders`', 'Did you mean personal:orders?')),
    [`/api/levels/acme/artifacts/${id}`]: () => (now ? { ...REAL.starts.page, artifact: { ...REAL.starts.page.artifact, id, ...now } } : refused(404, 'ARTIFACT_NOT_FOUND', 'there is none', 'Look.')),
  })
  await write(page, 'SELECT 1')
  here = false
  await later(15_000)
  for (const one of says) expect(page.text).toContain(one)
  expect(page.text.includes('personal:orders')).toBe(!now) // nothing is guessed of one that is known
  expect(page.all<HTMLAnchorElement>('a.button.main').map((link) => link.getAttribute('href'))).toEqual(now?.status === 'active' ? ['/l/acme/queries/orders_every'] : [])
})
it('a query that is gone leaves its edited text to be copied', async () => {
  let here = true
  const page = await edit({ [ONE]: () => (here ? said.query.orders : refused(404, 'QUERY_NOT_FOUND', 'there is no query `orders`', 'See them: toft query list')) })
  await write(page, 'SELECT 1')
  here = false
  await later(15_000)
  expect(page.text).toContain('This query is not here any more')
  const copied = vi.fn(async () => undefined)
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
  expect(page.text).toContain('What you typed is kept with it')
  await page.click(page.button('Copy the edited text'))
  expect(copied).toHaveBeenCalledWith('SELECT 1')
})

it('personal’s query is read-only in a tenant, under its prefix', async () => {
  const page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: said.query['personal:days'] })
  expect(page.the('h1', '').textContent).toBe('personal:days')
  expect(page.text).toContain('Personal · read-only in acme.')
  expect(page.link('Open in Personal').getAttribute('href')).toBe('/l/personal/queries/days')
  expect([await nameOf(page), await isFixed(page)]).toEqual(['The SQL of personal:days', true])
  expect(page.button('Rename…').getAttribute('aria-disabled')).toBe('true')
  expect(page.button('Use here').getAttribute('aria-disabled')).toBeNull()
  expect(page.all('button').map((button) => button.textContent).join()).not.toMatch(/Run|Save/)
})
const ARCHIVED = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
it('nothing of an archived tenant’s query can be changed, and it can be run', async () => {
  const { page } = await runs(said.rows.opened, { '/api/start': ARCHIVED })
  expect(await isFixed(page)).toBe(true)
  expect(page.button('Rename…').getAttribute('aria-disabled')).toBe('true')
  expect(cells(page)).toHaveLength(3)
})
it('an archived tenant’s query has its draft to read, and nothing of it is changed or sent', async () => {
  const page = await edit({ '/api/start': ARCHIVED, [ONE]: said.typed.query })
  expect([await sqlIn(page), await isFixed(page)]).toEqual([said.typed.some.typed.sql, true])
  expect(page.text).toContain('edited, not saved')
  expect(page.button('Discard the edit').getAttribute('aria-disabled')).toBe('true')
  await page.fill('Rows at a time', '200')
  await later(30_000)
  expect(page.asked.filter(({ method, path }) => method === 'POST' && !/\/(binds|visit)$/.test(path))).toEqual([])
})
it('an edit that its tenant’s archive kept out goes once the tenant is back', async () => {
  const drafts = drafting()
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: refused(409, 'TENANT_ARCHIVED', 'tenant ‘acme’ is archived', 'toft tenant unarchive acme') })
  await write(page, 'SELECT 1')
  start.value = ARCHIVED
  await later(2000)
  expect(page.the('.unkept', '').textContent).toContain('archived')
  Object.assign(page.answers, drafts.answers)
  start.value = START
  await settled()
  expect([drafts.typed.sql, page.all('.unkept').length]).toEqual(['SELECT 1', 0])
})
it('of two texts none is picked while their tenant is archived', async () => {
  const drafts = drafting()
  const stale = said.typed.stale.error
  const page = await edit({ ...drafts.answers, [`POST ${AT}/queries/${ID}/draft`]: refused(409, stale.code, stale.message, stale.hint ?? '') })
  await write(page, 'SELECT mine')
  drafts.typed = said.typed.some.typed
  await later(2000)
  const asked = page.of('/draft', 'POST').length
  start.value = ARCHIVED
  await settled()
  expect(['Go on with mine', 'Go on with the other'].map((name) => page.button(name).getAttribute('aria-disabled'))).toEqual(['true', 'true'])
  await page.press('Alt+Y')
  expect([page.of('/draft', 'POST').length, page.all('.unkept').length]).toEqual([asked, 1])
})
it('an archived tenant with no runtime for a query says so on Run, before it is pressed', async () => {
  const refusal = { code: 'TENANT_ARCHIVED', message: 'there is no runtime for it yet, and tenant ‘acme’ is archived', hint: 'toft tenant unarchive acme' }
  const page = await edit({ ...served(said.rows.opened).answers, '/api/start': ARCHIVED, [`${AT}/queries/ready`]: { refused: refusal } })
  expect(page.of('/queries/ready').map(({ query }) => query)).toEqual([{ profile: 'app' }])
  const button = page.button('Run')
  expect(button.getAttribute('aria-disabled')).toBe('true')
  expect(page.text).toContain('there is no runtime for it yet, and tenant ‘acme’ is archived (toft tenant unarchive acme)')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
  await page.fill('Profile', 'app-prod') // each has its own database
  expect(page.of('/queries/ready').at(-1)?.query).toEqual({ profile: 'app-prod' })
  start.value = START
  await settled()
  expect(button.getAttribute('aria-disabled')).not.toBe('true')
})
it('of a tenant that is not archived nobody asks whether it has a runtime: a run makes one', async () => {
  const page = await edit()
  expect(page.of('/queries/ready')).toEqual([])
})
it('as its tenant is archived, the rows and an edit stay, and the next batch comes', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  await write(page, 'SELECT 5')
  start.value = ARCHIVED
  await settled()
  expect([await sqlIn(page), await isFixed(page)]).toEqual(['SELECT 5', true])
  expect(page.button('Save as rev 3').getAttribute('aria-disabled')).toBe('true')
  cursor.now = said.rows.done
  await page.press('Alt+M')
  await later(500)
  expect(cells(page)).toHaveLength(6)
  expect(page.button('Run the edit').getAttribute('aria-disabled')).not.toBe('true')
})

// -- its revisions ------------------------------------------------------------------------------

it('the revisions are listed, and any two are compared line by line', async () => {
  const page = await edit({ [`${ONE}/diff`]: said.diff }, '/l/acme/queries/orders?tab=revisions')
  const listed = page.all('.revisions li').map((one) => (one.textContent ?? '').replace(/\s+/g, ' '))
  expect(listed).toHaveLength(2)
  expect(listed[0]).toContain('1 line added, 1 removed')
  expect(page.of('/diff')[0]?.query).toEqual({ a: '1', b: '2' })
  expect(page.all('.changes .is-added').map((line) => line.textContent)).toEqual(['1+addedSELECT id, region, note, amount'])
  expect(page.all('.changes .is-removed').map((line) => line.textContent)).toEqual(['1−removedSELECT id, region, note'])
  await page.fill('From', '2')
  await page.fill('To', '1')
  expect(page.of('/diff').at(-1)?.query).toEqual({ a: '2', b: '1' })
  await page.fill('To', '2')
  expect(page.text).toContain('The same text.')
})
it('an edit is compared with the latest text before it is saved, with no run', async () => {
  const page = await edit({ [`POST ${ONE}/compare`]: said.compared })
  await write(page, `${sql}LIMIT 5\n`)
  await page.press('Alt+W')
  expect(page.of('/compare', 'POST').map(({ body }) => body)).toEqual([{ rev: '2', sql: `${sql}LIMIT 5\n` }])
  expect(page.the('.changes .is-added', 'LIMIT 5')).toBeTruthy()
  expect(page.text).toContain('The edited text, not saved')
  expect(window.location.href).not.toContain('LIMIT')
  expect(document.activeElement).toBe(page.link('Revisions')) // what had the focus shows no more
})

// -- its rows -----------------------------------------------------------------------------------

const CURSOR = `${AT}/cursors/C`
const told = (state: string, more: Partial<Told> = {}): Told => ({ state, how: null, idle_s: 480, error: null, run_id: null, read: null, dates: [], batches: 0, rows: 0, batch: null, ...more })
/** A cursor on the server: what it says next is `now`. */
function served(first: Told | Told[]) {
  const answers = Array.isArray(first) ? first : [first]
  const cursor = { now: answers[0] as Told }
  return {
    cursor,
    answers: {
      [`POST ${ONE}/rows`]: { ...said.begun, started: 'C' },
      [CURSOR]: () => { cursor.now = answers.shift() ?? cursor.now; return cursor.now },
      [`POST ${CURSOR}/next`]: {}, [`POST ${CURSOR}/end`]: {}, ...binds,
    } as Answers,
  }
}
async function runs(first: Told | Told[] = said.rows.opened, more: Answers = {}) {
  const { cursor, answers } = served(first)
  const page = await edit({ ...answers, ...more })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await later(200)
  return { page, cursor }
}
const cells = (page: ShownPage) => page.all('.grid-row').map((row) => [...row.querySelectorAll('[role=gridcell]')].map((cell) => cell.textContent?.trim()))

it('the library beside a query asks for the last runs again once a run of this page is known', async () => {
  const { page, cursor } = await runs({ ...said.rows.opened, state: 'opening', batch: null, batches: 0, run_id: null })
  beside.value = { level: 'acme', place: '/l/acme/queries' }
  await later(3000)
  expect(page.of('/queries/last')).toHaveLength(1)
  cursor.now = said.rows.opened
  await later(3000)
  expect(page.of('/queries/last')).toHaveLength(2)
  await later(60_000)
  expect(page.of('/queries/last')).toHaveLength(2)
})
it('a run takes a profile, a value for each bind and a size, and shows the first batch', async () => {
  const { page } = await runs()
  const [{ body }] = page.of('/rows', 'POST') as [Asked]
  expect(body).toEqual({ profile: 'app', size: 200, binds: [{ name: 'region', kind: 'text', value: 'EU' }], seen: 2, of: ID, once: expect.any(String) })
  expect(cells(page)[1]?.[0]).toBe('9007199254740993')
  expect(page.text).toContain('The first 3 rows')
  expect(page.text).toContain('There are more. The cursor stays open while you are on this page')
})
it('a run of an earlier revision asks for that one, and one of the latest says that it was the latest', async () => {
  const { answers } = served(said.rows.opened)
  const page = await edit(answers, '/l/acme/queries/orders?rev=1')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  const body = () => page.of('/rows', 'POST').at(-1)?.body as Record<string, unknown>
  expect([body().rev, body().seen]).toEqual([1, undefined])
})
const REMEMBER = `/queries/${ID}/remember`
it('the profile, the rows at a time and how each value is typed are kept with the query, and no value is', async () => {
  const page = await edit()
  await page.fill('What :region is', 'number')
  await page.fill(':region', '4711')
  await page.fill('Rows at a time', '50')
  await page.fill('Profile', 'app-prod')
  await settled()
  expect(page.of(REMEMBER, 'POST').map(({ body }) => body)).toEqual([
    { profile: null, size: 200, kinds: { region: 'number' } }, { profile: null, size: 50, kinds: { region: 'number' } },
    { profile: 'app-prod', size: 50, kinds: { region: 'number' } },
  ])
  await page.fill('What :region is', 'null') // a value itself
  await settled()
  expect(page.of(REMEMBER, 'POST')).toHaveLength(3)
  expect(JSON.stringify([page.asked, { ...localStorage }, { ...sessionStorage }, window.location.href])).not.toContain('4711')
})
it('a page that is opened anew runs with what the query was run with last', async () => {
  const page = await edit({ [ONE]: said.typed.query })
  expect([field(page, 'Profile').value, field(page, 'Rows at a time').value]).toEqual(['app-prod', '50'])
  await write(page, 'SELECT :region, :day')
  await later(400)
  expect([field(page, 'What :region is').value, field(page, 'What :day is').value, field(page, ':day').type]).toEqual(['text', 'date', 'date'])
  expect(page.of(REMEMBER, 'POST')).toEqual([])
})
it('how a value is typed is kept while its bind is not in the text for a moment', async () => {
  const page = await edit({ [ONE]: said.typed.query }) // the saved text has no :day, which a run had as a date
  await page.fill('Rows at a time', '500')
  await settled()
  expect(page.of(REMEMBER, 'POST').at(-1)?.body).toEqual({ profile: 'app-prod', size: 500, kinds: { region: 'text', day: 'date' } })
})
it('the profile a query was run with is said when it is there no more, and no other takes its place', async () => {
  const gone = { ...said.typed.query, profiles: said.query.orders.profiles.slice(0, 1) }
  const page = await edit({ ...served(said.rows.opened).answers, [ONE]: gone })
  expect(page.the('section[aria-label="Run it"]', '').textContent).toContain('It ran with app-prod last, which is not offered here any more')
  expect(field(page, 'Profile').value).toBe('')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
  await page.fill('Profile', 'app')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')[0]?.body).toMatchObject({ profile: 'app' })
  expect(page.of(REMEMBER, 'POST').at(-1)?.body).toMatchObject({ profile: 'app' })
})
it('what a run was given is kept, also when nothing was changed for it', async () => {
  const { page } = await runs()
  expect(page.of(REMEMBER, 'POST').map(({ body }) => body)).toEqual([{ profile: 'app', size: 200, kinds: { region: 'text' } }])
  await page.press('Ctrl+Enter')
  expect(page.of(REMEMBER, 'POST')).toHaveLength(1)
})
it('the values are there when their reader comes back to the query, and in no other level or query', async () => {
  const page = await edit({ [`${AT}/query/other`]: { ...said.query.orders, query: { ...said.query.orders.query, name: 'other', id: 'OTHER' } } })
  await page.fill(':region', 'EU')
  await page.click(page.the('.crumbs a', 'Queries'))
  await page.click(page.link('orders'))
  expect(field(page, ':region').value).toBe('EU')
  await page.click(page.the('.crumbs a', 'Queries'))
  await page.click(page.link('other'))
  expect(field(page, ':region').value).toBe('')
})
it('a date offers today and yesterday, on the reader’s own calendar', async () => {
  const page = await edit()
  await page.fill('What :region is', 'date')
  await page.click(page.button('Yesterday'))
  expect(field(page, ':region').value).toBe('2026-12-21')
  await page.click(page.button('Today'))
  expect(field(page, ':region').value).toBe('2026-12-22')
  await page.fill('What :region is', 'text')
  expect(page.all('button').map(({ textContent }) => textContent).join()).not.toContain('Today')
})
it('what a run is given that can’t be kept is said, and the run goes on', async () => {
  const { page } = await runs(said.rows.opened, { [`POST ${AT}${REMEMBER}`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') })
  expect(page.the('section[aria-label="Run it"]', '').textContent).toContain('This is not kept with the query: the level is busy')
  page.answers[`POST ${AT}${REMEMBER}`] = () => { throw new TypeError('Failed to fetch') }
  await page.click(page.button('Run'))
  expect(page.the('section[aria-label="Run it"]', '').textContent).toContain('This may be kept with the query or not: the connection broke')
  expect(cells(page)).toHaveLength(3)
})
it('a null, an empty text and a cut text each show as what they are', async () => {
  const rows: Cell[][] = [[null, ''], ['null', 'two\nlines'], ['١٢', { cut: 'long', size: 9000 }]]
  const columns = [{ name: 'a', type: 'large_string', kind: 'text' }, { name: 'b', type: 'large_string', kind: 'text' }]
  const { page } = await runs(told('open', { batches: 1, rows: 3, batch: { number: 1, columns, rows } }), { [`POST ${CURSOR}/cells`]: { texts: ['long, and all of it'] } })
  expect(cells(page)).toEqual([['null', "''"], ['null', 'two ⏎ lines'], ['١٢', 'long…']])
  expect(page.all('.is-none').map((cell) => cell.textContent?.trim())).toEqual(['null']) // the text `null` is none
  const grid = page.the('[role=grid]', '')
  grid.focus()
  await page.press('Ctrl+End')
  await page.press('Enter')
  expect(page.of('/cells', 'POST').map(({ body }) => body)).toEqual([{ cells: [[1, 2, 1]] }])
  expect(page.the('dialog', 'b, row 3').textContent).toContain('long, and all of it')
})
it('Ctrl+C copies the whole value of a cell', async () => {
  const { page } = await runs(said.rows.opened, { [`POST ${CURSOR}/cells`]: said.cells })
  const copied: string[] = []
  vi.stubGlobal('navigator', { ...navigator, clipboard: { write: async ([item]: ClipboardItem[]) => { copied.push(await (await item?.getType('text/plain'))?.text() ?? '') } } })
  page.the('[role=grid]', '').focus()
  await page.press('ArrowDown')
  await page.press('Ctrl+C')
  await page.press('ArrowRight')
  await page.press('ArrowRight')
  await page.press('Ctrl+C')
  expect(copied).toEqual(['9007199254740993', said.cells.texts[0]])
})

describe('a query over the lakes', () => {
  const its = said.over_lakes
  const OVER = `${AT}/query/of_a_region`
  const NAMES = { left: 0, lost: 0, over: 0, mark: 'M', tables: [{ lake: 'sales', name: 'orders', columns: [['id', 'int64'], ['region', 'string']] }] }
  /** Its page, its bind given and its rows asked for, when it is to `run`. */
  async function over(more: Answers = {}, run = true) {
    const page = await edit({
      [OVER]: its.query, [`POST ${OVER}/rows`]: { ...said.begun, started: 'C' }, [`${AT}/cursors/C`]: its.rows, [`${AT}/scratch/names`]: NAMES,
      ...drafting(its.query.typed as Typed, its.query.query.id).answers,
      [`POST ${AT}/queries/binds`]: ({ body }: Asked) => ({ binds: ((body as { sql: string }).sql.match(/\$\w+/g) ?? []).map((name) => name.slice(1)) }), ...more,
    }, '/l/acme/queries/of_a_region')
    await editorOf(page)
    if (!run) return page
    await page.fill('$region', 'US')
    await page.press('Ctrl+Enter')
    await later(200)
    return page
  }
  const ROWS = ['/of_a_region/rows', 'POST'] as const
  it('says so where a profile stands, and runs with none', async () => {
    const page = await over()
    const card = page.the('section', 'Run it')
    expect(card.textContent).toMatch(/Runs on\s*The lakes of acme/)
    expect([...card.querySelectorAll('select')].map((one) => one.getAttribute('aria-label'))).toEqual(['What $region is', 'Rows at a time'])
    for (const none of ['profile', 'the database']) expect(card.textContent).not.toContain(none)
    expect(page.of(...ROWS).map(({ body }) => body)).toEqual([{
      profile: null, size: 200, binds: [{ name: 'region', kind: 'text', value: 'US' }], seen: 1, of: its.query.query.id, once: expect.any(String),
    }])
    expect(cells(page)).toEqual([['2']])
    expect(page.text).toContain('the lakes of acme, rev 1')
    expect(page.text).toContain('sales.orders@0 (the newest then)')
  })
  it('runs as it is edited, with the binds that DuckDB has of it', async () => {
    const page = await over({}, false)
    const edited = 'SELECT id FROM sales.orders WHERE region = $shop'
    await write(page, edited)
    await later(400)
    expect(page.of('/queries/binds', 'POST').at(-1)?.body).toEqual({ sql: edited, engine: 'lakes' })
    await page.fill('$shop', 'EU')
    await page.press('Ctrl+Enter')
    await later(200)
    expect(page.of(...ROWS).at(-1)?.body).toEqual({ profile: null, size: 200, binds: [{ name: 'shop', kind: 'text', value: 'EU' }], sql: edited, once: expect.any(String) })
  })
  it('is offered the lakes’ tables as it is typed, and not a profile’s', async () => {
    const page = await over({}, false)
    expect(page.of('/scratch/names')).toHaveLength(1)
    expect(page.of('/names/').length).toBe(0)
    expect(page.text).toContain('Names of 1 lake table')
    const editor = await editorOf(page)
    expect(editor.contentDOM.querySelector('.sql-bind')?.textContent).toBe('$region') // as DuckDB's SQL is read
    await write(page, 'SELECT id FROM ')
    editor.focus()
    editor.dispatch({ selection: { anchor: editor.state.doc.length } })
    await typeIn(editor, 'sales.')
    await settled()
    expect([...editor.dom.querySelectorAll('.cm-names [role=option]')].map((row) => row.textContent)).toEqual(['orderslake table'])
  })
  it('keeps with the query how its values are typed, and that it has no profile', async () => {
    const page = await over()
    await page.fill('Rows at a time', '50')
    expect(page.of('/remember', 'POST').at(-1)?.body).toEqual({ profile: null, size: 50, kinds: { region: 'text' } })
  })
  it('has every row saved by the download of the lakes, with its values and no profile', async () => {
    const page = await over({
      [`${AT}/commands/dataset.download`]: its.save_form, [`POST ${AT}/commands/dataset.download/start`]: { problems: [], asks: [], started: 'S' },
      [`${AT}/started/S`]: said.all_saved,
    })
    await page.press('Alt+S')
    const box = page.the('dialog', 'Save all rows of of_a_region')
    expect(box.textContent).toMatch(/Runs on\s*the lakes of acme/)
    expect(box.textContent).toMatch(/With the values you gave:\s*\$region is US/)
    await page.fill('to_scope', 'out')
    await page.press('Ctrl+Enter')
    await later(500)
    const [{ body } = { body: null }] = page.of('/commands/dataset.download/start', 'POST')
    expect((body as { params: object }).params).toEqual({ sql: its.query.query.sql, binds: '{"region":"US"}', to_scope: 'out', to_name: 'of_a_region_{date}.parquet', format: 'parquet' })
  })
  it('runs in an archived tenant too, as it needs no runtime', async () => {
    const levels = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
    const page = await over({ '/api/start': levels })
    expect(page.of('/queries/ready')).toEqual([])
    expect(page.of(...ROWS)).toHaveLength(1)
  })
})

/** What the server answers to "Save all rows": the form, and that the call it starts ended as `ended`. */
const downloads = (ended: object = said.all_saved): Answers => ({
  [`${AT}/commands/db.download`]: said.save_form,
  [`POST ${AT}/commands/db.download/start`]: { problems: [], asks: [], started: 'S' },
  [`${AT}/started/S`]: ended,
})
const saved = (page: ShownPage) => page.of('/commands/db.download/start', 'POST').map(({ body }) => (body as { params: Record<string, string> }).params)
it('Save all rows opens the form of the download, with the query, its profile, its values and the format filled in', async () => {
  const { page } = await runs(said.rows.opened, downloads())
  await page.press('Alt+S')
  const box = page.the('dialog', 'Save all rows of orders')
  const { sql } = said.query.orders.query
  expect(box.querySelector('pre')?.textContent).toBe(sql)
  expect(box.textContent).toContain('It runs anew: the file gets every row, not only the 3 rows that came, and they may differ from these.')
  expect(box.textContent).toMatch(/Runs on\s*app/)
  expect(box.textContent).toMatch(/With the values you gave:\s*:region is EU/)
  expect(page.all('dialog .param-name b').map((name) => name.textContent)).toEqual(['to_scope', 'to_name', 'format'])
  expect([field(page, 'to_name').value, field(page, 'format').value]).toEqual(['orders_{date}.parquet', 'parquet'])
  expect(document.activeElement?.id).toBe(field(page, 'to_scope').id)
  await page.fill('to_scope', 'out')
  await page.press('Ctrl+Enter')
  await later(500)
  expect(saved(page)).toEqual([{ profile: 'app', sql, binds: '{"region":"EU"}', to_scope: 'out', to_name: 'orders_{date}.parquet', format: 'parquet' }])
  expect([page.all('dialog'), notice.value?.text]).toEqual([[], 'Saved 60 rows as orders.csv in out.'])
  expect(cells(page)).toHaveLength(3) // what came is as it was, and so is its cursor
  expect(page.of('/cursors/C/end', 'POST')).toEqual([])
})
it('that Excel runs what looks like a formula in a CSV file is said where CSV is picked, and there alone', async () => {
  const { page } = await runs(said.rows.opened, downloads())
  const warned = () => page.the('dialog', '').textContent?.includes('Excel runs a text that begins like a formula, such as =1+1, when it opens a CSV file.')
  await page.press('Alt+S')
  expect(warned()).toBe(false)
  await page.fill('format', 'csv')
  expect(warned()).toBe(true)
  await page.press('Escape')
  await page.press('Alt+S')
  expect(warned()).toBe(true) // it opened as it was left
  await page.click(page.button('Start over'))
  expect(warned()).toBe(false)
})
it('a value of the save shows what the eye can’t see in it, and an archived tenant saves nothing', async () => {
  const { page } = await runs(said.rows.opened, downloads())
  await page.fill(':region', 'E\u202eU')
  await page.press('Ctrl+Enter')
  await later(500)
  await page.press('Alt+S')
  expect(page.the('dialog', '').textContent).toContain(`:region is ${visible('E\u202eU')}`)
  close()
  const archived = await runs(said.rows.opened, { ...downloads(), '/api/start': ARCHIVED })
  expect(archived.page.button('Save all rows').getAttribute('aria-disabled')).toBe('true')
})
it('the name’s ending goes with the format, and what was typed is there when the form opens again', async () => {
  const { page } = await runs(said.rows.opened, downloads())
  await page.press('Alt+S')
  await page.fill('format', 'csv')
  expect(field(page, 'to_name').value).toBe('orders_{date}.csv')
  await page.fill('to_name', 'mine.dat')
  await page.fill('format', 'parquet')
  expect(field(page, 'to_name').value).toBe('mine.dat')
  await page.fill('to_scope', 'out')
  await page.press('Escape')
  expect(page.all('dialog')).toEqual([])
  await page.press('Alt+S')
  expect([field(page, 'to_scope').value, field(page, 'to_name').value]).toEqual(['out', 'mine.dat'])
})
it('what is saved is what was run: the text, the values and the profile as they were then', async () => {
  const { page } = await runs(said.rows.opened, downloads())
  await page.fill('What :region is', 'number')
  await page.fill(':region', '9007199254740993')
  await page.press('Alt+S')
  await page.fill('to_scope', 'out')
  await page.press('Ctrl+Enter')
  await later(500)
  await write(page, 'SELECT 1 AS other WHERE 1 = :region')
  await later(500)
  await page.press('Ctrl+Enter')
  await later(500)
  await page.press('Alt+S')
  await later(500) // a yes takes a moment
  await page.press('Ctrl+Enter')
  await later(500)
  expect(saved(page).map(({ sql, binds }) => [sql, binds])).toEqual([
    [said.query.orders.query.sql, '{"region":"EU"}'], ['SELECT 1 AS other WHERE 1 = :region', '{"region":9007199254740993}'],
  ])
})
/** orders on production: its question is open, and the page asks for the query anew. */
async function questioned(now: object) {
  const asked = ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { ...said.begun, started: 'C' } : said.asks)
  const { page } = await runs(said.rows.opened, { ...downloads(), [`POST ${ONE}/rows`]: asked })
  expect(page.all('dialog')).toHaveLength(1)
  page.answers[ONE] = now
  await later(11_000)
  return page
}
it('a revision that was the latest as it was run is asked for as that, whatever is saved before the answer', async () => {
  const { query: was } = said.query.orders
  const page = await questioned({ ...said.query.orders, query: { ...was, latest: 3 } }) // it shows rev 2 still
  await page.press('Enter')
  await later(500)
  const [first, second] = page.of('/rows', 'POST').map(({ body }) => body as { seen?: number; rev?: number })
  expect([first?.seen, second?.seen, second?.rev]).toEqual([2, 2, undefined])
})
it('a revision that is saved elsewhere while production is asked about is not the one that is saved whole', async () => {
  const { query: was } = said.query.orders
  const page = await questioned({ ...said.query.orders, query: { ...was, rev: 3, latest: 3, sql: 'SELECT 3 AS other WHERE 1 = :region', binds: ['region'] } })
  expect(await sqlIn(page)).toContain('SELECT 3')
  await page.press('Enter')
  await later(500)
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { seen: number }).seen)).toEqual([2, 2])
  expect(page.the('section[aria-label=Rows]', '').textContent).toContain('app, rev 2')
  await page.press('Alt+S')
  expect(page.the('dialog', 'Save all rows of orders').querySelector('pre')?.textContent).toBe(was.sql)
  await page.fill('to_scope', 'out')
  await page.press('Ctrl+Enter')
  await later(500)
  expect(saved(page).map(({ sql }) => sql)).toEqual([was.sql])
})
it('a question about a query whose name another one has now goes, and nothing runs', async () => {
  const { query: was } = said.query.orders
  const page = await questioned({ ...said.query.orders, query: { ...was, id: 'OTHER', sql: 'SELECT 9 AS other WHERE 1 = :region' } })
  expect(page.all('dialog')).toEqual([])
  await page.press('Enter')
  await later(500)
  expect(page.of('/rows', 'POST')).toHaveLength(1)
})
it('a file that is there already and stays is not said to be saved', async () => {
  const [file] = said.all_saved.report?.files as object[]
  const skipped = { ...said.all_saved, report: { profile: 'app', format: 'csv', dry_run: false, files: [{ ...file, action: 'skipped' }] } }
  const { page } = await runs(said.rows.opened, downloads(skipped))
  await page.press('Alt+S')
  await later(500)
  await page.press('Ctrl+Enter')
  await later(1000)
  expect(notice.value?.text).toBe('orders.csv is in out already: it stays, and no row was written.')
})
it('Save all rows on production asks each time, and why it was refused is said', async () => {
  const asks = ['This uses production: `app` is a profile of prod.']
  const failed = { ...said.all_saved, status: 'failed', report: null, errors: [{ code: 'FILE_EXISTS', message: '1 file(s) of this call already exist', hint: 'Pass if_exists.', field: null }] }
  const { page } = await runs(said.rows.opened, { ...downloads(failed),
    [`POST ${AT}/commands/db.download/start`]: ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { problems: [], asks: [], started: 'S' } : { problems: [], asks, started: null }) })
  await page.press('Alt+S')
  await page.fill('to_scope', 'out')
  await page.press('Ctrl+Enter')
  expect(page.the('dialog dialog', 'Run db.download').textContent).toContain('is a profile of prod')
  await later(500)
  await page.press('Enter')
  await later(500)
  expect(page.of('/commands/db.download/start', 'POST').map(({ body }) => (body as { confirmed?: string[] }).confirmed)).toEqual([undefined, asks])
  expect(notice.value).toMatchObject({ failed: true, text: 'db.download failed: 1 file(s) of this call already exist' })
})
it('the next batch is asked for on request, and comes under the first', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  expect(page.of('/next', 'POST')).toEqual([])
  cursor.now = said.rows.done
  await page.press('Alt+M')
  expect(page.of('/next', 'POST').map(({ body }) => body)).toEqual([{ after: 1 }])
  await later(500)
  expect(page.of('/cursors/C').at(-1)?.query).toEqual({ have: '1' })
  expect(cells(page)).toHaveLength(6)
  expect(page.text).toContain('All 6 rows')
  expect(page.text).toContain('That was the last batch: the cursor is closed.')
  const asked = page.of('/cursors/C').length
  await later(60_000)
  expect(page.of('/cursors/C')).toHaveLength(asked) // an ended cursor is asked about no more
})
it('leaving the page closes the cursor, says so, and asks no more', async () => {
  const { page } = await runs()
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'left' }])
  expect(page.text).toContain('You left orders: its cursor was closed.')
  const asked = page.of('/cursors/C').length
  await later(60_000)
  expect(page.of('/cursors/C')).toHaveLength(asked)
})
it('leaving keeps a notice that has an Undo', async () => {
  const { page } = await runs()
  await write(page, 'SELECT 1')
  await page.press('Alt+L')
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(notice.value?.text).toBe('Discarded the edit of orders')
  hide()
})
it('a closed tab lets the cursor go, in a request that outlives the page', async () => {
  const { page } = await runs()
  const sent = vi.spyOn(globalThis, 'fetch')
  window.dispatchEvent(new Event('pagehide'))
  expect(sent.mock.calls.map(([path, init]) => [path, init?.keepalive, init?.body])).toEqual([[`${CURSOR}/end`, true, '{"why":"left"}']])
  await settled()
  expect(page.text).toContain('The cursor closed when you left the page.')
})
it('a page that goes says so before the browser may end it, but not while the browser asks to stay', async () => {
  const goes = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented }
  const { page } = await runs(said.rows.opened, { [`POST ${AT}/queries/${ID}/draft`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') })
  const ends = () => page.of('/end', 'POST').map(({ body }) => body)
  await write(page, 'SELECT 1')
  await later(2000)
  expect([goes(), ends()]).toEqual([true, []]) // it may stay, with its rows
  Object.assign(page.answers, drafting().answers)
  await page.press('Alt+L')
  expect([goes(), ends()]).toEqual([false, [{ why: 'left' }]])
  window.dispatchEvent(new Event('pagehide'))
  expect(ends()).toHaveLength(1)
  await settled()
  expect(page.text).toContain('The cursor closed when you left the page.') // it stayed after all
})
it('a run whose answer comes after its reader left is let go', async () => {
  let answer: (said: object) => void = () => undefined
  const page = await edit({ [`POST ${ONE}/rows`]: () => new Promise((done) => { answer = done }), [`POST ${CURSOR}/end`]: {} })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await page.click(page.the('.crumbs a', 'Queries'))
  answer({ ...said.begun, started: 'C' })
  await settled()
  expect(page.of('/cursors/C/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'left' }])
  expect(page.of('/cursors/C')).toEqual([])
})
it('a cursor is closed on request, and a batch on its way is cancelled', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  cursor.now = told('reading', { batches: 1, rows: 3 })
  await page.press('Alt+M')
  cursor.now = told('ended', { how: 'cancelled', batches: 1, rows: 3 })
  await page.press('Alt+C')
  await later(500)
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'cancelled' }])
  expect(page.text).toContain('You cancelled a batch')
  expect(cells(page)).toHaveLength(3)
})
it('a run that is cancelled before its first batch says that it read nothing', async () => {
  const { page, cursor } = await runs([told('opening')])
  expect(page.text).toContain('Reading the first 200 rows from app, rev 2.')
  await later(6000)
  expect(page.text).toContain('The first run in a level also makes its runtime')
  cursor.now = told('ended', { how: 'cancelled' })
  await page.press('Alt+C')
  await later(500)
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'cancelled' }])
  expect(page.the('section[aria-label=Rows]', '').textContent).toContain('Cancelled')
  expect(page.the('section[aria-label=Rows]', '').textContent).toContain('It read nothing.')
  expect(page.all('[role=grid]')).toEqual([])
})
it.each([[480, '8 minutes'], [60, '1 minute'], [45.4, '45 seconds']])('a cursor nobody looked at for %s seconds says that it closed', async (idle_s, time) => {
  const { page, cursor } = await runs([said.rows.opened])
  cursor.now = told('ended', { how: 'idle', idle_s, batches: 1, rows: 3 })
  await later(20_000)
  expect(page.text).toContain(`Closed after ${time} without a look. Run it again`)
})
it('a cursor that a restore closed says so, and its rows stay', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  cursor.now = told('ended', { how: 'restore', batches: 1, rows: 3 })
  await later(20_000)
  expect(page.text).toContain('The cursor closed, as a restore needs the level to itself. Run it again')
  expect(cells(page)).toHaveLength(3)
})
it('a run that fails says why, how to fix it, and opens its run', async () => {
  const { page } = await runs(said.rows.failed)
  expect(page.the('[role=alert]', 'READ_ONLY_SQL').textContent).toContain('How to fix:')
  await page.press('Alt+O')
  expect(window.location.pathname).toBe(`/l/acme/runs/${said.rows.failed.run_id}`)
})
it('no row at all still shows its columns', async () => {
  const batch = { ...said.rows.opened.batch as NonNullable<Told['batch']>, rows: [] }
  const { page } = await runs(told('ended', { how: 'done', batches: 1, batch }))
  expect(page.text).toContain('No rows')
  expect(page.the('[role=columnheader]', 'amount')).toBeTruthy()
})
it('a server that says nothing between two batches is asked again, and the rows stay', async () => {
  const { page } = await runs(said.rows.opened)
  page.answers[CURSOR] = refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.')
  await later(20_000)
  expect(page.text).toContain('it is asked again')
  expect(cells(page)).toHaveLength(3)
  page.answers[CURSOR] = said.rows.opened
  await later(10_000)
  expect(page.text).not.toContain('it is asked again')
})
it('the page keeps the last 5,000 rows, and says that the first are gone', async () => {
  const columns = [{ name: 'n', type: 'int64', kind: 'number' }]
  const batch = (number: number) => ({ number, columns, rows: Array.from({ length: KEPT / 2 }, (_, at) => [String((number - 1) * (KEPT / 2) + at + 1)]) })
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT / 2, batch: batch(1) })])
  for (const number of [2, 3]) {
    cursor.now = told('open', { batches: number, rows: number * (KEPT / 2), batch: batch(number) })
    await page.press('Alt+M')
    await later(300)
  }
  expect(page.text).toContain('Rows 2,501 to 7,500')
  expect(page.text).toContain('The page keeps the last 5,000 rows: the first 2,500 are gone from it.')
  expect(cells(page)[0]).toEqual(['2501'])
  expect(page.all('.grid-row').length).toBeLessThan(60) // only those in sight are drawn
})

// -- the grid -----------------------------------------------------------------------------------

/** A batch of a column `n`, its rows from `first` on. */
const numbered = (number: number, first: number, rows: number, letters = 1): NonNullable<Told['batch']> => ({
  number, columns: [{ name: 'n', type: 'int64', kind: 'number' }],
  rows: Array.from({ length: rows }, (_, at) => [String(first + at).padStart(letters, '0')]),
})
const theGrid = (page: ShownPage) => page.the('[role=grid]', '')
const isIn = (page: ShownPage) => document.getElementById(theGrid(page).getAttribute('aria-activedescendant') ?? '')?.textContent?.trim()

it('the rows in sight and the picked one stay where they are as the first rows go', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: numbered(1, 1, KEPT) })])
  const grid = theGrid(page)
  grid.focus()
  await page.press('Ctrl+End')
  await page.press('PageUp')
  const top = grid.scrollTop
  const [first, picked] = [cells(page)[0], isIn(page)]
  expect(picked).toBe(String(KEPT - 15))
  cursor.now = told('open', { batches: 2, rows: KEPT + 500, batch: numbered(2, KEPT + 1, 500) })
  await page.press('Alt+M')
  await later(300)
  expect(page.text).toContain('Rows 501 to 5,500')
  expect(cells(page)[0]).toEqual(first)
  expect(isIn(page)).toBe(picked)
  expect(top - grid.scrollTop).toBe(500 * ROW)
})
it.each([['no row', []], ['a row', [['1']]]] as [string, string[][]][])('says which day each date word of its values was, also with %s', async (_, rows) => {
  const dates = [{ name: 'from', word: '@yesterday', day: '2026-12-23' }, { name: 'to', word: '@yesterday', day: '2026-12-23' }, { name: 'since', word: '@month-1', day: '2025-11-01' }]
  const batch = { number: 1, columns: [{ name: 'a', type: 'int64', kind: 'number' as const }], rows }
  const { page } = await runs([told('open', { run_id: 'R', dates, batches: 1, rows: rows.length, batch }), told('ended', { run_id: 'R', how: 'done', dates, batches: 1, rows: rows.length })])
  const said = () => page.the('[aria-label=Rows]', '').textContent
  expect(said()).toContain('@yesterday is 23 Dec 2026, @month-1 is 1 Nov 2025.')
  expect(said()?.match(/@yesterday/g)).toHaveLength(1)
})

it('values with no date word say nothing of one, and Run says what is kept of one', async () => {
  const { page } = await runs()
  expect(page.the('[aria-label=Rows]', '').textContent).not.toContain('@')
  expect(page.text).toContain('no run, error or log keeps them, but for a date word such as @yesterday, which the run keeps with the day it was.')
})

it('a cut text is asked for by the batch it came in, also once the first rows went', async () => {
  const cutted = (number: number, first: number, rows: number) => {
    const batch = numbered(number, first, rows)
    return { ...batch, columns: [...batch.columns, { name: 'note', type: 'string', kind: 'text' }], rows: batch.rows.map(([n]): Cell[] => [n ?? '', { cut: `text ${n}`, size: 900 }]) }
  }
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: cutted(1, 1, KEPT) })], { [`POST ${CURSOR}/cells`]: ({ body }: Asked) => ({ texts: (body as { cells: number[][] }).cells.map(() => 'all of it') }) })
  cursor.now = told('open', { batches: 2, rows: KEPT + 500, batch: cutted(2, KEPT + 1, 500) })
  await page.press('Alt+M')
  await later(300)
  const asked = () => page.of('/cells', 'POST').at(-1)?.body
  theGrid(page).focus()
  await page.press('Ctrl+Home')
  await page.press('ArrowRight')
  await page.press('Enter')
  expect(page.the('dialog', '').textContent).toContain('note, row 501')
  expect(asked()).toEqual({ cells: [[1, 500, 1]] })
  await page.press('Escape')
  await page.press('Ctrl+End')
  await page.press('Enter')
  expect(asked()).toEqual({ cells: [[2, 499, 1]] })
})
it('that the rows that came are not all is said of a sort, while there may be more', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: 3, batch: numbered(1, 1, 3) })])
  await page.click(page.the('[role=columnheader].is-number', ''))
  expect(page.text).toContain('only the 3 rows that came, not the rest.')
  cursor.now = told('ended', { how: 'done', batches: 1, rows: 3 })
  await page.press('Alt+M')
  await later(300)
  expect(page.text).toContain('only the 3 rows that came.')
})
it('a reader of rows that went is at the first that are left', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: numbered(1, 1, KEPT) })])
  cursor.now = told('open', { batches: 2, rows: KEPT + 500, batch: numbered(2, KEPT + 1, 500) })
  await page.press('Alt+M')
  await later(300)
  expect(theGrid(page).scrollTop).toBe(0)
  expect(cells(page)[0]).toEqual(['501'])
})
it('a column keeps the width it had with the first rows', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: numbered(1, 1, KEPT) })])
  const width = () => page.the('[role=columnheader].is-number', '').style.width
  const was = width()
  cursor.now = told('open', { batches: 2, rows: 2 * KEPT, batch: numbered(2, KEPT + 1, KEPT, 40) })
  await page.press('Alt+M')
  await later(300)
  expect(page.text).toContain('Rows 5,001 to 10,000')
  expect(width()).toBe(was)
})
it('of many columns only those in sight are drawn', async () => {
  const columns = Array.from({ length: 300 }, (_, at) => ({ name: `c${at}`, type: 'int64', kind: 'number' }))
  const { page } = await runs(told('open', { batches: 1, rows: 1, batch: { number: 1, columns, rows: [columns.map((_, at) => String(at))] } }))
  expect(cells(page)[0]?.length).toBeLessThan(40)
  theGrid(page).focus()
  await page.press('End')
  expect(isIn(page)).toBe('299')
  expect(cells(page)[0]?.length).toBeLessThan(40)
})

// -- what comes late, twice or no more ----------------------------------------------------------

it('an answer for the rows of an earlier run is nobody’s', async () => {
  let answer: (said: object) => void = () => undefined
  const { page } = await runs([told('opening')], { [CURSOR]: () => new Promise((done) => { answer = done }) })
  page.answers[`POST ${ONE}/rows`] = { ...said.begun, started: 'D' }
  page.answers[`${AT}/cursors/D`] = told('opening')
  await page.press('Ctrl+Enter')
  await settled()
  answer(said.rows.opened)
  await later(300)
  expect(page.all('[role=grid]')).toEqual([])
  expect(page.text).toContain('Reading the first 200 rows')
})
it('a batch that is told again is there once', async () => {
  const { page } = await runs(said.rows.opened)
  await later(40_000)
  expect(page.of('/cursors/C').length).toBeGreaterThan(2)
  expect(cells(page)).toHaveLength(3)
})
it('rows the console no longer holds are asked for no more, and those here stay', async () => {
  const { page } = await runs(said.rows.opened)
  page.answers[CURSOR] = refused(404, 'ROWS_NOT_FOUND', 'the console no longer holds these rows', 'Run it again.')
  await later(20_000)
  expect(page.the('[role=alert]', 'ROWS_NOT_FOUND').textContent).toContain('Run it again.')
  expect(cells(page)).toHaveLength(3)
  const asked = page.of('/cursors/C').length
  await later(60_000)
  expect(page.of('/cursors/C')).toHaveLength(asked)
})
it('a second press while a run begins starts no other', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/rows`]: () => new Promise(() => undefined) })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await later(1000)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toHaveLength(1)
})
it('a revision that is on its way does not run yet', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [ONE]: ({ query: { rev } }: Asked) => (rev === '1' ? new Promise(() => undefined) : said.query.orders) })
  await page.fill(':region', 'EU')
  await page.fill('Showing', '1')
  expect(page.text).toContain('Asking for rev 1…')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
})
it('the binds of a text that was typed on since are not taken for its own', async () => {
  const answers: ((said: object) => void)[] = []
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${AT}/queries/binds`]: () => new Promise((done) => { answers.push(done) }) })
  await write(page, 'SELECT :old')
  await later(400)
  await write(page, 'SELECT :new')
  await later(400)
  answers[1]?.({ binds: ['new'] })
  await settled()
  answers[0]?.({ binds: ['old'] })
  await settled()
  expect(field(page, ':new')).toBeTruthy()
  expect(page.text).not.toContain(':old')
})
it('Undo of a discard never goes over a newer edit', async () => {
  const page = await edit()
  await write(page, 'SELECT 1')
  await page.press('Alt+L')
  const undo = notice.value?.undo
  await write(page, 'SELECT 2')
  await expect(undo?.back(async () => ({}))).rejects.toMatchObject({ code: 'EDITED_SINCE' })
  expect(await sqlIn(page)).toBe('SELECT 2')
})
it('a save that fails once its reader is elsewhere says so there', async () => {
  let answer: (said: unknown) => void = () => undefined
  const page = await edit({ [`POST ${ONE}/save`]: () => new Promise((done) => { answer = done }) })
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  await page.click(page.the('.crumbs a', 'Queries'))
  answer(refused(400, 'SQL_UNREADABLE', 'a quote is never closed', 'Close it.'))
  await settled()
  expect(notice.value).toMatchObject({ failed: true, text: 'a quote is never closed' })
})

// -- when its cursor ends -----------------------------------------------------------------------

it('the focus stays among the rows when the button that had it goes', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  cursor.now = told('closing', { batches: 1, rows: 3 })
  const close = page.button('Close the cursor')
  close.focus()
  await page.click(close)
  await later(300)
  expect(document.activeElement).toBe(page.button('Cancel')) // a close that hangs can be cancelled
  cursor.now = told('ended', { how: 'closed', batches: 1, rows: 3 })
  await later(1500)
  expect(document.activeElement).toBe(theGrid(page))
})
it('the focus stays on the rows’ card when a run is cancelled before any came', async () => {
  const { page, cursor } = await runs([told('opening')])
  cursor.now = told('ended', { how: 'cancelled' })
  const cancel = page.button('Cancel')
  cancel.focus()
  await page.click(cancel)
  await later(500)
  expect(document.activeElement).toBe(page.the('section[aria-label=Rows]', ''))
})
it.each(['open', 'reading'])('a query that is renamed elsewhere while its cursor is %s keeps its rows, and says that it closed', async (state) => {
  let here = true
  const { page, cursor } = await runs([said.rows.opened], { [ONE]: () => (here ? said.query.orders : refused(404, 'QUERY_NOT_FOUND', 'there is no query `orders`', 'See them: toft query list')) })
  if (state === 'reading') {
    cursor.now = told('reading', { batches: 1, rows: 3 })
    await page.press('Alt+M')
  }
  here = false
  await later(11_000)
  expect(page.text).toContain('This query is not here any more')
  expect(cells(page)).toHaveLength(3)
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: state === 'open' ? 'closed' : 'cancelled' }])
  cursor.now = told('ended', { how: state === 'open' ? 'closed' : 'cancelled', batches: 1, rows: 3 })
  await later(15_000)
  expect(page.text).toContain('Its query was not here any more, so its cursor was closed. The rows stay until you leave the page.')
  await page.press('Alt+M')
  expect(page.of('/next', 'POST')).toHaveLength(state === 'open' ? 0 : 1)
})

// -- the form of a run --------------------------------------------------------------------------

it('a bind with no value is asked for, and nothing runs', async () => {
  const page = await edit(served(said.rows.opened).answers)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
  expect(page.text).toContain('No value is given. Type one, or pick Empty text or Null.')
  expect(document.activeElement).toBe(field(page, ':region'))
})
it.each([
  ['number', '42', { kind: 'number', value: '42' }], ['date', '2026-12-22', { kind: 'text', value: '2026-12-22' }],
  ['yes_no', 'false', { kind: 'yes_no', value: 'false' }], ['empty', null, { kind: 'text', value: '' }], ['null', null, { kind: 'null', value: '' }],
])('a bind goes as %s', async (kind, value, body) => {
  const page = await edit(served(said.rows.opened).answers)
  await page.fill('What :region is', kind)
  if (value) await page.fill(':region', value)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')[0]?.body).toMatchObject({ binds: [{ name: 'region', ...body }] })
})
it('what is wrong with a value is said at its field', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/rows`]: said.wrong })
  await page.fill(':region', 'x')
  await page.press('Ctrl+Enter')
  expect(page.the('.wrong', ':region').textContent).toContain('This is not a number')
  expect(page.all('[role=grid]')).toEqual([])
})
it('production is asked about before each run, and says what was asked', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/rows`]: ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { ...said.begun, started: 'C' } : said.asks) })
  await page.fill('Profile', 'app-prod')
  expect(page.text).toContain('This reads production.')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  expect(page.the('dialog', 'This reads production: `app-prod`').textContent).toContain('Run it on production')
  await later(1000)
  await page.press('Escape')
  expect(page.of('/rows', 'POST')).toHaveLength(1)
  await page.press('Ctrl+Enter')
  await later(1000)
  await page.press('Enter')
  expect(page.of('/rows', 'POST').at(-1)?.body).toMatchObject({ profile: 'app-prod', confirmed: said.asks.asks })
  await later(200)
  expect(cells(page)).toHaveLength(3)
})
it('what was asked about is what runs, though the text is another when the question is answered', async () => {
  const { page, editor } = await several({ [`POST ${ONE}/rows`]: ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { ...said.begun, started: 'C' } : said.asks) }, 0)
  await page.fill('Profile', 'app-prod')
  await page.press('Ctrl+Enter')
  expect(page.all('dialog')).toHaveLength(1)
  editor.dispatch({ changes: { from: 7, to: 8, insert: '9' } })
  await later(1000)
  await page.press('Enter')
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { sql: string }).sql)).toEqual(['SELECT 1', 'SELECT 1'])
})
it('a run says which query it means, and the page shows the one that has the name by now at once', async () => {
  let isTheirs = false
  const failed = { ...said.rows.opened, state: 'ended', how: 'failed', batch: null, error: { code: 'QUERY_REPLACED', message: 'the name `orders` is another query’s by now', hint: 'See what there is: toft query list.' } }
  const page = await edit({
    ...served(failed).answers,
    [ONE]: () => (isTheirs ? { ...said.query.orders, query: { ...said.query.orders.query, id: 'OTHER', sql: "SELECT 'theirs'" } } : said.query.orders),
  })
  isTheirs = true
  await page.fill('Profile', 'app')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST').map(({ body }) => body)).toEqual([expect.objectContaining({ seen: 2, of: ID })])
  expect(page.text).toContain('is another query’s by now')
  expect(await sqlIn(page)).toBe("SELECT 'theirs'")
})
it('what was asked about is what runs, though another revision is saved while the question waits', async () => {
  let now = said.query.orders
  const page = await edit({
    ...served(said.rows.opened).answers, [ONE]: () => now,
    [`POST ${ONE}/rows`]: ({ body }: Asked) => ((body as { confirmed?: string[] }).confirmed ? { ...said.begun, started: 'C' } : said.asks),
  })
  await page.fill('Profile', 'app-prod')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  now = { ...now, query: { ...now.query, rev: 3, latest: 3, sql: 'SELECT 3' } }
  await later(11_000)
  expect(await sqlIn(page)).toBe('SELECT 3')
  await page.press('Enter')
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { seen: number }).seen)).toEqual([2, 2])
})
it('an edited text runs as it is, with the binds it names, and says that its run keeps it', async () => {
  const page = await edit(served(said.rows.opened).answers)
  await write(page, 'SELECT :day, :region')
  await later(400)
  expect(page.text).toContain('Runs and jobs keeps it with the run: put values in binds, which are not kept.')
  await page.fill(':day', '1')
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  const [{ body }] = page.of('/rows', 'POST') as [Asked]
  expect(body).toMatchObject({ sql: 'SELECT :day, :region', binds: [{ name: 'day' }, { name: 'region' }] })
  expect(body).not.toHaveProperty('rev')
  await later(200)
  expect(page.text).toContain('from app, the edited text')
  expect(page.text).toContain('edited, not saved') // a run keeps the edit
})
it('a run right after a key waits for the binds of what was typed', async () => {
  const page = await edit(served(said.rows.opened).answers)
  await page.fill(':region', 'EU')
  await write(page, 'SELECT :day')
  await page.press('Ctrl+Enter') // before the pause that asks for its binds
  expect(page.of('/rows', 'POST')).toEqual([])
  expect(document.activeElement).toBe(field(page, ':day'))
})
it('a text that is typed in at the moment of the press does not run: its binds are asked for first', async () => {
  let answer: (said: object) => void = () => undefined
  const page = await edit(served(said.rows.opened).answers)
  await write(page, 'SELECT 1')
  await later(400)
  page.answers[`POST ${AT}/queries/binds`] = () => new Promise((done) => { answer = done })
  await write(page, 'SELECT 2')
  await page.press('Ctrl+Enter')
  await write(page, 'SELECT 3')
  answer({ binds: [] })
  await settled()
  expect(page.of('/rows', 'POST')).toEqual([])
  expect(page.the('.error', 'TEXT_CHANGED').textContent).toContain('nothing ran')
  page.answers[`POST ${AT}/queries/binds`] = { binds: [] }
  await page.press('Ctrl+Enter')
  await settled()
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { sql: string }).sql)).toEqual(['SELECT 3'])
})
/** Press Save and Run at once, right after typing on in an edit, with an answer of each that waits to
 * be let go. */
async function saveAndRun() {
  const let_ = { save: () => {}, binds: () => {} }
  const { query } = said.query.orders
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/save`]: () => new Promise((done) => {
    let_.save = () => {
      page.answers[ONE] = { ...said.query.orders, query: { ...query, sql: 'SELECT 3', rev: 3, latest: 3, binds: [] }, typed: { ...said.typed.none.typed, edit: 9 } }
      done({ ...said.saved, rev: 3, latest: 3, binds: [], ...undoneBy() })
    }
  }) })
  await write(page, 'SELECT 2')
  await later(400) // its binds are known
  page.answers[`POST ${AT}/queries/binds`] = () => new Promise((done) => { let_.binds = () => { done({ binds: [] }) } })
  await write(page, 'SELECT 3')
  await page.press('Ctrl+S')
  await page.press('Ctrl+Enter')
  return { page, let_ }
}
const ranAs = (page: ShownPage) => page.of('/rows', 'POST').map(({ body }) => { const { sql, rev, seen } = body as { sql?: string; rev?: number; seen?: number }; return sql ?? seen ?? rev })
it('a text that is saved while its run asks for the binds runs, as the revision it became', async () => {
  const { page, let_ } = await saveAndRun()
  expect(ranAs(page)).toEqual([])
  let_.save()
  await settled()
  expect(page.text).toContain('Saved orders as rev 3')
  let_.binds()
  await settled()
  expect(ranAs(page)).toEqual([3])
  expect(page.all('.error')).toEqual([])
  await later(200)
  expect(page.text).toContain('from app, rev 3')
})
it('one that is saved after that runs as what was typed', async () => {
  const { page, let_ } = await saveAndRun()
  let_.binds()
  await settled()
  let_.save()
  await settled()
  expect(ranAs(page)).toEqual(['SELECT 3'])
})
it('a run whose text is another one by then says that nothing ran, and keeps the Undo of the save', async () => {
  const { page, let_ } = await saveAndRun()
  let_.save()
  await settled()
  await write(page, 'SELECT 4')
  let_.binds()
  await settled()
  expect(ranAs(page)).toEqual([])
  expect(page.the('.error', 'TEXT_CHANGED').textContent).toContain('Run it again')
  expect(page.button('Undo')).toBeTruthy()
  page.answers[`POST ${AT}/queries/binds`] = { binds: [] }
  await page.press('Ctrl+Enter')
  await settled()
  expect([ranAs(page), page.all('.error')]).toEqual([['SELECT 4'], []])
})
it('and so does one whose edit is thrown away by then', async () => {
  const page = await edit(served(said.rows.opened).answers)
  await write(page, 'SELECT 2')
  await later(400)
  let answer: (said: object) => void = () => undefined
  page.answers[`POST ${AT}/queries/binds`] = () => new Promise((done) => { answer = done })
  await write(page, 'SELECT 3')
  await page.press('Ctrl+Enter')
  await page.press('Alt+L')
  await settled()
  answer({ binds: [] })
  await settled()
  expect(ranAs(page)).toEqual([])
  expect(page.the('.error', 'TEXT_CHANGED')).toBeTruthy()
})
it('a text whose binds can’t be read says so, and does not run', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${AT}/queries/binds`]: refused(400, 'SQL_UNREADABLE', 'a quote is never closed', 'Close it.') })
  await write(page, "SELECT 'x")
  await later(400)
  expect(page.text).toContain('a quote is never closed. Close it.')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
})
const SEVERAL = 'SELECT 1;\n\nSELECT id, regin\nFROM orders WHERE region = :region;\nSELECT :day'
/** Write `SEVERAL`, and pick what stands between two places; or put the cursor at one. */
async function several(more: Answers = {}, from = 20, to = from) {
  const page = await edit({ ...served(said.rows.opened).answers, ...more })
  await write(page, SEVERAL)
  const editor = await editorOf(page)
  editor.dispatch({ selection: { anchor: from, head: to } })
  await later(400)
  return { page, editor }
}
it('of several statements the one at the cursor runs, with its own binds', async () => {
  const { page, editor } = await several()
  expect(page.the('.sql-keys', '').textContent).toContain('runs statement 2 of 3, lines 3 to 4')
  expect(page.all('.run-field').map((one) => one.querySelector('.mono')?.textContent).filter(Boolean)).toEqual([':region'])
  await page.fill(':region', 'EU')
  await page.click(page.button('Run statement 2'))
  expect(page.of('/rows', 'POST').at(-1)?.body).toMatchObject({ sql: 'SELECT id, regin\nFROM orders WHERE region = :region', binds: [{ name: 'region' }] })
  await later(200)
  expect(page.text).toContain('from app, statement 2')
  editor.dispatch({ selection: { anchor: 0 } })
  await later(400)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST').at(-1)?.body).toMatchObject({ sql: 'SELECT 1', binds: [] })
})
it('the words that are picked run alone, and two statements of them do not', async () => {
  const { page, editor } = await several({}, 11, 27)
  expect(page.the('.sql-keys', '').textContent).toContain('runs the picked text only, line 3')
  await page.click(page.button('Run the picked text'))
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { sql: string }).sql)).toEqual(['SELECT id, regin'])
  editor.dispatch({ selection: { anchor: 0, head: 27 } })
  await later(400)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toHaveLength(1)
  const error = page.the('.error', 'ONE_STATEMENT').textContent
  expect(error).toContain('the picked text holds 2 statements, and one runs at a time')
  expect(error).toContain('pick nothing: then the statement at the cursor runs')
  expect(page.the('.sql-keys', '').textContent).toContain('runs one statement at a time, and 2 are picked')
})
it('a statement of a saved text runs as a text, and not as its revision', async () => {
  const { query } = said.query.orders
  const page = await edit({ ...served(said.rows.opened).answers, [ONE]: { ...said.query.orders, query: { ...query, sql: 'SELECT 1;\nSELECT 2', binds: [] } }, [`POST ${AT}/queries/binds`]: { binds: [] } })
  await editorOf(page)
  await later(400)
  expect(page.button('Run statement 1')).toBeTruthy()
  expect(page.text).toContain('Runs and jobs keeps it with the run')
  await page.press('Ctrl+Enter')
  await later(200)
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { sql: string }).sql)).toEqual(['SELECT 1'])
  expect(page.text).toContain('from app, statement 1')
})
it('of a query of Personal’s, which does not run here, nothing is asked', async () => {
  const days = said.query['personal:days']
  const page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: { ...days, query: { ...days.query, sql: 'SELECT 1;\nSELECT 2' } } })
  await editorOf(page)
  await later(400)
  expect(page.of('/binds', 'POST')).toEqual([])
  expect((await editorOf(page)).contentDOM.querySelector('.is-run')).toBeNull()
})
it('words that are picked to be copied raise no error, until they are run', async () => {
  const { page } = await several({ [`POST ${AT}/queries/binds`]: () => refused(400, 'SQL_UNREADABLE', 'line 1: the SQL holds a quote that never ends', 'Close it.', { at: { line: 1, column: 1, length: 2 } }) }, 11, 27)
  expect(page.text).not.toContain('never ends')
  await page.press('Ctrl+Enter')
  expect(page.text).toContain('line 3: the SQL holds a quote that never ends')
  expect(page.of('/rows', 'POST')).toEqual([])
})
it('a refused statement says its line in the box, marks the word, and leaves the cursor behind it', async () => {
  const error = { code: 'NO_SUCH_COLUMN', message: 'line 1: regin: there is no such column (ORA-00904)', hint: 'See its columns.', at: { line: 1, column: 12, length: 5 } }
  let now = told('ended', { how: 'failed', error })
  const { page, editor } = await several({ [CURSOR]: () => now }, 40)
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await later(200)
  expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('line 3: regin: there is no such column (ORA-00904)')
  expect(editor.contentDOM.querySelector('.sql-wrong')?.textContent).toBe('regin')
  const { main } = editor.state.selection
  expect([main.empty, editor.state.sliceDoc(0, main.head).endsWith('regin')]).toEqual([true, true])
  now = said.rows.opened
  await page.press('Ctrl+Enter')
  await later(200)
  expect(editor.contentDOM.querySelector('.sql-wrong')).toBeNull()
  expect(page.all('.error')).toEqual([])
})
it.each([
  ['lines over it move it', 0, '-- one\n', 'line 4: regin: ', 'regin'],
  ['a change of it leaves the line it had, and no mark', 13, 'x', 'line 3: regin: ', undefined],
])('a text that is typed in while its statement runs: %s', async (_name, from, insert, said, word) => {
  let now = told('opening')
  const { page, editor } = await several({ [CURSOR]: () => now }, 11, 27)
  await page.press('Ctrl+Enter')
  await settled()
  editor.dispatch({ changes: { from, insert } })
  now = told('ended', { how: 'failed', error: { code: 'NO_SUCH_COLUMN', message: 'line 1: regin: there is no such column', hint: '', at: { line: 1, column: 12, length: 5 } } })
  await later(3000)
  expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain(said)
  expect(editor.contentDOM.querySelector('.sql-wrong')?.textContent).toBe(word)
})
const NO_REGIN = told('ended', { how: 'failed', error: { code: 'NO_SUCH_COLUMN', message: 'line 1: regin: there is no such column', hint: '', at: { line: 1, column: 12, length: 5 } } })
const wrongIn = async (page: ShownPage) => (await editorOf(page)).contentDOM.querySelector('.sql-wrong')?.textContent
describe.each(['shows by itself', 'is chosen'])('a text of another tab that %s while a statement of the one before runs', (how) => {
  it.each([
    ['another one', 'SELECT 8;\nSELECT 9', 'line 3: regin: ', undefined, 'SELECT 8'],
    ['the same with lines over it', `-- theirs\n${SEVERAL}`, 'line 4: regin: ', 'regin', 'SELECT id, regin\nFROM orders WHERE region = :region'],
  ])('is what runs next, and has the mark on its own words only: %s', async (_name, theirs, says, word, next) => {
    const drafts = drafting()
    let now = told('opening')
    const page = await edit({ ...served(said.rows.opened).answers, [CURSOR]: () => now, ...drafts.answers, [ONE]: () => ({ ...said.query.orders, typed: drafts.typed }) })
    const take = drafts.answers[`POST ${AT}/queries/${ID}/draft`] as (asked: Asked) => object
    const stale = said.typed.stale.error
    page.answers[`POST ${AT}/queries/${ID}/draft`] = (asked: Asked) =>
      ((asked.body as { base: number }).base === drafts.typed.edit ? take(asked) : refused(409, stale.code, stale.message, stale.hint ?? ''))
    await write(page, SEVERAL)
    const editor = await editorOf(page)
    editor.dispatch({ selection: { anchor: 11, head: 27 } })
    const typedThere = () => { drafts.typed = { ...drafts.typed, sql: theirs, edit: 7, typed_at: '2026-12-22T15:00:00Z' } }
    if (how === 'is chosen') typedThere()
    await later(2000)
    await page.press('Ctrl+Enter')
    expect(ranAs(page)).toEqual(['SELECT id, regin'])
    if (how === 'is chosen') await page.press('Alt+N')
    else { typedThere(); await later(10_000) }
    expect(await sqlIn(page)).toBe(theirs)
    now = NO_REGIN
    await later(3000)
    expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain(says)
    expect(await wrongIn(page)).toBe(word)
    editor.dispatch({ selection: { anchor: word ? editor.state.doc.toString().indexOf('regin') : 0 } })
    await later(400)
    if (word) await page.fill(':region', 'EU')
    now = said.rows.opened
    await page.press('Ctrl+Enter')
    await later(200)
    expect(ranAs(page).slice(1)).toEqual([next])
    expect(await wrongIn(page)).toBeUndefined()
  })
})
it('what was refused of a query whose name another one has now marks nothing in that one, which runs as it is saved', async () => {
  const { page, replace } = await replaced()
  let now = told('opening')
  Object.assign(page.answers, served(said.rows.opened).answers, { [CURSOR]: () => now })
  await write(page, 'SELECT id, regin')
  await page.press('Ctrl+Enter')
  await settled()
  replace()
  await later(10_000)
  now = NO_REGIN
  await later(3000)
  expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('line 1: regin: ')
  expect(page.all('.sql').map((box) => box.shadowRoot?.querySelector('.sql-wrong'))).toEqual([null, null])
  expect(page.button('Run')).toBeTruthy()
  page.answers[ONE] = { ...said.query.orders, query: { ...said.query.orders.query, id: 'OTHER', rev: 1, latest: 1, sql: "SELECT 'theirs'", binds: [] } }
  await later(10_000)
  await page.press('Ctrl+Enter')
  await settled()
  expect(ranAs(page)).toEqual(['SELECT id, regin', 1])
})
it('an earlier revision that shows while an edit waits runs as that revision', async () => {
  const typed: Typed = { ...said.typed.some.typed, of: ID, sql: 'SELECT mine' }
  const answer = (asked: Asked) => ({ ...query(asked), typed })
  const page = await edit({ ...served(said.rows.opened).answers, ...drafting(typed).answers, [ONE]: answer }, '/l/acme/queries/orders?rev=1')
  await editorOf(page)
  await later(400)
  for (const name of said.earlier.query.binds ?? []) await page.fill(`:${name}`, 'EU')
  expect(page.button('Run rev 1')).toBeTruthy()
  await page.press('Ctrl+Enter')
  await later(200)
  expect(ranAs(page)).toEqual([1])
})
it('a very long text is what the button and the binds are of, as it is typed and when another tab’s takes its place', async () => {
  const drafts = drafting()
  const page = await edit({ ...served(said.rows.opened).answers, ...drafts.answers, [ONE]: () => ({ ...said.query.orders, typed: drafts.typed }) })
  const long = `-- ${'x'.repeat(COLOURED_MAX)}\n`
  await write(page, `${long}SELECT 1`)
  expect(page.button('Run the edit')).toBeTruthy()
  await write(page, `${long}SELECT 1;\nSELECT 2`)
  await later(2000)
  expect(page.button('Run statement 1')).toBeTruthy()
  const editor = await editorOf(page)
  editor.dispatch({ selection: { anchor: editor.state.doc.length } })
  await settled()
  expect(page.button('Run')).toBeTruthy() // it is not read at each step, and says no number until it is
  await later(300)
  expect(page.button('Run statement 2')).toBeTruthy()
  drafts.typed = { ...drafts.typed, sql: `${long}SELECT 'x`, edit: 7 }
  page.answers[`POST ${AT}/queries/binds`] = refused(400, 'SQL_UNREADABLE', 'a quote is never closed', 'Close it.')
  await later(10_000)
  expect(page.button('Run the edit')).toBeTruthy()
  await page.press('Ctrl+Enter')
  await settled()
  expect(ranAs(page)).toEqual([])
  expect(page.the('.problem', 'a quote is never closed')).toBeTruthy()
})
// "the last" is what the box has marked: an answer for a statement before it is told, and marks nothing
const LATE = { how: 'failed', error: { code: 'NO_SUCH_COLUMN', message: 'line 2: region: there is no such column', hint: '', at: { line: 2, column: 19, length: 6 } } } as const
it('a refusal that comes while another statement is on its way marks nothing in that one', async () => {
  let now = told('opening')
  const { page, editor } = await several({ [CURSOR]: () => now })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await settled()
  let answer: (said: object) => void = () => undefined
  page.answers[`POST ${ONE}/rows`] = () => new Promise((done) => { answer = done })
  page.answers[`${AT}/cursors/D`] = said.rows.opened
  editor.dispatch({ selection: { anchor: 0 } })
  await later(400)
  await page.press('Ctrl+Enter')
  now = told('ended', LATE)
  await later(3000)
  expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('line 4: region: ') // where it was asked
  expect(editor.contentDOM.querySelector('.sql-wrong')).toBeNull()
  answer({ ...said.begun, started: 'D' })
  await later(200)
  expect([editor.contentDOM.querySelector('.sql-wrong'), page.all('.error')]).toEqual([null, []])
  expect(page.text).toContain('from app, statement 1')
})
it('a key pressed while a statement is on its way sends nothing, and its refusal is marked', async () => {
  let answer: (said: object) => void = () => undefined
  const { page, editor } = await several({ [`POST ${ONE}/rows`]: () => new Promise((done) => { answer = done }), [CURSOR]: told('ended', LATE) })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  editor.dispatch({ selection: { anchor: 0 } })
  await later(400)
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toHaveLength(1)
  answer({ ...said.begun, started: 'C' })
  await later(200)
  expect(editor.contentDOM.querySelector('.sql-wrong')?.textContent).toBe('region')
})
it('nor while the question about production stands open for that one', async () => {
  let now = told('opening')
  const { page, editor } = await several({ [CURSOR]: () => now })
  await page.fill(':region', 'EU')
  await page.press('Ctrl+Enter')
  await settled()
  page.answers[`POST ${ONE}/rows`] = said.asks
  await page.fill('Profile', 'app-prod')
  editor.dispatch({ selection: { anchor: 0 } })
  await later(400)
  await page.press('Ctrl+Enter')
  expect(page.all('dialog')).toHaveLength(1)
  now = told('ended', LATE)
  await later(3000)
  expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('line 4: region: ')
  expect(editor.contentDOM.querySelector('.sql-wrong')).toBeNull()
  // what was asked about is the last still: its own refusal is marked
  page.answers[`POST ${ONE}/rows`] = refused(400, 'READ_ONLY_SQL', 'line 1: 1: no', '', { at: { line: 1, column: 8, length: 1 } })
  await page.press('Enter')
  await settled()
  expect(editor.contentDOM.querySelector('.sql-wrong')?.textContent).toBe('1')
})
it('a refusal before a cursor opens is placed too, and one of all the text keeps its line', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/rows`]: refused(400, 'READ_ONLY_SQL', 'line 2: the SQL reads a sequence', 'Leave it out.', { at: { line: 2, column: 2, length: 9 } }) })
  await write(page, 'SELECT\n s.nextval')
  await page.press('Ctrl+Enter')
  await settled()
  expect(page.the('.error', 'READ_ONLY_SQL').textContent).toContain('line 2: the SQL reads a sequence')
  expect((await editorOf(page)).contentDOM.querySelector('.sql-wrong')?.textContent).toBe('s.nextval')
})
it('F6 goes to the rows and back to the box', async () => {
  const { page } = await runs()
  const editor = await editorOf(page)
  editor.focus()
  await page.press('F6')
  expect(document.activeElement).toBe(page.the('[role=grid]', ''))
  await page.press('F6')
  expect(editor.hasFocus).toBe(true)
})
it('and says so when there are none yet', async () => {
  const page = await edit(served(said.rows.opened).answers)
  ;(await editorOf(page)).focus()
  await page.press('F6')
  expect(page.text).toContain('No rows to go to yet')
})
it('or when the last run gave none', async () => {
  const { page } = await runs(told('ended', LATE))
  ;(await editorOf(page)).focus()
  await page.press('F6')
  expect(page.text).toContain('No rows to go to yet')
})
it('the keys of the box stand under it: those that do something there', async () => {
  const keys = (page: ShownPage) => page.all('.sql-keys').map((line) => [...line.querySelectorAll('.keys')].map((one) => [...one.children].map((key) => key.textContent).join('+')))
  let page = await edit(served(said.rows.opened).answers)
  await editorOf(page)
  expect(keys(page)).toEqual([['Ctrl+Enter', 'Ctrl+Space', 'Ctrl+/', 'Ctrl+]', 'Ctrl+[', 'F6', 'Tab']])
  expect(page.all('.sql-keys .keys[aria-hidden]')).toEqual([]) // no button beside them says them
  close()
  page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: said.query['personal:days'] })
  await editorOf(page)
  expect(keys(page)).toEqual([]) // it is only read
  close()
  page = await open('/l/acme/queries', LIBRARY)
  await page.press('Alt+N')
  await editorOf(page)
  expect(keys(page)).toEqual([['Ctrl+Space', 'Ctrl+/', 'Ctrl+]', 'Ctrl+[', 'Tab']])
})
describe('the names that the box offers', () => {
  const offered = (editor: EditorView) => [...editor.dom.querySelectorAll('.cm-names [role=option]')].map((row) => `${row.firstChild?.textContent} (${row.lastChild?.textContent})`)
  const line = (page: ShownPage) => page.all('.sql-names > :first-child').map((one) => one.textContent)
  const end = (editor: EditorView) => { editor.focus(); editor.dispatch({ selection: { anchor: editor.state.doc.length } }) }
  it('are SQL’s, the text’s, its values’ and the last result’s', async () => {
    const { page } = await runs(said.rows.opened)
    expect(line(page)).toEqual(['SQL words, the names in the text, and the columns of the last result'])
    const editor = await editorOf(page)
    end(editor)
    await typeIn(editor, ' and not')
    expect(offered(editor)).toEqual(expect.arrayContaining(['note (last result)', 'not (SQL word)']))
    await typeIn(editor, 'e = :')
    expect(offered(editor)).toEqual([':region (value)'])
    expect(page.of('/scratch/names')).toEqual([])
  })
  it('are the last result’s while the profile is picked that it came from', async () => {
    const { page } = await runs(said.rows.opened)
    const [first = '', second = ''] = [...field(page, 'Profile').querySelectorAll('option')].map(({ value }) => value)
    expect([line(page)[0]?.includes('last result'), !!second]).toEqual([true, true])
    await page.fill('Profile', second)
    expect(line(page)).toEqual(['SQL words, and the names in the text'])
    await page.fill('Profile', first)
    expect(line(page)[0]).toContain('last result')
  })
  it('are none of another profile’s when its first run is refused', async () => {
    const { page, cursor } = await runs(said.rows.opened)
    const [first = '', second = ''] = [...field(page, 'Profile').querySelectorAll('option')].map(({ value }) => value)
    await page.fill('Profile', second)
    cursor.now = { ...said.rows.failed, state: 'ended', how: 'failed', error: { code: 'NO_SUCH_COLUMN', message: 'line 1: regin: there is no such column', hint: '' } }
    await page.press('Ctrl+Enter')
    await later(200)
    expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('regin')
    expect(line(page)).toEqual(['SQL words, and the names in the text'])
    await page.fill('Profile', first)
    expect(line(page)[0]).toContain('last result')
  })
  it('are none where it is only read', async () => {
    const page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: said.query['personal:days'] })
    await editorOf(page)
    expect(line(page)).toEqual([])
  })
  it('in a form: Esc closes the list, and the form only after that; Tab goes on in the form', async () => {
    const page = await open('/l/acme/queries', LIBRARY)
    await page.press('Alt+N')
    const editor = await editorOf(page)
    end(editor)
    await typeIn(editor, 'sel')
    expect([offered(editor), line(page)]).toEqual([['select (SQL word)'], ['SQL words, and the names in the text']])
    expect(pressIn(editor, 'Tab')).toBe(false)
    expect(pressIn(editor, 'Escape')).toBe(true)
    await settled()
    expect([offered(editor), page.all('dialog').length, editor.state.doc.toString()]).toEqual([[], 1, 'sel'])
    pressIn(editor, 'Escape')
    await settled()
    expect(page.all('dialog')).toEqual([])
  })
})
it('a text is read as the engine that is picked for it has it', async () => {
  const page = await open('/l/acme/queries', LIBRARY)
  await page.press('Alt+N')
  await page.fill('Engine', 'sqlite')
  await write(page, 'SELECT [order by]')
  const words = async () => [...(await editorOf(page)).contentDOM.querySelectorAll('.sql-word')].map((one) => one.textContent)
  expect(await words()).toEqual(['SELECT']) // the rest is a name there
  await page.fill('Engine', 'oracle')
  await settled()
  expect(await words()).toEqual(['SELECT', 'order', 'by'])
})
it('no profile on the engine says how to add one', async () => {
  const page = await open('/l/acme/queries/other', { [`${AT}/query/other`]: said.query.other })
  expect(page.button('Run').getAttribute('aria-disabled')).toBe('true')
  expect(page.text).toContain('toft --tenant acme vault add NAME --platform postgres')
})
it('in the Revisions tab no key runs the query', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`${ONE}/diff`]: said.diff }, '/l/acme/queries/orders?tab=revisions')
  await page.press('Ctrl+Enter')
  expect(page.of('/rows', 'POST')).toEqual([])
  expect(page.text).not.toContain('No value is given')
})
it('a second run closes the first one’s cursor', async () => {
  const { page } = await runs()
  await later(1000)
  await page.press('Ctrl+Enter')
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: 'left' }])
  expect(page.of('/rows', 'POST')).toHaveLength(2)
})
