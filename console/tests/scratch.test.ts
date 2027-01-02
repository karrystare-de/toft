// The Scratch page, the first tab of screen 21: the statement at the cursor, what it runs on, the yes
// to production and when it ends, the draft, the values, and the texts that ran last.
import { EditorView } from '@codemirror/view'
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keysNow } from '../src/keys'
import { changed, notice } from '../src/notices'
import { forgetGiven, givenOf, holdValues } from '../src/screens/queries/given'
import { forgetKeepers } from '../src/screens/queries/keeper'
import type { LastText, Remembered, Typed } from '../src/screens/queries/shapes'
import { when } from '../src/time'
import { inPage } from '../src/undos'
import { REAL } from './answers'
import { typeIn } from './hands'
import { type Answers, type Asked, close, later, level, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(() => {
  forgetKeepers()
  forgetGiven()
  close()
})
const { scratch: said, queries: QUERIES } = REAL
const AT = '/api/levels/acme'
const HERE = '/l/acme/scratch'
const PAGE = said.page // a profile `erp` of dev and `erp-prod` of prod, both sqlite
const NONE: Typed = { ...QUERIES.typed.none.typed, of: 'scratch', name: null, status: null, engine: null }
const HALF_AN_HOUR = 1_800_000
const TABLES = [{ lake: 'sales', name: 'customers', columns: [['id', 'int64'], ['region', 'string']] }, { lake: 'sales', name: 'orders', columns: [['id', 'int64'], ['amount', 'double']] }]

/** The console's server, as far as this page asks it. */
class Server {
  typed: Typed
  profiles = PAGE.profiles
  /** Until when each yes holds, by its id; null for a question that waits. */
  yeses = new Map<string, number | null>()
  asked = 0
  readonly answers: Answers

  constructor({ sql = null, run = null, more = {}, of = 'acme' }: { sql?: string | null; run?: Remembered | null; more?: Answers; of?: string } = {}) {
    this.typed = { ...NONE, sql, run, edit: sql === null ? 0 : 1, typed_at: sql === null ? null : '2026-12-22T14:00:00Z' }
    const at = `/api/levels/${of}`
    const takes = ({ body }: Asked) => {
      const { sql: text } = body as { sql: string }
      this.typed = { ...this.typed, sql: text || null, edit: this.typed.edit + 1, typed_at: text ? '2026-12-22T15:00:00Z' : null }
      return { of: 'scratch', kept: true, draft: !!text, edit: this.typed.edit, typed_at: this.typed.typed_at, left_out: null }
    }
    this.answers = {
      [`${at}/queries`]: { ...QUERIES.library, own: 2, personal: 1 },
      [`${at}/queries/scratch/typed`]: () => ({ typed: this.typed }),
      [`POST ${at}/queries/scratch/draft`]: takes, [`POST ${at}/queries/scratch/left`]: takes,
      [`POST ${at}/queries/scratch/remember`]: ({ body }) => ({ of: 'scratch', run: body }),
      [`${at}/scratch`]: () => ({ profiles: this.profiles, left_s: null }),
      [`POST ${at}/scratch`]: ({ body }: Asked) => ({ profiles: this.profiles, left_s: this.left((body as { yes: string }).yes) }),
      [`${at}/scratch/ran`]: { texts: [] }, [`${at}/scratch/names`]: ({ query: { mark } }: Asked) => ({ left: 0, lost: 0, over: 0, mark: 'M', ...(mark === 'M' ? { same: true } : { tables: TABLES }) }),
      [`POST ${at}/scratch/binds`]: ({ body }: Asked) => ({ binds: [...new Set(((body as { sql: string }).sql.match(/:\w+/g) ?? []).map((name) => name.slice(1)))] }),
      [`POST ${at}/scratch/rows`]: ({ body }: Asked) => this.runs(body as Record<string, string | boolean | null>),
      [`POST ${at}/scratch/ask_again`]: ({ body }: Asked) => { this.yeses.delete((body as { yes: string }).yes); return {} },
      [`${at}/cursors/C`]: QUERIES.rows.opened, [`POST ${at}/cursors/C/end`]: {},
      ...more,
    }
  }
  left(yes?: string): number | null {
    const now = this.yeses.get(yes ?? '')
    return now && now > Date.now() ? (now - Date.now()) / 1000 : null
  }
  runs({ profile: on, yes, said: says }: Record<string, string | boolean | null>): unknown {
    const profile = this.profiles.find(({ name }) => name === on) ?? null
    if (!profile?.production) return { ...said.begun, started: 'C', profile }
    if (typeof yes === 'string' && says && this.yeses.get(yes) === null) this.yeses.set(yes, Date.now() + HALF_AN_HOUR)
    const left_s = this.left(yes as string)
    if (left_s) return { ...said.open, started: 'C', yes: { id: yes, left_s, holds_s: 1800 }, profile }
    const id = `Y${this.asked += 1}`
    this.yeses.set(id, null)
    return { ...said.asks, asks: [`This reads production: \`${on}\` is a profile of prod.`], yes: { id, left_s: null, holds_s: 1800 }, profile }
  }
}
const show = async (server = new Server(), address = HERE) => {
  const page = await open(address, server.answers)
  await editorOf(page)
  return page
}
/** What runs were asked for, in order. */
const runs = (page: ShownPage) => page.of('/scratch/rows', 'POST').map(({ body }) => body as Record<string, unknown>)
const ends = (page: ShownPage) => page.of('/scratch/ask_again', 'POST').map(({ body }) => (body as { yes: string }).yes)
const questions = (page: ShownPage) => page.all('[role=alertdialog]').map((one) => one.textContent?.replace(/\s+/g, ' ') ?? '')
const band = (page: ShownPage) => page.all('.scratch-band')[0]?.textContent?.replace(/\s+/g, ' ').trim()
const env = (page: ShownPage) => page.all('.card .on-what')[0]?.textContent
const ran = (page: ShownPage) => page.all('.scratch-ran')[0]?.textContent?.replace(/\s+/g, ' ').trim()
/** Have the answer to `to` wait until it is let go: how many wait, and what lets them. */
function held({ answers }: ShownPage, to: string): { waits: () => number; go: () => void } {
  const before = answers[to] as (asked: Asked) => unknown
  const waiting: (() => void)[] = []
  answers[to] = async (asked: Asked) => {
    const answer = before(asked) // as the console has it when it is asked
    await new Promise<void>((go) => { waiting.push(go) })
    return answer
  }
  return { waits: () => waiting.length, go: () => { for (const go of waiting.splice(0)) go() } }
}
const isOff = (button: HTMLElement) => button.getAttribute('aria-disabled') === 'true'

async function editorOf(page: ShownPage, which = '.sql'): Promise<EditorView> {
  const found = () => EditorView.findFromDOM(page.all(which).at(-1)?.shadowRoot?.querySelector('.cm-content') as HTMLElement)
  await vi.waitFor(async () => { await settled(); if (!found()) throw new Error(`no editor: ${page.text}`) }, { timeout: 5000 })
  return found() as EditorView
}
const textIn = async (page: ShownPage) => (await editorOf(page)).state.doc.toString()
// happy-dom tells of a selection while it is being set, and an editor refuses that; a browser does afterwards
window.addEventListener('selectionchange', (event) => event.stopImmediatePropagation(), true)
async function write(page: ShownPage, text: string): Promise<void> {
  const editor = await editorOf(page)
  editor.focus()
  editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: text }, selection: { anchor: text.length }, userEvent: 'input.type' })
  await settled()
}
/** Put the cursor at `anchor`, or pick what is up to `head`. */
async function pick(page: ShownPage, anchor: number, head = anchor): Promise<void> {
  (await editorOf(page)).dispatch({ selection: { anchor, head } })
  await settled()
}
async function run(page: ShownPage): Promise<void> {
  await page.press('Ctrl+Enter')
  await later(200)
}
/** Say yes to the question that stands; it takes none for half a second. */
async function yes(page: ShownPage): Promise<void> {
  await later(600)
  await page.click(page.button('Run it on production'))
  await later(200)
}

