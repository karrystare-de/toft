// Screen 21, Queries: the library, a query with its text and revisions, and the rows it gives.
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it, vi } from 'vitest'
import { ROW } from '../src/grid'
import { start } from '../src/levels'
import { hide, notice } from '../src/notices'
import { forgetDrafts } from '../src/screens/queries/drafts'
import { KEPT } from '../src/screens/queries/rows'
import type { Cell, Told } from '../src/screens/queries/shapes'
import { beside } from '../src/tabs'
import { REAL } from './answers'
import { type Answers, type Asked, close, later, open, refused, settled, type ShownPage, START } from './page'

afterEach(() => {
  close()
  forgetDrafts()
})
const { queries: said } = REAL
const AT = '/api/levels/acme'
const ONE = `${AT}/query/orders`
const LIBRARY = {
  [`${AT}/queries`]: ({ query }: Asked) => (query.text ? said.searched : said.library), [`${AT}/queries/last`]: said.last,
}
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
async function editorOf(page: ShownPage): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all('.sql').at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
const sqlIn = async (page: ShownPage) => (await editorOf(page)).state.doc.toString()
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
  expect(page.asked.filter(({ method }) => method !== 'GET')).toEqual([])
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
it('an empty level says how to make a query', async () => {
  const page = await open('/l/acme/queries', { [`${AT}/queries`]: { queries: [], found: 0, own: 0, personal: 0, tags: [] } })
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

it('a new query is saved as rev 1, and its page opens', async () => {
  const page = await open('/l/acme/queries', { ...LIBRARY, [`POST ${AT}/query/days/save`]: { ...said.saved, name: 'days', rev: 1 }, [`${AT}/query/days`]: said.query.other })
  await page.press('Alt+N')
  expect(page.the('dialog', 'New query').textContent).toContain('It must be one SELECT')
  await page.fill('Name', 'days')
  await page.fill('Engine', 'sqlite')
  await write(page, 'SELECT 1')
  await page.press('Ctrl+S')
  expect(page.of('/query/days/save', 'POST').map(({ body }) => body)).toEqual([{ sql: 'SELECT 1', engine: 'sqlite', after: 0 }])
  expect(page.text).toContain('Saved days as rev 1')
  expect(page.text).not.toContain("can't be undone") // it can be archived
  expect(window.location.pathname).toBe('/l/acme/queries/days')
})
it('what was typed for a new query is there again after it was closed, or refused', async () => {
  const page = await open('/l/acme/queries', { ...LIBRARY, [`POST ${AT}/query/days/save`]: refused(409, 'QUERY_EXISTS', 'there is a query `days`', 'Pick another name.') })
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

// -- its text -----------------------------------------------------------------------------------

const edit = async (more: Answers = {}, at = '/l/acme/queries/orders') => {
  const page = await open(at, { ...LIBRARY, [ONE]: query, ...binds, ...more })
  return page
}

it('a query shows its text, what it is, and when it was saved', async () => {
  const page = await edit()
  expect(await sqlIn(page)).toBe(sql)
  for (const part of ['Orders of one region.', '#sales', 'rev 2', 'Saved', 'Click the text to edit it.']) expect(page.text).toContain(part)
  expect(document.title).toContain('orders')
  expect(page.text).not.toContain('Asking for')
  expect(page.asked.filter(({ method }) => method !== 'GET')).toEqual([])
})
it('an edit is saved as a new revision, made from the one it began with', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: { ...said.saved, rev: 3, latest: 3 } })
  await write(page, `${sql}LIMIT 5`)
  expect(page.text).toContain('edited, not saved')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST').map(({ body }) => body)).toEqual([{ sql: `${sql}LIMIT 5`, engine: 'sqlite', after: 2 }])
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
  const page = await open('/l/acme/queries/orders', { [ONE]: orders, ...binds })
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
it('an edit is there when its reader comes back, in no storage and no address, and a reload asks first', async () => {
  const page = await edit()
  const asks = () => { const event = new Event('beforeunload', { cancelable: true }); window.dispatchEvent(event); return event.defaultPrevented }
  expect(asks()).toBe(false)
  await write(page, "SELECT 'typed-here'")
  expect(asks()).toBe(true)
  await page.click(page.the('.crumbs a', 'Queries'))
  expect(page.text).toContain('edited, not saved')
  await page.click(page.link('orders'))
  expect(await sqlIn(page)).toBe("SELECT 'typed-here'")
  expect(JSON.stringify([{ ...localStorage }, { ...sessionStorage }, window.history.state, window.location.href, document.title])).not.toContain('typed-here')
  await page.press('Alt+X')
  expect(await sqlIn(page)).toBe(sql)
  expect(asks()).toBe(false)
  await page.press('Alt+Z')
  expect(await sqlIn(page)).toBe("SELECT 'typed-here'")
})
it('an edit typed back to what is saved is no edit', async () => {
  const page = await edit()
  await write(page, 'SELECT 1')
  await write(page, sql)
  expect(page.text).not.toContain('edited, not saved')
})
it('an earlier revision is read, made the latest again, or edited', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: { ...said.saved, rev: 1, latest: 1, new: false } }, '/l/acme/queries/orders?rev=1')
  expect(await sqlIn(page)).toBe(said.earlier.query.sql)
  expect(page.text).toContain('Not the latest text.')
  await page.press('Ctrl+S')
  expect(page.of('/save', 'POST')[0]?.body).toEqual({ sql: said.earlier.query.sql, engine: 'sqlite', after: 2 })
  expect(window.location.search).toBe('')
  expect(notice.value?.text).toBe('Rev 1 of orders is the latest now')
  await page.press('Alt+Z') // the one that was the latest is again, from the text that the server has of it
  expect(page.of('/save', 'POST')[1]?.body).toEqual({ sql, engine: 'sqlite', after: 1 })
})
it('an edit that says what an earlier revision has makes that one the latest', async () => {
  const page = await edit({ [`POST ${ONE}/save`]: { ...said.saved, rev: 1, latest: 1, new: false } })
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
  const page = await edit({ [`POST ${ONE}/rename`]: { name: 'sales' }, [`${AT}/query/sales`]: said.query.orders, [`POST ${AT}/query/sales/rename`]: { name: 'orders' } })
  await page.press('Alt+E')
  await page.fill('The new name', 'sales')
  await page.press('Enter')
  expect(page.of('/orders/rename', 'POST')[0]?.body).toEqual({ to: 'sales' })
  expect(window.location.pathname).toBe('/l/acme/queries/sales')
  await page.press('Alt+Z')
  expect(page.of('/sales/rename', 'POST')[0]?.body).toEqual({ to: 'orders' })
  expect(window.location.pathname).toBe('/l/acme/queries/orders')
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
  await page.press('Alt+N')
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
  await page.press('Alt+S')
  expect(page.of('/compare', 'POST').map(({ body }) => body)).toEqual([{ rev: '2', sql: `${sql}LIMIT 5\n` }])
  expect(page.the('.changes .is-added', 'LIMIT 5')).toBeTruthy()
  expect(page.text).toContain('The edited text, not saved')
  expect(window.location.href).not.toContain('LIMIT')
  expect(document.activeElement).toBe(page.link('Revisions')) // what had the focus shows no more
})

