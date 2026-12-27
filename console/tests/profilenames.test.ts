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
import { type Answers, close, later, level, open, refused, type ShownPage, START } from './page'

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

/** The Scratch page, on `profile`; `app` and `app-prod` are as `erp` and `erp-prod` are. */
function scratch(profile: string, sql = 'select 1 from ', more: Answers = {}, at = AT): Answers {
  const page = { ...said.page, profiles: [...said.page.profiles, ...said.page.profiles.map((one) => ({ ...one, name: one.name.replace('erp', 'app') }))] }
  return {
    [`${at}/queries`]: { ...QUERIES.library, own: 2, personal: 1 },
    [`${at}/queries/scratch/typed`]: { typed: { ...QUERIES.typed.none.typed, of: 'scratch', name: null, status: null, engine: null, sql, edit: 1, run: { profile, size: 200, kinds: {} } } },
    [`POST ${at}/queries/scratch/draft`]: QUERIES.typed.drafted, [`POST ${at}/queries/scratch/remember`]: {}, [`POST ${at}/scratch/binds`]: { binds: [] },
    [`${at}/scratch`]: page, [`POST ${at}/scratch`]: { ...page, left_s: 1800 }, [`${at}/scratch/ran`]: { texts: [] }, [`POST ${at}/scratch/ask_again`]: {}, [`${at}/scratch/names`]: said.names, ...more,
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
/** The line over the box as it shows: without what is for a screen reader alone. */
function line(page: ShownPage): string | undefined {
  const its = page.all('.sql-names')[0]?.cloneNode(true) as HTMLElement | undefined
  for (const one of its?.querySelectorAll('.hidden') ?? []) one.remove()
  return its?.textContent?.replace(/\s+/g, ' ').trim()
}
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
/** What a screen reader is told of the names, without a look at them. */
const heard = (page: ShownPage) => page.all('.sql-names [role=status]').map((one) => one.textContent?.trim())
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
    const { page, editor } = await onScratch(server)
    await page.click(page.button('Load them again'))
    server.reads(3000)
    await later(2500)
    expect(line(page)).toBe('Names of 3 tables and views of erpReading them again: 3,000 so farCancelAltC')
    expect(await offeredAfter(editor, 'cust')).toEqual(['customers (table)'])
    await page.press('Alt+C')
    await later(1500)
    expect(line(page)).toContain(`Read ${when(READ_AT)}.`)
    expect(notice.value?.text).toBe('Cancelled: the names of erp from before are still offered')
    expect(page.all('.names-failed').length).toBe(0)
  })
  it('says from the press on that it is being cancelled, and takes no second one', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = server.stops = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    await page.press('Alt+C')
    await later(5000) // a real worker is given a while
    expect(line(page)).toContain('It is being cancelled…')
    expect(line(page)).not.toContain('Reading')
    expect(page.button('Cancel').getAttribute('aria-disabled')).toBe('true')
    await page.press('Alt+C')
    await page.click(page.button('Cancel'))
    expect(asked(page, '/cancel')).toHaveLength(1)
    server.cancelled()
    await later(1500)
    expect([notice.value?.text, page.all('.names-failed').length]).toEqual(['Cancelled: no name of erp is kept', 0])
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
  })
  it('that another tab, a terminal or this page before a reload cancelled is no failure either', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = server.stops = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1200)
    close()
    const again = await onScratch(server)
    await later(1200)
    server.answers[`POST ${AT}/runs/RUNS1/cancel`] = refused(409, 'NOT_A_RUNNING_JOB', 'run RUNS1 is not a running job', 'See it with: toft runs show')
    await again.page.press('Alt+C') // it is under way since before the reload
    await later(1200)
    expect([line(again.page), notice.value]).toEqual([expect.stringContaining('It is being cancelled…'), null])
    server.cancelled()
    await later(2500)
    expect([notice.value?.text, again.page.all('.names-failed').length]).toEqual(['Cancelled: no name of erp is kept', 0])
  })
  it('whose cancel does not reach the console goes on, and can be cancelled again', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    const real = server.answers[`POST ${AT}/runs/RUNS1/cancel`] as object
    server.answers[`POST ${AT}/runs/RUNS1/cancel`] = refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.')
    await page.press('Alt+C')
    await later(300)
    expect([line(page)?.includes('Reading the names of erp'), notice.value?.text]).toEqual([true, 'the level is busy'])
    server.answers[`POST ${AT}/runs/RUNS1/cancel`] = real
    await page.press('Alt+C')
    await later(1500)
    expect(notice.value?.text).toBe('Cancelled: no name of erp is kept')
  })
  it('goes on to show, and can be cancelled, when a look that began before it is answered late', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    server.ends = false
    const { page } = await onScratch(server)
    const looks = server.holds(`${AT}/names/erp`)
    await later(30_100)
    expect(looks.waits()).toBe(1)
    await page.press('Alt+K')
    await later(300)
    looks.go()
    await later(1500)
    expect([line(page)?.includes('Reading them again'), page.button('Cancel').getAttribute('aria-disabled')]).toEqual([true, null])
    server.tables = TABLES.slice(0, 1)
    server.end()
    await later(1500)
    expect(line(page)).toContain('Names of 1 table of erp')
  })
  it('is what shows as it ends, whatever a look that began before it says later', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page } = await onScratch(server)
    const before = server.holds(`${AT}/names/erp`, 1)
    await later(30_100)
    expect(before.waits()).toBe(1)
    server.tables = TABLES.slice(0, 1)
    await page.press('Alt+K')
    await later(1500)
    expect(line(page)).toContain('Names of 1 table of erp')
    before.go()
    await later(300)
    expect(line(page)).toContain('Names of 1 table of erp')
  })
  it('is one however often it is pressed, and each has an id of its own', async () => {
    const server = new NamesServer(AT, 'erp')
    const { page } = await onScratch(server)
    const begins = server.holds(`POST ${AT}/names/erp/load`)
    await page.press('Alt+K')
    await page.press('Alt+K')
    await page.click(page.button(LOAD))
    expect(begins.waits()).toBe(1)
    begins.go()
    await later(1500)
    await page.press('Alt+K')
    await later(1500)
    expect(asked(page, '/load')).toHaveLength(2)
    expect(new Set(asked(page, '/load').map(({ once }) => once)).size).toBe(2)
  })
  it('that ended is over, also when the console does not say what is kept now', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    const real = server.answers[`${AT}/names/erp`] as object
    server.answers[`${AT}/names/erp`] = refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.')
    server.end()
    await later(1500)
    expect(line(page)).toContain('Load them again')
    expect(line(page)).toContain('The names of erp can’t be looked at now: the level is busy')
    server.answers[`${AT}/names/erp`] = real
    await later(31_000)
    expect(line(page)).not.toContain('can’t be looked at')
  })
  it('that ended does not run again, when a look that began before its end is answered after it', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    server.ends = false
    const { page, editor } = await onScratch(server)
    await page.press('Alt+K')
    await later(300)
    server.ends = true // of the columns that a dot reads meanwhile
    const before = server.holds(`${AT}/names/erp`, 1)
    await offeredAfter(editor, 'orders o where o.')
    await later(300)
    expect([before.waits(), server.look('erp').loading]).toEqual([1, 'S1']) // it says that the load runs
    server.answers[`${AT}/names/erp`] = refused(503, 'LEVEL_BUSY', 'the level is busy', 'Wait.')
    server.end()
    await later(2500)
    expect(line(page)).toContain('Load them again')
    before.go()
    await later(300)
    expect([line(page)?.includes('Load them again'), line(page)?.includes('Reading')]).toEqual([true, false])
  })
  it('that the console knows no more, as it started anew, is over: what came of it is in the names', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    server.end()
    server.answers[`${AT}/started/S1`] = refused(404, 'STARTED_NOT_FOUND', 'the console started no such call', 'It may have started anew.')
    await later(1500)
    expect([line(page)?.includes('Names of 3 tables and views of erp'), page.all('.names-failed').length, notice.value]).toEqual([true, 0, null])
  })
  it('that came too late kept nothing: it says why, and nothing failed', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    server.end(REAL.names.late)
    await later(1500)
    expect(notice.value).toMatchObject({ text: 'What was read is not kept: they were forgotten while the job ran', hint: expect.stringContaining('Load the names again') })
    expect([notice.value?.failed, page.all('.names-failed').length]).toEqual([undefined, 0])
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
  })
  it('tells a screen reader that it began and how it ended, and not each number on the way', async () => {
    const server = new NamesServer(AT, 'erp')
    server.ends = false
    const { page } = await onScratch(server)
    expect(heard(page)).toEqual([''])
    await page.press('Alt+K')
    await later(300)
    expect(heard(page)).toEqual(['Reading the names of erp'])
    server.reads(2000)
    await later(2500)
    expect([heard(page), line(page)?.includes('2,000 so far')]).toEqual([['Reading the names of erp'], true])
    server.end()
    await later(1500)
    expect(heard(page)).toEqual(['Read the names of 3 tables and views of erp'])
    await page.click(page.button('Forget them'))
    await later(300)
    expect(heard(page)).toEqual(['']) // the notice says it
    server.keep('erp')
    await page.press('Alt+K')
    await later(1500)
    server.cancelled()
    await later(1500)
    expect(heard(page)).toEqual([''])
    expect([notice.value?.text, page.all('[role=alert]').length]).toEqual(['Cancelled: the names of erp from before are still offered', 0]) // the notice is read out
    await page.press('Alt+K')
    await later(1500)
    server.end({ ...REAL.names.cancelled, errors: [{ code: 'DB_UNREACHABLE', message: 'the database did not answer', hint: '', field: null }] })
    await later(1500)
    expect([heard(page), page.the('[role=alert]', 'did not answer') && true]).toEqual([[''], true])
  })
  it('tells a screen reader nothing of a load of the profile that was left before its end was known', async () => {
    const server = new NamesServer(AT, 'erp', 'app')
    server.ends = false
    const { page } = await onScratch(server)
    await page.press('Alt+K')
    await later(1500)
    const after = server.holds(`${AT}/names/erp`, 1)
    server.end()
    await later(1500)
    expect(after.waits()).toBe(1)
    await page.fill('Run on', 'app')
    await later(300)
    after.go()
    await later(300)
    expect(heard(page)).toEqual([''])
  })
  it('says how many names are left out, and why', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp', { left_out: 1 })
    const { page } = await onScratch(server)
    expect(line(page)).toContain('1 name is left out: it can’t be typed.')
    expect(line(page)).toContain('Names of 3 tables and views of erp')
    server.keep('erp', { left_out: 2 })
    await later(31_000)
    expect(line(page)).toContain('2 names are left out: they can’t be typed.')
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
    server.moved('erp')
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
  it('that were forgotten are gone at once, whatever a look that began before says', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page, editor } = await onScratch(server)
    const before = server.holds(`${AT}/names/erp`)
    await later(30_100)
    const forgets = server.holds(`POST ${AT}/names/erp/forget`)
    await page.click(page.button('Forget them'))
    forgets.go()
    await later(100)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    before.go()
    await later(300)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    expect(await offeredAfter(editor, 'ord')).toEqual(['order by (SQL word)'])
  })
  it('that were forgotten do not come back until the next look: one that a dot began before them is over too', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page, editor } = await onScratch(server)
    const before = server.holds(`${AT}/names/erp`, 1)
    await offeredAfter(editor, 'orders o where o.')
    await later(300)
    const after = server.holds(`${AT}/names/erp`, 1)
    await page.click(page.button('Forget them'))
    await later(100)
    expect([before.waits(), after.waits()]).toEqual([1, 1])
    before.go()
    await later(300)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
    after.go()
    await later(300)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
  })
  it('leave the focus on the button that loads them, when their own button goes', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page } = await onScratch(server)
    page.button('Forget them').focus()
    await page.click(page.button('Forget them'))
    await later(300)
    expect(document.activeElement).toBe(page.button(LOAD))
    server.keep('erp')
    await later(31_000)
    page.button('Forget them').focus()
    server.ends = false
    await page.press('Alt+K')
    await later(300)
    expect(document.activeElement).toBe(page.button('Cancel'))
  })
  it('do not take the focus from where it is when they are forgotten', async () => {
    const server = new NamesServer(AT, 'erp')
    server.keep('erp')
    const { page, editor } = await onScratch(server)
    const forgets = server.holds(`POST ${AT}/names/erp/forget`)
    page.button('Forget them').focus()
    await page.click(page.button('Forget them'))
    editor.focus()
    const was = document.activeElement
    forgets.go()
    await later(300)
    expect([line(page)?.includes(LOAD), document.activeElement === was]).toEqual([true, true])
  })
  it('of a profile that was left behind are what comes of its own answers, and no other profile’s', async () => {
    const server = new NamesServer(AT, 'erp', 'app')
    server.keep('app')
    server.keep('erp')
    server.ends = false
    const { page } = await onScratch(server)
    const [begins, forgets] = [server.holds(`POST ${AT}/names/erp/load`), server.holds(`POST ${AT}/names/app/forget`)]
    await page.press('Alt+K')
    await page.fill('Run on', 'app')
    await later(300)
    expect(line(page)).toBe(`Names of 3 tables and views of appRead ${when(READ_AT)}.Load them againAltKForget themEnter`)
    await page.click(page.button('Forget them'))
    begins.go()
    await page.fill('Run on', 'erp')
    await later(300)
    forgets.go()
    await later(1500)
    expect(notice.value?.text).toBe('Forgot the names of 3 tables and views of app')
    expect(line(page)).toContain('Names of 3 tables and views of erpReading them again')
    server.end()
    await later(1500)
    expect(line(page)).toContain('Names of 3 tables and views of erpRead')
    await page.fill('Run on', 'app')
    await later(300)
    expect(line(page)).toBe(`SQL words, and the names in the text${LOAD}AltK`)
  })
  it('that are not loaded are said so with Ctrl+Space at a dot, with the key that loads them', async () => {
    const server = new NamesServer(AT, 'erp')
    const { page, editor } = await onScratch(server)
    expect(await offeredAfter(editor, 'orders o where o.')).toEqual([])
    pressIn(editor, 'Ctrl+Space')
    expect(offered(editor)).toEqual(['The names of erp are not loaded. Alt+K loads them'])
    server.ends = false
    await page.press('Alt+K')
    await later(1500)
    pressIn(editor, 'Ctrl+Space')
    expect(offered(editor)).toEqual(['The names of erp are being read'])
    server.ends = true
    server.end()
    await later(1500)
    pressIn(editor, 'Ctrl+Space')
    await later(1500)
    expect(offered(editor)).toEqual(['id (INTEGER)', 'region (TEXT)'])
    server.moved('erp')
    await later(31_000)
    pressIn(editor, 'Ctrl+Space')
    expect(offered(editor)).toEqual(['erp points somewhere else since its names were read. Alt+K loads them again'])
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
    const { page } = await onQuery(server, { [`POST ${AT}/query/orders/rows`]: { ...QUERIES.begun, started: 'C' }, [`${AT}/cursors/C`]: QUERIES.rows.opened, [`POST ${AT}/cursors/C/end`]: {} })
    await page.fill('Profile', DEV)
    await page.fill(':region', 'EU')
    await page.press('Ctrl+Enter')
    await later(400)
    await page.press('Alt+K')
    await later(1500)
    expect(page.button('Cancel').textContent).not.toContain('Alt')
    await page.click(page.button('Cancel'))
    await later(2500)
    expect(notice.value?.text).toBe(`Cancelled: no name of ${DEV} is kept`)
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
  it('are read once, however often they are asked for meanwhile', async () => {
    const server = kept()
    server.ends = false
    const { page, editor } = await onScratch(server)
    await offeredAfter(editor, 'orders o where o.')
    pressIn(editor, 'Ctrl+Space')
    pressIn(editor, 'Escape')
    await offeredAfter(editor, ' o.id = o.')
    expect([offered(editor), asked(page, '/columns').length]).toEqual([['Reading the columns of orders…'], 1])
  })
  it('of one profile say nothing of the table that another has with the same number', async () => {
    const server = new NamesServer(AT, 'erp', 'app')
    server.keep('erp')
    server.keep('app')
    server.fails = { code: 'DB_UNREACHABLE', message: 'the database did not answer', hint: '' }
    const { page, editor } = await onScratch(server)
    await offeredAfter(editor, 'orders o where o.')
    await later(500)
    server.fails = null
    await page.fill('Run on', 'app')
    await later(300)
    await offeredAfter(editor, 'id = o.')
    await later(1500)
    expect(offered(editor)).toEqual(['id (INTEGER)', 'region (TEXT)'])
  })
  it('that were left out as their names can’t be typed are said, also when none is left', async () => {
    const server = kept()
    const some = (columns: [string, string][], left_out: number) => server.keep('erp', { tables: [{ ...TABLES[0], columns, left_out }] as typeof TABLES })
    some([['id', 'INTEGER']], 1)
    const { editor } = await onScratch(server)
    pressIn(editor, 'Escape')
    expect(await offeredAfter(editor, 'orders o where o.')).toEqual(['id (INTEGER)'])
    expect(editor.dom.querySelector('.cm-menu-foot')?.textContent).toBe('1 column is left out: its name can’t be typed. ↓ to choose')
    some([], 2)
    await later(31_000)
    pressIn(editor, 'Ctrl+Space')
    expect(offered(editor)).toEqual(['2 columns are left out: their names can’t be typed'])
  })
  it('of names that are not those that are kept any more are not asked for twice, and the page says what is', async () => {
    const server = kept()
    const { page, editor } = await onScratch(server)
    server.moved('erp')
    await offeredAfter(editor, 'orders o where o.')
    await later(1500)
    expect(line(page)).toContain('erp points somewhere else since')
    expect([offered(editor), asked(page, '/columns').length, page.all('.names-failed').length]).toEqual([[], 1, 0])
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
  const two = () => {
    const server = new NamesServer(AT, 'erp-prod', 'app-prod')
    server.keep('erp-prod')
    server.keep('app-prod')
    return server
  }
  /** What was sent of a read, and to which profile. */
  const sent = (page: ShownPage) => page.asked.filter(({ method, path }) => method === 'POST' && /\/(load|columns)$/.test(path)).map(({ path, body }) => [path.split('/names/')[1], (body as { said?: boolean }).said])
  it.each([
    ['of a load', 'load', async ({ page }: Shown) => { await page.press('Alt+K') }],
    ['of columns', 'columns', async ({ editor }: Shown) => { await offeredAfter(editor, 'orders o where o.'); pressIn(editor, 'Ctrl+Space'); await later(100) }],
  ])('a question %s that comes once another profile is picked is not asked: a yes counts for the profile it was asked about', async (_what, path, asks) => {
    const server = two()
    const shown = await onScratch(server, 'erp-prod')
    const { page } = shown
    const begins = server.holds(`POST ${AT}/names/erp-prod/${path}`)
    await asks(shown)
    expect(begins.waits()).toBe(1)
    await page.fill('Run on', 'app-prod')
    await later(300)
    begins.go()
    await later(300)
    expect(questions(page)).toEqual([])
    await page.press('Alt+K')
    await later(300)
    expect(questions(page)[0]).toContain('`app-prod` is a profile of prod')
    await answer(page, 'Read the names')
    await later(1500)
    expect(sent(page)).toEqual([[`erp-prod/${path}`, false], ['app-prod/load', false], ['app-prod/load', true]])
  })
  it('a load that its yes began runs for its own profile, also when another is picked before the console has said so', async () => {
    const server = two()
    const { page } = await onScratch(server, 'erp-prod')
    await page.press('Alt+K')
    await later(300)
    const begins = server.holds(`POST ${AT}/names/erp-prod/load`)
    server.ends = false
    await answer(page, 'Read the names')
    await page.fill('Run on', 'app-prod')
    await later(300)
    begins.go()
    await later(300)
    expect([line(page)?.includes('Load them again'), line(page)?.includes('Cancel')]).toEqual([true, false])
    await page.fill('Run on', 'erp-prod')
    await later(1500)
    expect([line(page)?.includes('Reading'), line(page)?.includes('Cancel')]).toEqual([true, true])
  })
  it('a question that stands goes when another profile is picked', async () => {
    const { page, editor } = await onScratch(two(), 'erp-prod')
    await page.press('Alt+K')
    await later(300)
    expect(questions(page)).toHaveLength(1)
    await page.fill('Run on', 'app-prod')
    await later(300)
    expect(questions(page)).toEqual([])
    await page.fill('Run on', 'erp-prod')
    await later(300)
    expect([questions(page), sent(page)]).toEqual([[], [['erp-prod/load', false]]])
    await offeredAfter(editor, 'orders o where o.')
    pressIn(editor, 'Ctrl+Space')
    await later(300)
    await answer(page, 'Read its columns')
    await later(1500)
    expect(sent(page).at(-1)).toEqual(['erp-prod/columns', true])
  })
  it('a yes whose read was refused is over: the next press asks', async () => {
    const server = new NamesServer(AT, 'erp-prod')
    const { page } = await onScratch(server, 'erp-prod')
    await page.press('Alt+K')
    await later(300)
    const real = server.answers[`POST ${AT}/names/erp-prod/load`] as object
    server.answers[`POST ${AT}/names/erp-prod/load`] = refused(409, 'PROFILE_CHANGED', 'erp-prod was edited meanwhile', 'Look at it.')
    await answer(page, 'Read the names')
    expect(page.the('.names-failed', 'PROFILE_CHANGED')).toBeTruthy()
    expect(asked(page, '/scratch/ask_again')).toEqual([{ yes: 'N1' }])
    server.answers[`POST ${AT}/names/erp-prod/load`] = real
    await page.press('Alt+K')
    await later(300)
    expect(asked(page, '/load').at(-1)).not.toHaveProperty('yes')
    expect(questions(page)).toHaveLength(1)
  })
  it('a yes that holds goes on when another tab has read the columns already', async () => {
    const server = kept()
    const { page, editor } = await onScratch(server, 'erp-prod')
    await page.press('Alt+K')
    await later(300)
    await answer(page, 'Read the names')
    await later(1500)
    const number = server.kept.get('erp-prod')?.tables[0]?.number
    const read = server.answers[`POST ${AT}/names/erp-prod/columns`] as (asked: object) => object
    read({ body: { table: number, yes: 'N1' } }) // the other tab's
    await offeredAfter(editor, 'orders o where o.')
    await later(1500)
    expect([offered(editor), questions(page)]).toEqual([['id (INTEGER)', 'region (TEXT)'], []])
    expect(page.the('.scratch-band', 'open until').textContent).toContain('Runs on erp-prod, and its names, do not ask until then')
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