const TWO = 'select 1;\n\nselect id\nfrom orders'

describe('where it is', () => {
  it('is what Queries opens, before the list of saved queries, which has the address that it had', async () => {
    const page = await show()
    expect(page.the('nav a', 'Queries').getAttribute('href')).toBe(HERE)
    expect(page.all('.tabs a').map((tab) => [tab.textContent?.trim(), tab.getAttribute('href'), tab.getAttribute('aria-current')])).toEqual([
      ['Scratch', HERE, 'page'], ['Saved queries 3', '/l/acme/queries', null],
    ])
    await page.click(page.link('Saved queries'))
    expect(window.location.pathname).toBe('/l/acme/queries')
    expect(page.all('table.queries')).toHaveLength(1)
    expect(page.the('.tabs a', 'Saved queries').getAttribute('aria-current')).toBe('page')
  })
  it('in Global each level leads to its own, also from the address of before', async () => {
    await open('/global/queries', { [`${AT}/queries/count`]: { queries: 2 } })
    expect(window.location.pathname).toBe('/global/scratch')
    expect([...document.querySelectorAll('.levels a')].map((one) => one.getAttribute('href'))).toContain(HERE)
  })
  it('names no key to what it runs on before that is there', async () => {
    const goes = () => JSON.stringify(keysNow()).includes('To what it runs on')
    const { answers } = new Server()
    const page = await open(HERE, { ...answers, [`${AT}/scratch`]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') })
    expect([page.all('.scratch-on'), goes()]).toEqual([[], false])
    close()
    await show()
    expect(goes()).toBe(true)
  })
  it('looks without a run: nothing is posted before something is typed', async () => {
    const page = await show()
    await later(60_000)
    expect(page.asked.filter(({ method }) => method !== 'GET').map(({ path }) => path)).toEqual(['/api/levels/acme/pages/visit']) // that it was open, which is no run
    expect(page.text).toContain('Nothing typed yet: the box above is ready')
  })
})

describe('a run', () => {
  it('sends the statement at the cursor, and the button names it', async () => {
    const page = await show()
    await write(page, TWO)
    expect(page.button('Run statement 2')).toBeTruthy()
    await run(page)
    expect(runs(page)).toEqual([{ profile: 'erp', sql: 'select id\nfrom orders', size: 200, binds: [], once: expect.any(String), said: false }])
    expect(page.all('[role=grid]')).toHaveLength(1)
    expect(ran(page)).toBe('Statement 2 on erp dev select id from orders')
    await pick(page, 3)
    await page.click(page.button('Run statement 1'))
    await later(200)
    expect(runs(page).at(-1)?.sql).toBe('select 1')
  })
  it('picked words run alone, and two picked statements do not run', async () => {
    const page = await show()
    await write(page, TWO)
    await pick(page, 0, 8)
    await page.click(page.button('Run the picked text'))
    await later(200)
    expect(runs(page).at(-1)?.sql).toBe('select 1')
    await pick(page, 0, TWO.length)
    await run(page)
    expect(runs(page)).toHaveLength(1)
    expect(page.the('.error', 'ONE_STATEMENT').textContent).toContain('holds 2 statements')
    expect(isOff(page.button('Save as query…'))).toBe(true)
  })
  it('of a very long text, too, the button names the statement that would run, or none for a moment; and the rows have the name of the one that ran', async () => {
    const page = await show()
    await write(page, `select 1;\nselect 2;\nselect ':x${'x'.repeat(100_001)}'`)
    expect(page.button('Run statement 3')).toBeTruthy()
    await pick(page, 3)
    expect(page.the('.scratch-acts button', 'Run').textContent).toBe('RunCtrlEnter')
    await run(page)
    expect(runs(page).at(-1)?.sql).toBe('select 1')
    expect(ran(page)).toBe('Statement 1 on erp dev select 1')
    await later(300)
    expect(page.button('Run statement 1')).toBeTruthy()
    await pick(page, 12)
    await page.press('Ctrl+S')
    await later(600)
    expect(page.all('dialog')[0]?.textContent).toContain('Statement 2 becomes rev 1')
    close()
    forgetKeepers()
    const again = await show(new Server({ sql: `select 1;\nselect 2;\nselect 3 -- ${'x'.repeat(100_001)}` }))
    await pick(again, 0, 20)
    await run(again)
    expect(again.the('.error', 'ONE_STATEMENT').textContent).toContain('holds 2 statements')
    await again.press('Ctrl+S')
    await later(600)
    expect(again.all('dialog')).toEqual([])
  })
  it('with nothing to run the button says why, and the key does nothing', async () => {
    const page = await show()
    expect(isOff(page.the('.scratch-acts button', 'Run'))).toBe(true)
    await write(page, ' \n ')
    await run(page)
    expect(runs(page)).toEqual([])
  })
  it('Ctrl+S is never the browser’s own, also while there is nothing to save', async () => {
    await show()
    const event = new KeyboardEvent('keydown', { key: 's', code: 'KeyS', ctrlKey: true, bubbles: true, cancelable: true })
    document.body.dispatchEvent(event)
    expect(event.defaultPrevented).toBe(true)
    expect(document.querySelectorAll('dialog')).toHaveLength(0)
  })
  it('a statement that changes data is refused before anything is asked, on production too, and the cursor stands behind its word', async () => {
    for (const profile of ['erp', 'erp-prod']) {
      const server = new Server({ run: { profile, size: 50, kinds: {} } })
      const no = refused(403, 'READ_ONLY_SQL', 'line 1: `delete` changes data', 'Change data with the database’s own tools.', { at: { line: 1, column: 1, length: 6 } })
      server.answers[`POST ${AT}/scratch/binds`] = no
      const page = await show(server)
      await write(page, 'select 1;\ndelete from orders')
      await run(page)
      expect(page.the('.error', 'READ_ONLY_SQL').textContent).toContain('line 2: `delete` changes data')
      expect([runs(page), questions(page)]).toEqual([[], []])
      const { state } = await editorOf(page)
      expect([state.selection.main.head, state.selection.main.empty]).toEqual(['select 1;\ndelete'.length, true])
      close()
      forgetKeepers()
      forgetGiven()
    }
  })
  it('and when the console refuses only the run itself, no row comes and no question', async () => {
    const server = new Server()
    server.answers[`POST ${AT}/scratch/rows`] = () => refused(403, 'READ_ONLY_SQL', 'no', 'Not here.')
    const page = await show(server)
    await write(page, 'select 1')
    await run(page)
    expect(page.the('.error', 'READ_ONLY_SQL')).toBeTruthy()
    expect([page.all('[role=grid]'), questions(page)]).toEqual([[], []])
  })
  it('is not run by the second of two quick presses in quick capture, which was over it', async () => {
    const server = new Server({ more: { [`POST ${AT}/inbox/capture`]: () => ({ ...REAL.inbox.made.note, ...undoneBy() }), [`POST ${AT}/inbox/line`]: { title: 'Ask Bo', read: [], left: [], read_on: '2026-12-22' } } })
    const page = await show(server)
    await write(page, 'delete from orders')
    await page.press('Ctrl+Shift+Space')
    await page.fill('What to capture', 'Ask Bo')
    await page.press('Ctrl+Enter')
    expect(page.all('dialog.capture-box')).toEqual([])
    const { contentDOM } = await editorOf(page)
    contentDOM.focus()
    for (const gap of [0, 150, 200]) {
      await later(gap)
      await page.press('Ctrl+Enter', contentDOM)
    }
    await later(200)
    expect([page.of('/scratch/rows', 'POST').length, await textIn(page)]).toEqual([0, 'delete from orders'])
    await page.press('Ctrl+Enter', contentDOM)
    await later(200)
    expect(page.of('/scratch/rows', 'POST').length).toBe(1)
  })
  it('does not run a text that was changed while its values were asked for', async () => {
    const server = new Server()
    let answer: (said: object) => void = () => undefined
    server.answers[`POST ${AT}/scratch/binds`] = () => new Promise((is) => { answer = is })
    const page = await show(server)
    await write(page, 'select 1')
    await page.press('Ctrl+Enter')
    await write(page, 'select 2')
    answer({ binds: [] })
    await settled()
    expect(page.the('.error', 'TEXT_CHANGED')).toBeTruthy()
    expect(runs(page)).toEqual([])
  })
  it('a console that could not say the binds is asked for them again', async () => {
    const at = `POST ${AT}/scratch/binds`
    const { [at]: binds } = new Server().answers
    const page = await show(new Server({ more: { [at]: refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.') } }))
    await write(page, 'select 1')
    await run(page)
    expect([runs(page), page.text]).toEqual([[], expect.stringContaining('the level is busy')])
    page.answers[at] = binds ?? {}
    await run(page)
    expect(runs(page)).toHaveLength(1)
    expect(page.text).not.toContain('the level is busy')
  })
  it('nor on another profile than the one it was pressed for', async () => {
    const page = await show(new Server({ sql: 'select 1' }))
    await later(400)
    const binds = held(page, `POST ${AT}/scratch/binds`)
    await write(page, 'select 2')
    await page.press('Ctrl+Enter')
    expect(binds.waits()).toBe(1)
    await page.fill('Run on', 'erp-prod')
    binds.go()
    await settled()
    expect(page.the('.error', 'TEXT_CHANGED')).toBeTruthy()
    expect(runs(page)).toEqual([])
  })
  it('two presses in one breath are one run', async () => {
    const server = new Server()
    const answers: ((said: object) => void)[] = []
    server.answers[`POST ${AT}/scratch/rows`] = () => new Promise((is) => { answers.push(is) })
    const page = await show(server)
    await write(page, 'select 1')
    await later(400)
    await page.press('Ctrl+Enter')
    await page.press('Ctrl+Enter')
    expect(runs(page)).toHaveLength(1)
    answers[0]?.({ ...said.begun, started: 'C' })
    await settled()
    await page.press('Ctrl+Enter')
    expect(runs(page)).toHaveLength(2) // the next one is another run
  })
  it('F6 goes into the SQL, to the rows and back', async () => {
    const page = await show()
    await write(page, 'select 1')
    await run(page)
    await page.press('F6')
    expect(document.activeElement?.getAttribute('role')).toBe('grid')
    await page.press('F6')
    expect(document.activeElement?.classList.contains('sql')).toBe(true)
  })
  it('“Save all rows” sends what ran, and the console asks about production there itself', async () => {
    const server = new Server({ run: { profile: 'erp-prod', size: 50, kinds: {} } })
    server.answers[`${AT}/commands/db.download`] = QUERIES.save_form
    const page = await show(server)
    await write(page, 'select 1')
    await run(page)
    await yes(page)
    await page.press('Alt+S')
    await later(600)
    expect(page.all('dialog')[0]?.textContent).toContain('Save all rows of the Scratch page')
    expect(page.all('dialog')[0]?.textContent).toContain('Runs on erp-prod')
    expect(ends(page)).toEqual([])
  })
})

describe('what it runs on', () => {
  it('begins on the first profile that is not production’s, and says the environment beside the box', async () => {
    const server = new Server()
    server.profiles = [...PAGE.profiles].reverse()
    const page = await show(server)
    expect([(page.the('select', 'Run on') as HTMLSelectElement).value, env(page), band(page)]).toEqual(['erp', 'dev', undefined])
    await page.fill('Run on', 'erp-prod')
    expect(env(page)).toBe('prod')
    expect(band(page)).toContain('Production. The next run asks first.')
    expect(page.of('/queries/scratch/remember', 'POST').at(-1)?.body).toEqual({ profile: 'erp-prod', size: 200, kinds: {} })
    await page.press('Alt+P')
    expect(document.activeElement).toBe(page.the('select', 'Run on'))
  })
  it('a profile that became one of production shows as that within 15 seconds', async () => {
    const server = new Server()
    const page = await show(server)
    server.profiles = PAGE.profiles.map((one) => ({ ...one, environment: 'prod', production: true }))
    await later(16_000)
    expect([env(page), !!band(page)]).toEqual(['prod', true])
  })
  it('what the console says as it runs is what the page says, and not what it knew before', async () => {
    const server = new Server({ sql: 'select 1' })
    const page = await show(server)
    const turns = (environment: string, production = false) => { server.profiles = PAGE.profiles.map((one) => ({ ...one, environment, production })) }
    turns('test')
    await run(page)
    expect([env(page), ran(page), page.text.includes('erp, test, the statement')]).toEqual(['test', 'The statement on erp test select 1', true])
    turns('prod', true)
    await run(page)
    expect(questions(page)).toEqual([expect.stringContaining('`erp` is a profile of prod')])
    expect([env(page), band(page)]).toEqual(['prod', expect.stringContaining('The next run asks first')])
    await yes(page)
    expect([env(page), band(page), ran(page)]).toEqual(['prod', expect.stringContaining('open until'), 'The statement on erp prod select 1'])
    turns('dev')
    await run(page)
    expect([env(page), band(page), ran(page)]).toEqual(['dev', undefined, 'The statement on erp dev select 1'])
  })
  it('a run whose profile was changed as it began shows no row, and the page asks at once what it is now', async () => {
    const server = new Server({ sql: 'select 1' })
    server.answers[`${AT}/cursors/C`] = () => {
      server.profiles = PAGE.profiles.map((one) => ({ ...one, environment: 'prod', production: true }))
      return { ...QUERIES.rows.opened, state: 'ended', how: 'failed', rows: 0, batches: 0, batch: null, error: { code: 'PROFILE_CHANGED', message: '`erp` was changed', hint: 'Look at it.' } }
    }
    const page = await show(server)
    await run(page)
    expect(page.the('.error', 'PROFILE_CHANGED')).toBeTruthy()
    expect([env(page), page.all('[role=grid]')]).toEqual(['prod', []])
  })
  it('goes on with what it was on, and lets none take the place of a profile that is gone', async () => {
    const page = await show(new Server({ sql: 'select 1', run: { profile: 'old', size: 50, kinds: {} } }))
    expect((page.the('select', 'Run on') as HTMLSelectElement).value).toBe('')
    expect(page.text).toContain('It ran on old last, which is not offered here any more')
    await run(page)
    expect(runs(page)).toEqual([])
    await page.fill('Run on', 'erp')
    await run(page)
    expect(runs(page).at(-1)).toMatchObject({ profile: 'erp', size: 50 })
  })
  /** The server's answer on binds, as DuckDB has them. */
  const DOLLARS = { [`POST ${AT}/scratch/binds`]: ({ body }: Asked) => ({ binds: ((body as { sql: string }).sql.match(/\$\w+/g) ?? []).map((name) => name.slice(1)) }) }
  it('the lakes are a choice beside the profiles', async () => {
    const page = await show(new Server({ run: { profile: null, size: 200, kinds: {} }, more: DOLLARS }))
    expect((page.the('select', 'Run on') as HTMLSelectElement).selectedOptions[0]?.textContent).toBe('The lakes of acme')
    await page.fill('Rows at a time', '50')
    expect(page.of('/queries/scratch/remember', 'POST').at(-1)?.body).toEqual({ profile: null, size: 50, kinds: {} })
    await page.fill('Rows at a time', '200')
    expect(env(page)).toBe('lake tables')
    await write(page, "select ':x'")
    await run(page)
    expect(runs(page)).toEqual([{ profile: null, sql: "select ':x'", size: 200, binds: [], once: expect.any(String) }])
  })
  const OF_A_REGION = 'select id from sales.orders where region = $region'
  it('a statement over the lakes runs with a value for each bind, and its rows are saved with them', async () => {
    const page = await show(new Server({ run: { profile: null, size: 200, kinds: {} }, more: { ...DOLLARS, [`${AT}/commands/dataset.download`]: QUERIES.over_lakes.save_form } }))
    await write(page, OF_A_REGION)
    await later(400)
    expect(page.of('/scratch/binds', 'POST').at(-1)?.body).toEqual({ profile: null, sql: OF_A_REGION })
    await run(page)
    expect(runs(page)).toEqual([]) // it has no value yet
    await page.fill('$region', 'EU')
    await run(page)
    const binds = [{ name: 'region', kind: 'text', value: 'EU' }]
    expect(runs(page)).toEqual([{ profile: null, sql: OF_A_REGION, size: 200, binds, once: expect.any(String) }])
    await page.press('Alt+S')
    expect(page.the('dialog', 'Save all rows of the Scratch page').textContent).toMatch(/\$region is EU/)
  })
  it('a statement over the lakes is saved as a query over them', async () => {
    const page = await show(new Server({ run: { profile: null, size: 200, kinds: {} }, more: { ...DOLLARS, [`POST ${AT}/query/of_a_region/save`]: { id: 'Q', name: 'of_a_region', rev: 1 } } }))
    await write(page, OF_A_REGION)
    await later(400)
    await page.click(page.button('Save as query…'))
    expect(page.the('dialog', 'Save as query').textContent).toContain('a query that runs on the lakes.')
    await page.fill('Name', 'of_a_region')
    await page.press('Ctrl+Enter')
    await later(200)
    expect(page.of('/of_a_region/save', 'POST').map(({ body }) => body)).toEqual([{ sql: OF_A_REGION, engine: 'lakes', after: 0 }])
  })
  it('a bind that the lakes can’t read is told, and nothing runs', async () => {
    const unread = refused(400, 'UNBINDABLE', 'the SQL has a `?`', 'Name it: $day.')
    const page = await show(new Server({ run: { profile: null, size: 200, kinds: {} }, more: { [`POST ${AT}/scratch/binds`]: unread } }))
    await write(page, 'select ? from sales.orders')
    await run(page)
    expect(page.the('.error', 'UNBINDABLE').textContent).toContain('Name it: $day.')
    expect(runs(page)).toEqual([])
  })
  it('a level with no profile has its lakes, and says how to add one', async () => {
    const server = new Server()
    server.profiles = []
    const page = await show(server)
    expect(env(page)).toBe('lake tables')
    expect(page.text).toContain('toft --tenant acme vault add NAME --platform oracle')
  })
  it('a change that the lakes refuse leads to the form that makes it', async () => {
    const server = new Server({ run: { profile: null, size: 200, kinds: {} }, more: { [`${AT}/cursors/C`]: said.lakes_change } })
    const page = await show(server)
    await write(page, 'delete from sales.orders')
    await run(page)
    expect(page.the('.error', 'READ_ONLY_SQL').textContent).toContain('dataset.write')
    await page.press('Alt+G')
    expect(window.location.pathname).toBe('/l/acme/commands/dataset.write')
  })
})

describe('production', () => {
  const onProd = () => new Server({ sql: 'select 1', run: { profile: 'erp-prod', size: 50, kinds: {} } })
  it('asks before the first run, and a no runs nothing and can’t be said yes to any more', async () => {
    const page = await show(onProd())
    await run(page)
    expect(questions(page)).toEqual([expect.stringContaining('This reads production')])
    expect(questions(page)[0]).toMatch(/runs on erp-prod without asking until today \d\d:\d\d \(30 minutes\), or until you leave it/)
    expect(runs(page).at(-1)).toMatchObject({ said: false })
    await later(600)
    await page.press('Escape')
    await settled()
    expect([questions(page), ends(page), page.all('[role=grid]')]).toEqual([[], ['Y1'], []])
    await run(page)
    expect(questions(page)).toHaveLength(1)
    await page.fill('Run on', 'erp')
    await later(600)
    await page.press('Escape')
    expect(ends(page)).toEqual(['Y1', 'Y2']) // the one that was asked, whatever shows by then
  })
  it('after a yes it asks no more, and a red band says until when', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    expect(runs(page).at(-1)).toMatchObject({ yes: 'Y1', said: true, profile: 'erp-prod' })
    expect(page.all('[role=grid]')).toHaveLength(1)
    const at = new Date(Date.now() + HALF_AN_HOUR)
    expect(band(page)).toMatch(/^Production, open until today \d\d:\d\d\. Runs on erp-prod, and its names, do not ask until then, or until you leave this page\.\s*Ask again from now on/)
    expect(band(page)).toContain(`:${String(at.getMinutes()).padStart(2, '0')}.`)
    expect(page.all('.scratch-band.is-open')).toHaveLength(1)
    await later(60_000)
    await run(page)
    expect(questions(page)).toEqual([])
    expect(runs(page).at(-1)).toMatchObject({ yes: 'Y1', said: false })
  })
  it('the yes is for the statement that was asked about', async () => {
    const page = await show(onProd())
    await run(page)
    await write(page, 'select 2')
    await yes(page)
    expect(runs(page).map(({ sql }) => sql)).toEqual(['select 1', 'select 1'])
  })
  it('no notice says that the next run asks once it does not', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    await page.press('Alt+W')
    expect(notice.value?.text).toBe('The next run on erp-prod asks again')
    await run(page)
    await yes(page)
    expect([band(page)?.includes('open until'), notice.value]).toEqual([true, null])
  })
  it('a value that is none of its kind ends no yes', async () => {
    const server = onProd()
    const rows = server.answers[`POST ${AT}/scratch/rows`] as (asked: Asked) => unknown
    let wrong = false
    server.answers[`POST ${AT}/scratch/rows`] = (asked: Asked) => (wrong
      ? { ...said.begun, started: null, yes: null, problems: [{ field: 'n', message: 'x is no number', hint: 'Type digits.' }] } : rows(asked))
    const page = await show(server)
    await run(page)
    await yes(page)
    wrong = true
    await run(page)
    expect(runs(page)).toHaveLength(3)
    expect(band(page)).toContain('open until')
    wrong = false
    await run(page)
    expect([questions(page), runs(page).at(-1)?.yes]).toEqual([[], 'Y1'])
  })
  it('a yes whose run could not begin holds no longer: what the band says is what the next run does', async () => {
    const server = onProd()
    const rows = server.answers[`POST ${AT}/scratch/rows`] as (asked: Asked) => unknown
    let full = true
    server.answers[`POST ${AT}/scratch/rows`] = (asked: Asked) => { // the console takes the yes, and then has no place
      const answer = rows(asked)
      return full && (asked.body as { said: boolean }).said ? refused(409, 'TOO_MANY_CURSORS', 'eight are open', 'Close one.') : answer
    }
    const page = await show(server)
    await run(page)
    await yes(page)
    expect(page.the('.error', 'TOO_MANY_CURSORS')).toBeTruthy()
    expect([band(page), ends(page)]).toEqual([expect.stringContaining('The next run asks first'), ['Y1']])
    full = false
    await run(page)
    expect(questions(page)).toHaveLength(1)
    await yes(page)
    expect(band(page)).toContain('open until')
  })
  it('thirty minutes after the yes it asks again, however late the last run was', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    await later(HALF_AN_HOUR - 60_000)
    await run(page)
    expect(questions(page)).toEqual([])
    await later(60_000)
    expect(notice.value?.text).toBe('30 minutes have passed: the next run on erp-prod asks again')
    expect(band(page)).toContain('Production. The next run asks first.')
    await run(page)
    expect(questions(page)).toHaveLength(1)
    expect(runs(page).at(-1)?.yes).toBeUndefined()
  })
  it('“Ask again from now on” ends it at once, also when the console does not answer', async () => {
    const server = onProd()
    const page = await show(server)
    await run(page)
    await yes(page)
    await page.press('Alt+W')
    expect([ends(page), notice.value?.text]).toEqual([['Y1'], 'The next run on erp-prod asks again'])
    expect(band(page)).toContain('The next run asks first')
    await run(page)
    await yes(page)
    server.answers[`POST ${AT}/scratch/ask_again`] = refused(500, 'X', 'no answer', 'Wait.')
    await page.press('Alt+W')
    expect(band(page)).toContain('The next run asks first')
    await run(page)
    expect(questions(page)).toHaveLength(1)
  })
  it('an answer that comes after that says nothing of the yes: the band stays shut', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    const rows = held(page, `POST ${AT}/scratch/rows`)
    await run(page)
    expect(rows.waits()).toBe(1)
    await page.press('Alt+W')
    rows.go()
    await settled()
    expect(page.all('[role=grid]')).toHaveLength(1) // what began goes on
    expect([band(page), notice.value?.text]).toEqual([expect.stringContaining('The next run asks first'), 'The next run on erp-prod asks again'])
    await run(page)
    rows.go()
    await settled()
    expect(questions(page)).toHaveLength(1)
  })
  it.each([['held then', () => {}], ['held no more', (server: Server) => { server.yeses.clear() }]])('a newer yes is ended by no timer and no answer of an older one, which %s', async (_, before) => {
    const server = onProd()
    const page = await show(server)
    await run(page)
    await yes(page)
    const looks = held(page, `POST ${AT}/scratch`)
    before(server)
    await later(HALF_AN_HOUR / 2)
    expect(looks.waits()).toBe(1)
    server.yeses.clear() // the console started anew
    await run(page)
    await yes(page)
    expect(runs(page).at(-1)).toMatchObject({ yes: 'Y2', said: true })
    looks.go()
    await later(HALF_AN_HOUR / 2 + 60_000)
    expect([band(page), notice.value]).toEqual([expect.stringContaining('open until'), null])
    await run(page)
    expect([questions(page), runs(page).at(-1)?.yes]).toEqual([[], 'Y2'])
  })
  it('the page goes by the console’s clock each time it hears of a yes', async () => {
    const server = onProd()
    const page = await show(server)
    await run(page)
    await yes(page)
    for (const minutes of [20, 5]) { // the computer slept, say
      const until = Date.now() + minutes * 60_000
      server.yeses.set('Y1', until)
      await later(16_000)
      expect(band(page)).toContain(`open until ${when(until)}.`)
    }
    await later(5 * 60_000)
    expect(band(page)).toContain('The next run asks first')
  })
  it('the id of a yes stands in no address', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    await later(16_000)
    expect(page.of('/scratch', 'POST').at(-1)?.body).toEqual({ profile: 'erp-prod', yes: 'Y1' })
    expect(JSON.stringify(page.asked.map(({ path, query }) => [path, query]))).not.toContain('Y1')
  })
  it('a tab that shows again asks at once whether its yes holds', async () => {
    const server = onProd()
    const page = await show(server)
    await run(page)
    await yes(page)
    server.yeses.clear()
    document.dispatchEvent(new Event('visibilitychange'))
    await settled()
    expect(band(page)).toContain('The next run asks first')
  })
  it('a yes that the console ended shows as ended, and says so', async () => {
    const server = onProd()
    const page = await show(server)
    await run(page)
    await yes(page)
    server.yeses.clear()
    await later(16_000)
    expect(notice.value?.text).toContain('erp-prod was changed, or the console started anew')
    expect(band(page)).toContain('The next run asks first')
  })
  it('each profile has a yes of its own, and one that was said still holds when its profile is picked again', async () => {
    const server = onProd()
    server.profiles = [...PAGE.profiles, ...PAGE.profiles.filter(({ production }) => production).map((one) => ({ ...one, name: 'dwh' }))]
    const page = await show(server)
    await run(page)
    await yes(page)
    await page.fill('Run on', 'dwh')
    expect(band(page)).toContain('The next run asks first')
    await run(page)
    expect(questions(page)).toEqual([expect.stringContaining('dwh')])
    await later(600)
    await page.press('Escape')
    await page.fill('Run on', 'erp-prod')
    expect(band(page)).toContain('open until')
    await run(page)
    expect(questions(page)).toEqual([])
  })
  it('a yes is to the profile that was pressed for, also when another one was picked before the question came', async () => {
    const server = onProd()
    server.profiles = [...PAGE.profiles, ...PAGE.profiles.filter(({ production }) => production).map((one) => ({ ...one, name: 'dwh' }))]
    const page = await show(server)
    const begins = held(page, `POST ${AT}/scratch/rows`)
    await run(page)
    await page.fill('Run on', 'dwh')
    begins.go()
    await settled()
    expect(questions(page)).toEqual([expect.stringContaining('`erp-prod` is a profile of prod')])
    await later(600)
    await page.click(page.button('Run it on production'))
    begins.go()
    await settled()
    expect(runs(page).map(({ profile, yes: id, said: says }) => [profile, id, says])).toEqual([['erp-prod', undefined, false], ['erp-prod', 'Y1', true]])
    await run(page)
    begins.go()
    await settled()
    expect(questions(page)).toEqual([expect.stringContaining('`dwh` is a profile of prod')])
  })
  it('on a profile that is not production’s nothing is asked', async () => {
    const page = await show()
    await write(page, 'select 1')
    await run(page)
    expect([questions(page), band(page)]).toEqual([[], undefined])
  })
  it.each([
    ['another screen', (page: ShownPage) => page.click(page.the('nav a', 'Tasks')), 'You left the Scratch page: its cursor was closed, and erp-prod asks again.'],
    ['another screen, by G and its letter', async (page: ShownPage) => {
      page.all('#main')[0]?.focus()
      await page.press('G')
      await page.press('K')
    }, 'You left the Scratch page: its cursor was closed, and erp-prod asks again.'],
    ['the other tab', (page: ShownPage) => page.click(page.the('.tabs a', 'Saved queries')), 'You left the Scratch page: its cursor was closed, and erp-prod asks again.'],
    ['another level', (page: ShownPage) => page.press('Alt+3'), 'You left the Scratch page of acme: its cursor was closed, and production asks again there.'],
  ])('leaving for %s ends the yes and the cursor, and a line says so', async (_, leave, words) => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    await leave(page)
    await settled()
    expect(ends(page)).toEqual(['Y1'])
    expect(page.of('/cursors/C/end', 'POST')).toHaveLength(1)
    expect(page.the('.notice', 'You left').textContent).toContain(words)
  })
  it('and says so beside what can still be taken back', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    changed('Saved x as rev 1', inPage('acme', 'something in the page was changed', async () => undefined))
    await page.click(page.the('.tabs a', 'Saved queries'))
    expect(page.the('.notice', 'Saved x as rev 1').textContent).toContain('You left the Scratch page: its cursor was closed, and erp-prod asks again.')
    expect(page.the('.notice button', 'Undo')).toBeTruthy()
  })
  it('a tab that is closed ends them too, and shows closed when it comes back', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect(ends(page)).toEqual(['Y1'])
    expect(band(page)).toContain('The next run asks first')
    await run(page)
    expect(questions(page)).toHaveLength(1)
  })
  it('and as the browser is about to end the page, which may be the last that it hears', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    window.dispatchEvent(new Event('beforeunload', { cancelable: true }))
    expect(ends(page)).toEqual(['Y1'])
    window.dispatchEvent(new Event('pagehide'))
    expect([ends(page), page.of('/cursors/C/end', 'POST').length]).toEqual([['Y1'], 1])
  })
  it('leaving a page that asked, with no answer, ends the question', async () => {
    const page = await show(onProd())
    await run(page)
    window.dispatchEvent(new Event('pagehide'))
    expect(ends(page)).toEqual(['Y1'])
  })
  it('and no line says that a profile asks again of which nobody said yes', async () => {
    const page = await show(onProd())
    await run(page)
    await page.click(page.the('.tabs a', 'Saved queries'))
    expect([ends(page), notice.value]).toEqual([['Y1'], null])
  })
  it('a run that was on its way as the page was left says nothing later', async () => {
    const page = await show(onProd())
    await run(page)
    await yes(page)
    const rows = held(page, `POST ${AT}/scratch/rows`)
    await run(page)
    await page.click(page.the('.tabs a', 'Saved queries'))
    rows.go()
    await settled()
    expect(ends(page)).toEqual(['Y1'])
    notice.value = null
    await later(HALF_AN_HOUR + 60_000)
    expect(notice.value).toBeNull()
  })
})