// -- its rows -----------------------------------------------------------------------------------

const CURSOR = `${AT}/cursors/C`
const told = (state: string, more: Partial<Told> = {}): Told => ({ state, how: null, idle_s: 480, error: null, run_id: null, batches: 0, rows: 0, batch: null, ...more })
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
  expect(body).toEqual({ profile: 'app', size: 200, binds: [{ name: 'region', kind: 'text', value: 'EU' }], rev: 2, once: expect.any(String) })
  expect(cells(page)[1]?.[0]).toBe('9007199254740993')
  expect(page.text).toContain('The first 3 rows')
  expect(page.text).toContain('There are more. The cursor stays open while you are on this page')
})
it('a null, an empty text and a cut text each show as what they are', async () => {
  const rows: Cell[][] = [[null, ''], ['null', 'two\nlines'], ['١٢', { cut: 'long', size: 9000 }]]
  const columns = [{ name: 'a', type: 'large_string', kind: 'text' }, { name: 'b', type: 'large_string', kind: 'text' }]
  const { page } = await runs(told('open', { batches: 1, rows: 3, batch: { number: 1, columns, rows } }), { [`${CURSOR}/cell`]: { text: 'long, and all of it' } })
  expect(cells(page)).toEqual([['null', "''"], ['null', 'two ⏎ lines'], ['١٢', 'long…']])
  expect(page.all('.is-none').map((cell) => cell.textContent?.trim())).toEqual(['null']) // the text `null` is none
  const grid = page.the('[role=grid]', '')
  grid.focus()
  await page.press('Ctrl+End')
  await page.press('Enter')
  expect(page.of('/cell')[0]?.query).toEqual({ batch: '1', row: '2', column: '1' })
  expect(page.the('dialog', 'b, row 3').textContent).toContain('long, and all of it')
})
it('Ctrl+C copies the whole value of a cell', async () => {
  const { page } = await runs(said.rows.opened, { [`${CURSOR}/cell`]: said.cell })
  const copied = vi.fn<(text: string) => Promise<void>>(async () => undefined)
  vi.stubGlobal('navigator', { ...navigator, clipboard: { writeText: copied } })
  page.the('[role=grid]', '').focus()
  await page.press('ArrowDown')
  await page.press('Ctrl+C')
  await page.press('ArrowRight')
  await page.press('ArrowRight')
  await page.press('Ctrl+C')
  expect(copied.mock.calls).toEqual([['9007199254740993'], [said.cell.text]])
})
it('the next batch is asked for on request, and comes under the first', async () => {
  const { page, cursor } = await runs([said.rows.opened])
  expect(page.of('/next', 'POST')).toEqual([])
  cursor.now = said.rows.done
  await page.press('Alt+N')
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
  await page.press('Alt+X')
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
  const { page } = await runs()
  const ends = () => page.of('/end', 'POST').map(({ body }) => body)
  await write(page, 'SELECT 1')
  expect([goes(), ends()]).toEqual([true, []]) // it may stay, with its rows
  await page.press('Alt+X')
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
  await page.press('Alt+N')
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
    await page.press('Alt+N')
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
  await page.press('Alt+N')
  await later(300)
  expect(page.text).toContain('Rows 501 to 5,500')
  expect(cells(page)[0]).toEqual(first)
  expect(isIn(page)).toBe(picked)
  expect(top - grid.scrollTop).toBe(500 * ROW)
})
it('a reader of rows that went is at the first that are left', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: numbered(1, 1, KEPT) })])
  cursor.now = told('open', { batches: 2, rows: KEPT + 500, batch: numbered(2, KEPT + 1, 500) })
  await page.press('Alt+N')
  await later(300)
  expect(theGrid(page).scrollTop).toBe(0)
  expect(cells(page)[0]).toEqual(['501'])
})
it('a column keeps the width it had with the first rows', async () => {
  const { page, cursor } = await runs([told('open', { batches: 1, rows: KEPT, batch: numbered(1, 1, KEPT) })])
  const width = () => page.the('[role=columnheader].is-number', '').style.width
  const was = width()
  cursor.now = told('open', { batches: 2, rows: 2 * KEPT, batch: numbered(2, KEPT + 1, KEPT, 40) })
  await page.press('Alt+N')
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
  await page.press('Alt+X')
  const undo = notice.value?.undo
  await write(page, 'SELECT 2')
  await expect(undo?.()).rejects.toMatchObject({ code: 'EDITED_SINCE' })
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
    await page.press('Alt+N')
  }
  here = false
  await later(11_000)
  expect(page.text).toContain('This query is not here any more')
  expect(cells(page)).toHaveLength(3)
  expect(page.of('/end', 'POST').map(({ body }) => body)).toEqual([{ why: state === 'open' ? 'closed' : 'cancelled' }])
  cursor.now = told('ended', { how: state === 'open' ? 'closed' : 'cancelled', batches: 1, rows: 3 })
  await later(15_000)
  expect(page.text).toContain('Its query was not here any more, so its cursor was closed. The rows stay until you leave the page.')
  await page.press('Alt+N')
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
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { rev: number }).rev)).toEqual([2, 2])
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
  page.answers[`POST ${AT}/queries/binds`] = { binds: [] }
  await page.press('Ctrl+Enter')
  await settled()
  expect(page.of('/rows', 'POST').map(({ body }) => (body as { sql: string }).sql)).toEqual(['SELECT 3'])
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
  const { page } = await several({ [`POST ${AT}/queries/binds`]: () => refused(400, 'SQL_UNREADABLE', 'line 1: the SQL holds a quote that never ends', 'Close it.', { line: 1, column: 1, length: 2 }) }, 11, 27)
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
  page.answers[`POST ${ONE}/rows`] = refused(400, 'READ_ONLY_SQL', 'line 1: 1: no', '', { line: 1, column: 8, length: 1 })
  await page.press('Enter')
  await settled()
  expect(editor.contentDOM.querySelector('.sql-wrong')?.textContent).toBe('1')
})
it('a refusal before a cursor opens is placed too, and one of all the text keeps its line', async () => {
  const page = await edit({ ...served(said.rows.opened).answers, [`POST ${ONE}/rows`]: refused(400, 'READ_ONLY_SQL', 'line 2: the SQL reads a sequence', 'Leave it out.', { line: 2, column: 2, length: 9 }) })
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
  expect(keys(page)).toEqual([['Ctrl+Enter', 'Ctrl+/', 'Ctrl+]', 'Ctrl+[', 'F6', 'Tab']])
  expect(page.all('.sql-keys .keys[aria-hidden]')).toEqual([]) // no button beside them says them
  close()
  page = await open('/l/acme/queries/personal%3Adays', { [`${AT}/query/personal%3Adays`]: said.query['personal:days'] })
  await editorOf(page)
  expect(keys(page)).toEqual([]) // it is only read
  close()
  page = await open('/l/acme/queries', LIBRARY)
  await page.press('Alt+N')
  await editorOf(page)
  expect(keys(page)).toEqual([['Ctrl+/', 'Ctrl+]', 'Ctrl+[', 'Tab']])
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