describe('its text', () => {
  it('is kept as a draft, as it was typed, and is there again after a reload', async () => {
    const server = new Server()
    const page = await show(server)
    expect(page.the('.save-line', 'Kept').textContent).toBe('Kept as you type')
    await write(page, ' select 1\n')
    expect(page.the('.save-line', '').textContent).toBe('Typing…')
    await later(3000)
    expect(page.of('/queries/scratch/draft', 'POST').at(-1)?.body).toMatchObject({ sql: ' select 1\n' })
    expect(page.the('.save-line', 'Kept').textContent).toContain('Kept, ')
    close()
    forgetKeepers()
    expect(await textIn(await show(server))).toBe(' select 1\n')
  })
  it('each level has its own', async () => {
    const page = await show(new Server({ sql: 'select 1', more: { ...new Server({ of: 'borealis', sql: 'select 2' }).answers } }))
    expect(await textIn(page)).toBe('select 1')
    await page.press('Alt+3')
    expect(window.location.pathname).toBe('/l/borealis/scratch')
    expect(await textIn(page)).toBe('select 2')
  })
  it('a line that holds a password is not kept, and the page says so', async () => {
    const server = new Server()
    server.answers[`POST ${AT}/queries/scratch/draft`] = refused(422, 'SECRET_IN_TEXT', 'line 1 holds a password', 'Take it out.')
    const page = await show(server)
    await write(page, 'select 1 -- password=x')
    await later(3000)
    expect(page.the('.save-line', '').textContent).toBe('Not kept')
    expect(page.the('.unkept', 'SECRET_IN_TEXT')).toBeTruthy()
  })
  it('what was typed elsewhere shows, with an Undo', async () => {
    const server = new Server({ sql: 'select 1' })
    const page = await show(server)
    server.typed = { ...server.typed, sql: 'select 2', edit: 9 }
    await later(11_000)
    expect([await textIn(page), notice.value?.text]).toEqual(['select 2', 'The Scratch page was typed on elsewhere, and that text shows now'])
    await page.press('Alt+Z')
    expect(await textIn(page)).toBe('select 1')
  })
  it('in an archived tenant it stays on the page, which says so, and still runs', async () => {
    const levels = [...START.levels.slice(0, 1), level('acme', 2, 'blue', { status: 'archived' })]
    const server = new Server({ more: { '/api/start': { ...START, levels } } })
    const page = await show(server)
    await write(page, 'select 1')
    await later(20_000)
    expect(page.of('/queries/scratch/draft', 'POST')).toEqual([])
    expect(page.text).toContain('What you type is kept nowhere: acme is archived')
    expect(isOff(page.button('Save as query…'))).toBe(true)
    await run(page)
    expect(runs(page)).toHaveLength(1)
    expect(page.of('/queries/scratch/remember', 'POST')).toEqual([])
  })
})

describe('values', () => {
  it('each bind has a field, one with no value has the focus, and what is typed goes with the run alone', async () => {
    const page = await show()
    await write(page, 'select 1;\nselect :day, :n')
    await later(400)
    expect(page.text).toContain('Values of statement 2')
    await run(page)
    expect(runs(page)).toEqual([])
    expect(document.activeElement?.getAttribute('aria-invalid')).toBe('true')
    await page.fill(':day', 'tomorrow-9')
    await page.fill('What :n is', 'number')
    await page.fill(':n', '7')
    await run(page)
    expect(runs(page)[0]?.binds).toEqual([{ name: 'day', kind: 'text', value: 'tomorrow-9' }, { name: 'n', kind: 'number', value: '7' }])
    const others = page.asked.filter(({ path }) => !path.endsWith('/scratch/rows'))
    expect(JSON.stringify(others)).not.toContain('tomorrow-9')
    expect(window.location.href).not.toContain('tomorrow-9')
    expect(page.of('/queries/scratch/remember', 'POST').at(-1)?.body).toEqual({ profile: 'erp', size: 200, kinds: { day: 'text', n: 'number' } })
  })
  it('a statement that is refused shows no field of another, and one being typed keeps its own', async () => {
    const server = new Server()
    const asks = server.answers[`POST ${AT}/scratch/binds`] as (asked: Asked) => unknown
    server.answers[`POST ${AT}/scratch/binds`] = (asked: Asked) => (/delete|'$/.test((asked.body as { sql: string }).sql) ? refused(403, 'READ_ONLY_SQL', 'line 1: no', 'Fix it.') : asks(asked))
    const page = await show(server)
    await write(page, "select :day, '")
    await later(400)
    expect(page.all('.run-field')).toHaveLength(0)
    await write(page, 'select :day')
    await later(400)
    expect(page.all('.run-field')).toHaveLength(1)
    await write(page, "select :day, '")
    await later(400)
    expect(page.all('.run-field')).toHaveLength(1) // the text is not at its end yet
    await write(page, 'select :day;\ndelete from orders')
    await later(400)
    expect(page.all('.run-field')).toHaveLength(0)
  })
  it('while two pages of it show, as when one takes the other’s place, the first that goes takes none', () => {
    const { values } = givenOf('acme', 'scratch', null)
    const [one, other] = [holdValues('acme', 'scratch'), holdValues('acme', 'scratch')]
    values.day = { kind: 'text', value: 'tomorrow' }
    one()
    expect(Object.keys(values)).toEqual(['day'])
    other()
    expect(Object.keys(values)).toEqual([])
  })
  it('they are gone once the page is left', async () => {
    const page = await show()
    await write(page, 'select :day')
    await later(400)
    await page.fill(':day', 'tomorrow')
    await page.click(page.the('.tabs a', 'Saved queries'))
    await page.click(page.the('.tabs a', 'Scratch'))
    await editorOf(page)
    await later(400)
    expect(page.all<HTMLInputElement>('.run-field input').map(({ value }) => value)).toEqual([''])
  })
  it('a problem that the console has with one stands at its field', async () => {
    const server = new Server()
    server.answers[`POST ${AT}/scratch/rows`] = { ...said.begun, started: null, problems: [{ field: 'n', message: 'x is no number', hint: 'Type digits.' }] }
    const page = await show(server)
    await write(page, 'select :n')
    await later(400)
    await page.fill(':n', 'x')
    await run(page)
    expect(page.the('.problem', 'x is no number')).toBeTruthy()
    expect(page.all('.scratch-ran')).toEqual([])
  })
})

describe('Save as query', () => {
  const SAVED = { ...QUERIES.saved, id: 'Q', rev: 1, latest: 1 }
  it('gives the statement at the cursor a name, says so, and leaves the text', async () => {
    const server = new Server()
    server.answers[`POST ${AT}/query/orders_of_today/save`] = () => ({ ...SAVED, ...undoneBy() })
    const page = await show(server)
    await write(page, TWO)
    await page.press('Ctrl+S')
    await later(600)
    expect(page.all('dialog')[0]?.textContent).toContain('Statement 2 becomes rev 1 of a query that runs on sqlite')
    expect(isOff(page.the('dialog button', 'Save as query'))).toBe(true)
    await page.fill('Name', ' orders_of_today ')
    await page.fill('What it answers, in a few words', 'All of them')
    await page.press('Ctrl+Enter')
    expect(page.of('/query/orders_of_today/save', 'POST')[0]?.body).toEqual({ sql: 'select id\nfrom orders', engine: 'sqlite', after: 0, description: 'All of them' })
    expect(page.all('dialog')).toEqual([])
    expect(await textIn(page)).toBe(TWO)
    expect(page.the('.notice', 'Saved orders_of_today as rev 1')).toBeTruthy()
    expect(notice.value?.undo).toBeTruthy()
    await page.click(page.button('Open it'))
    expect(window.location.pathname).toBe('/l/acme/queries/orders_of_today')
  })
  it('has the name that was typed again for that statement, and no other', async () => {
    const page = await show(new Server())
    const name = () => page.all<HTMLInputElement>('dialog input')[0]?.value
    await write(page, TWO)
    await page.press('Ctrl+S')
    await page.fill('Name', 'orders_of_today')
    await page.press('Escape')
    await pick(page, 0)
    await page.press('Ctrl+S')
    expect([page.the('dialog', '').textContent?.includes('Statement 1 becomes'), name()]).toEqual([true, ''])
    await page.press('Escape')
    await write(page, 'select id\nfrom orders') // the same one, which has another number now
    await page.press('Ctrl+S')
    expect(name()).toBe('orders_of_today')
  })
  it('a name that is taken is said in the form, which stays', async () => {
    const server = new Server({ sql: 'select 1' })
    server.answers[`POST ${AT}/query/orders/save`] = refused(409, 'QUERY_EXISTS', 'there is a query `orders`', 'Pick another name.')
    const page = await show(server)
    await page.click(page.button('Save as query…'))
    await page.fill('Name', 'orders')
    await later(600)
    await page.press('Ctrl+Enter')
    expect(page.the('dialog .error', 'QUERY_EXISTS')).toBeTruthy()
  })
})

describe('the last texts that ran', () => {
  const [, , onProd, cut] = said.ran.texts as [LastText, LastText, LastText, LastText]
  const server = (sql: string | null = null) => new Server({ sql, more: { [`${AT}/scratch/ran`]: said.ran } })
  it('stand below, each with what it ran on, when and how it ended', async () => {
    const page = await show(server())
    const lines = page.all('.ran-texts tbody tr').map((row) => (row.textContent ?? '').replace(/\s+/g, ' '))
    expect(lines).toHaveLength(4)
    expect(lines[0]).toMatch(/delete from sales.orders.*lake tables.*failed/)
    expect(lines[2]).toMatch(/select count\(\*\) as n from orders.*erp-prod prod.*succeeded/)
  })
  it('one goes to the end of the box, as a statement of its own; the profile stays, and the one it ran on is offered', async () => {
    const page = await show(server('select 9 -- nine'))
    await page.click(page.the('.ran-texts button', 'select count(*)'))
    expect(await textIn(page)).toBe(`select 9; -- nine\n\n${onProd.sql}`)
    expect((page.the('select', 'Run on') as HTMLSelectElement).value).toBe('erp')
    expect(page.button('Run statement 2')).toBeTruthy()
    expect((await editorOf(page)).state.selection.main.head).toBe('select 9; -- nine\n\n'.length)
    expect(runs(page)).toEqual([])
    expect(page.the('.notice', 'Put at the end of the box').textContent).toContain('It ran on erp-prod, and the box is on erp.')
    await page.click(page.button('Pick erp-prod'))
    expect(env(page)).toBe('prod')
  })
  it.each([['another level', 'Alt+3'], ['Global', 'Alt+0']])('the notice of it names no profile while %s is open', async (_, keys) => {
    const page = await show(server('select 9'))
    await page.click(page.the('.ran-texts button', 'select count(*)'))
    await page.press(keys)
    const notice = page.the('.notice', 'In acme: ').textContent ?? ''
    for (const name of ['erp', 'select']) expect(notice).not.toContain(name)
    expect(notice).toContain('Pick where it ran')
  })
  it('Undo takes it out again', async () => {
    const page = await show(server('select 9'))
    await page.click(page.the('.ran-texts button', 'select count(*)'))
    await page.press('Alt+Z')
    expect(await textIn(page)).toBe('select 9')
  })
  it('are walked by keyboard: Alt+Q goes to the first one, and Enter puts the one with the focus in the box', async () => {
    const page = await show(server('select 9'))
    await page.press('Alt+Q')
    expect(document.activeElement).toBe(page.all('.ran-texts tbody tr')[0])
    await page.press('ArrowDown')
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(page.all('.ran-texts tbody tr')[2])
    await page.press('Enter')
    await settled()
    expect(await textIn(page)).toBe(`select 9;\n\n${onProd.sql}`)
    expect(runs(page)).toEqual([]) // it is put there, and runs when it is asked to
  })
  it('one that is in the box already is not put there twice: the cursor goes to it', async () => {
    const page = await show(server(`select 9;\n${onProd.sql};\nselect 8`))
    await page.click(page.the('.ran-texts button', 'select count(*)'))
    expect(await textIn(page)).toBe(`select 9;\n${onProd.sql};\nselect 8`)
    expect(page.button('Run statement 2')).toBeTruthy()
    expect(notice.value?.text).toContain('in the box already')
  })
  it('one that a password was left out of can’t be put back', async () => {
    const page = await show(server())
    const button = page.the('.ran-texts button', '<redacted>')
    expect([cut.whole, isOff(button)]).toEqual([false, true])
    await page.click(button)
    expect(await textIn(page)).toBe('')
  })
  it('are asked for again once a run is known, and once it ended', async () => {
    const page = await show(server('select 1'))
    const before = page.of('/scratch/ran').length
    await run(page)
    expect(page.of('/scratch/ran').length).toBeGreaterThan(before)
  })
})
describe('the names that the box offers', () => {
  const ON_LAKES: Remembered = { profile: null, size: 200, kinds: {} }
  const line = (page: ShownPage) => page.all('.sql-names > :first-child')[0]?.textContent
  const asked = (page: ShownPage) => page.of('/scratch/names').length
  /** What is offered once `text` is typed behind what stands there: each name with what it is. */
  async function offeredAfter(page: ShownPage, text: string): Promise<[name: string, kind: string][]> {
    const editor = await editorOf(page)
    editor.focus()
    editor.dispatch({ selection: { anchor: editor.state.doc.length } })
    await typeIn(editor, text)
    await settled()
    return [...editor.dom.querySelectorAll('.cm-names [role=option]')].map((row) => [row.firstChild?.textContent ?? '', row.lastChild?.textContent ?? ''])
  }
  it('over the lakes are their tables with their columns, and no letter asks for one', async () => {
    const page = await show(new Server({ sql: 'select 1 from ', run: ON_LAKES }))
    expect([line(page), asked(page)]).toEqual(['Names of 2 lake tables', 1])
    expect(await offeredAfter(page, 'ord')).toEqual([['sales.orders', 'lake table'], ['order by', 'SQL word'], ['order by all', 'SQL word']])
    expect(await offeredAfter(page, ', sales.')).toEqual([['customers', 'lake table'], ['orders', 'lake table']])
    expect(await offeredAfter(page, 'orders o where o.')).toEqual([['id', 'int64'], ['amount', 'double']])
    expect([asked(page), runs(page), page.of('/scratch/binds', 'POST')]).toEqual([1, [], []])
    await later(31_000)
    expect(page.of('/scratch/names').at(-1)?.query).toEqual({ mark: 'M' })
    expect(line(page)).toBe('Names of 2 lake tables')
  })
  it('on a profile are SQL’s and the text’s: nobody asks for a lake', async () => {
    const page = await show(new Server({ sql: 'select region_code from ', run: { ...ON_LAKES, profile: 'erp' } }))
    expect([line(page), asked(page)]).toEqual(['SQL words, and the names in the text', 0])
    expect(await offeredAfter(page, 'reg')).toEqual([['region_code', 'in the text']])
    expect(await offeredAfter(page, ' sales.')).toEqual([])
    await page.fill('Run on', '@lakes')
    expect([line(page), asked(page)]).toEqual(['Names of 2 lake tables', 1])
    expect((await offeredAfter(page, ' join ')).length).toBe(0)
    expect(await offeredAfter(page, 'sal')).toEqual([['sales.customers', 'lake table'], ['sales.orders', 'lake table'], ['sales', 'in the text']])
    await page.fill('Run on', 'erp')
    expect(await offeredAfter(page, ' sales.')).toEqual([])
  })
  it('are the last result’s too, while the box is on what it came from', async () => {
    const page = await show(new Server({ sql: 'select id from orders', run: { ...ON_LAKES, profile: 'erp' } }))
    await run(page)
    const isOffered = async () => (await offeredAfter(page, ' not')).some(([name, kind]) => name === 'note' && kind === 'last result')
    expect(line(page)).toBe('SQL words, and the names in the text, and the columns of the last result')
    expect(await isOffered()).toBe(true)
    await page.fill('Run on', 'erp-prod')
    expect([line(page), await isOffered()]).toEqual(['SQL words, and the names in the text', false])
    await page.fill('Run on', 'erp')
    expect(await isOffered()).toBe(true)
  })
  it('are the last result’s still after a run that was refused, which is when a name is looked for', async () => {
    const nope = { ...QUERIES.rows.failed, error: { code: 'NO_SUCH_COLUMN', message: 'line 1: nope: there is no such column', hint: 'See its columns.' } }
    let answer: unknown = QUERIES.rows.opened
    const page = await show(new Server({ sql: 'select id from orders', run: { ...ON_LAKES, profile: 'erp' }, more: { [`${AT}/cursors/C`]: () => answer } }))
    await run(page)
    answer = nope
    await run(page)
    expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('nope')
    expect(line(page)).toBe('SQL words, and the names in the text, and the columns of the last result')
    expect((await offeredAfter(page, ' not')).map(([name]) => name)).toContain('note')
  })
  it('are none of another profile’s while its first run is on, nor once that is refused', async () => {
    let answer: unknown = QUERIES.rows.opened
    const page = await show(new Server({ sql: 'select id from orders', run: { ...ON_LAKES, profile: 'erp' }, more: { [`${AT}/cursors/C`]: () => answer } }))
    await run(page)
    await page.fill('Run on', '@lakes')
    const without = line(page)
    answer = { ...QUERIES.rows.opened, state: 'opening', batch: null, batches: 0, columns: [] }
    await run(page)
    expect(line(page)).toBe(without)
    answer = { ...QUERIES.rows.failed, error: { code: 'NO_SUCH_COLUMN', message: 'line 1: nope: there is no such column', hint: 'See its columns.' } }
    await later(4000)
    expect(page.the('.error', 'NO_SUCH_COLUMN').textContent).toContain('nope')
    expect([line(page), without]).toEqual([without, 'Names of 2 lake tables'])
    await page.fill('Run on', 'erp')
    expect(line(page)).toContain('last result')
  })
  it('are the values’, by their names: a value itself is never offered', async () => {
    const page = await show(new Server({ sql: 'select 1 from t where region = :region', run: { ...ON_LAKES, profile: 'erp' } }))
    await later(400)
    await page.fill(':region', 'EU-secret')
    await write(page, 'select 1 from t where region = ')
    expect(await offeredAfter(page, ':')).toEqual([[':region', 'value']])
    await write(page, 'select 1 from t where day = :day and region = :re') // the console says its values after a pause, `re` too
    await later(400)
    expect(page.of('/scratch/binds', 'POST').length).toBeGreaterThan(1)
    expect(await offeredAfter(page, 'g')).toEqual([[':region', 'value']])
    await write(page, 'select 1 from t where day = :day and region = :')
    expect((await offeredAfter(page, 'r'))).toEqual([[':region', 'value']]) // what was half typed is no name
    const editor = await editorOf(page)
    editor.dispatch({ changes: { from: 0, to: editor.state.doc.length, insert: 'select ' }, selection: { anchor: 7 } })
    expect(await offeredAfter(page, 'EU')).toEqual([])
  })
  it('are said while they are read, some at a time, and when they can’t be', async () => {
    let now: object = { mark: 'A', left: 1, lost: 0, over: 0, tables: [TABLES[0], { ...TABLES[1], columns: [] }] }
    const page = await show(new Server({ sql: 'select o. from sales.orders o', run: ON_LAKES, more: { [`${AT}/scratch/names`]: () => now } }))
    expect(line(page)).toBe('Reading names: 1 of 2')
    await later(900) // as soon as Search goes on: with thousands of tables it is a minute, not five
    expect(asked(page)).toBeGreaterThan(5)
    now = { mark: 'B', left: 0, lost: 1, over: 0, tables: TABLES }
    await later(150)
    expect(line(page)).toBe('Names of 2 lake tables, 1 of them without columns')
    now = { mark: 'O', left: 0, lost: 0, over: 1, tables: TABLES }
    await later(31_000)
    expect(line(page)).toBe('Names of 2 lake tables, 1 of them without columns')
    now = { mark: 'C', left: 0, lost: 1, over: 1, tables: TABLES }
    await later(31_000)
    expect(line(page)).toBe('Names of 2 lake tables, 2 of them without columns')
    now = refused(500, 'NO_DISK', 'the disk is gone', 'Look at it.')
    await later(31_000)
    expect(line(page)).toBe('Names of 2 lake tables, and what is new in the lakes can’t be read now: the disk is gone. Look at it.')
    expect(await offeredAfter(page, ' join sales.ord')).toEqual([['orders', 'lake table']]) // those of before
  })
  it('stay as the page knows them while the console reads them anew, as after a restart', async () => {
    let now: object = { mark: 'A', left: 0, lost: 0, over: 0, tables: [...TABLES, { lake: 'sales', name: 'gone', columns: [['id', 'int64']] }] }
    const page = await show(new Server({ sql: 'select 1 from sales.orders o where ', run: ON_LAKES, more: { [`${AT}/scratch/names`]: () => now } }))
    now = { mark: '', left: null, lost: 0, over: 0 } // another page's look lists them
    await later(31_000)
    expect(line(page)).toBe('Reading the names of the lake tables…')
    expect(await offeredAfter(page, 'o.')).toEqual([['id', 'int64'], ['amount', 'double']])
    now = { mark: 'N', left: 2, lost: 0, over: 0, tables: [...TABLES.map((one) => ({ ...one, columns: [] })), { lake: 'sales', name: 'new', columns: [] }] }
    await later(200)
    expect(line(page)).toBe('Reading names: 1 of 3')
    expect(await offeredAfter(page, 'a')).toEqual([['amount', 'double']])
    expect(await offeredAfter(page, ' union select 1 from sales.')).toEqual([['orders', 'lake table'], ['customers', 'lake table'], ['new', 'lake table']])
    now = { mark: 'B', left: 0, lost: 0, over: 0, tables: [{ lake: 'sales', name: 'orders', columns: [['order_no', 'int64']] }] }
    await later(200)
    expect(await offeredAfter(page, 'orders p where p.')).toEqual([['order_no', 'int64']])
  })
  it('are not asked for while nobody sees the page, and at once when somebody does again', async () => {
    let hidden = false
    const was = Object.getOwnPropertyDescriptor(Document.prototype, 'hidden')
    Object.defineProperty(document, 'hidden', { configurable: true, get: () => hidden })
    const turn = async (to: boolean) => { hidden = to; document.dispatchEvent(new Event('visibilitychange')); await settled() }
    try {
      let left = 1
      const page = await show(new Server({ sql: 'select 1', run: ON_LAKES, more: { [`${AT}/scratch/names`]: () => ({ mark: `M${left}`, left, lost: 0, over: 0, tables: TABLES }) } }))
      await turn(true)
      await later(500)
      const then = asked(page)
      await later(20_000)
      expect(asked(page)).toBe(then) // though they are still being read
      left = 0
      await turn(false)
      await later(10)
      expect([asked(page) > then, line(page)]).toEqual([true, 'Names of 2 lake tables'])
      await turn(true)
      const last = asked(page)
      await turn(false)
      await later(10)
      expect(asked(page)).toBe(last + 1) // and not only after the 30 s
    } finally {
      if (was) Object.defineProperty(document, 'hidden', { ...was, configurable: true })
      else Reflect.deleteProperty(document, 'hidden')
    }
  })
  it('of a level without a lake table are SQL’s and the text’s', async () => {
    const page = await show(new Server({ sql: 'select 1', run: ON_LAKES, more: { [`${AT}/scratch/names`]: { mark: 'A', left: 0, lost: 0, over: 0, tables: [] } } }))
    expect(line(page)).toBe('There is no lake table yet: SQL words, and the names in the text')
  })
  it('none is offered over a text that is too long, and the line says so', async () => {
    const page = await show(new Server({ sql: '-- a comment\n'.repeat(8000), run: ON_LAKES }))
    expect(line(page)).toBe('No names are offered: the text is over 100,000 letters long')
  })
})
