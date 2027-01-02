// Screen 33, Trash: what is in a level's trash and for how many days still, an entry that is put
// back, one whose name is taken meanwhile, and the question before the trash is emptied.
import { afterEach, describe, expect, it } from 'vitest'
import { notice } from '../src/notices'
import type { Emptying, TrashEntry, TrashFound } from '../src/screens/storage/shapes'
import type { Run } from '../src/undos'
import { REAL } from './answers'
import { type Answers, type Asked, close, focused, later, madeBy, open, refused, settled, type ShownPage, START, undoneBy } from './page'

afterEach(close)
const LEVEL = '/api/levels/acme'
const TRASH = `${LEVEL}/storage/trash`
const AT = '/l/acme/storage/trash'
const ARCHIVED = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }

const agoDays = (n: number) => new Date(Date.now() - n * 86_400_000).toISOString()
const entry = (id: string, name: string, more: Partial<TrashEntry> = {}): TrashEntry => ({
  trash_id: id, name, kind: 'file', bytes: 1024, deleted_at: agoDays(2), days_left: 5, back: 'storage.restore', ...more,
})
const OLD = entry('T1', 'old-exports/november.csv', { deleted_at: agoDays(9), days_left: 0, bytes: 3 * 1024 })
const SCOPE = entry('T2', 'work/raw', { kind: 'scope', bytes: 5 * 1024 })
const TABLE = entry('T3', 'sales.orders_copy', { kind: 'lake table', back: 'dataset.restore', days_left: 1 })
const LINK = entry('T4', 'files/december', { kind: 'link', bytes: 0 })
const FOUR = [OLD, SCOPE, TABLE, LINK]

/** What the console says of a trash, by what it is asked. */
const trashOf = (all: readonly TrashEntry[], { query }: Pick<Asked, 'query'> = { query: {} }): TrashFound => {
  const left = all.filter(({ name, kind }) => `${name} ${kind}`.toLowerCase().includes((query.text ?? '').toLowerCase()))
  const of = { all: left, past: left.filter((one) => !one.days_left), kept: left.filter((one) => one.days_left) }
  const shown = query.which === 'past' || query.which === 'kept' ? of[query.which] : left
  const limit = Number(query.limit ?? 50)
  return {
    trash: shown.slice(0, limit), more: shown.length > limit, counts: { all: of.all.length, past: of.past.length, kept: of.kept.length },
    entries: all.length, bytes: all.reduce((sum, { bytes }) => sum + bytes, 0), past: all.filter((one) => !one.days_left).length, trash_days: 7,
  }
}
const goingOf = (all: readonly TrashEntry[]) => ({ ids: all.map((one) => one.trash_id), bytes: all.reduce((sum, { bytes }) => sum + bytes, 0), first: all.slice(0, 6) })
const emptyingOf = (all: readonly TrashEntry[]): Emptying => ({ past: goingOf(all.filter((one) => !one.days_left)), all: goingOf(all), trash_days: 7 })

interface Call { operation: string; params: Record<string, unknown> }
/** A console with this trash, whose calls work: a restore takes its entry out, and an emptying those it
 * names. `refuse` says why one is not done. */
function consoleWith(all: TrashEntry[], more: Answers = {}, refuse: (call: Call) => object | undefined = () => undefined) {
  const now = { trash: [...all] }
  const calls: Call[] = []
  const ended: (Record<string, unknown> & { runs_made?: Run[] })[] = []
  const start = (operation: string, does: (params: Record<string, unknown>) => { report: object; more?: object }) => ({
    [`POST ${LEVEL}/commands/${operation}/start`]: ({ body }: Asked) => {
      const { params } = body as Call
      calls.push({ operation, params })
      const error = refuse({ operation, params })
      const done = error ? { status: 'failed', errors: [error], report: {} } : { status: 'success', errors: [], ...does(params) }
      const { more: besides, ...said } = done as { more?: object }
      ended.push({ operation, ended: true, run_id: `R${ended.length}`, warnings: [], cut: {}, ...said, ...besides })
      return { problems: [], asks: [], started: `${ended.length - 1}` }
    },
  })
  const take = (id: unknown) => {
    const found = now.trash.find(({ trash_id }) => trash_id === id)
    now.trash = now.trash.filter((one) => one !== found)
    return found
  }
  const back = (operation: string) => start(operation, ({ trash_id, as_ }) => {
    const found = take(trash_id)
    const parts = (found?.name ?? '').split('/')
    if (as_) parts.splice(-1, 1, String(as_))
    const [scope = '', ...path] = parts
    const undo = undoneBy(() => { if (found) now.trash = [...now.trash, { ...found, trash_id: 'T9' }] }, { operation })
    if (operation === 'dataset.restore') return { report: { trash_id, table: found?.name, scope: 'lakes/sales' }, more: undo }
    return { report: { trash_id, kind: found?.kind, ...(found?.kind === 'scope' ? { scope: parts.join('/'), path: null } : { scope, path: path.join('/') }) }, more: undo }
  })
  const answers: Answers = {
    [TRASH]: (asked: Asked) => trashOf(now.trash, asked),
    [`${TRASH}/emptying`]: () => emptyingOf(now.trash),
    [`${LEVEL}/storage/scopes`]: () => ({ scopes: [], personal: [], trash: { entries: now.trash.length, bytes: 0, oldest: null, trash_days: 7 }, left: 0, warnings: [] }),
    [`${LEVEL}/changes`]: () => ({ changes: ended.flatMap((one) => one.runs_made ?? []).map((run) => ({ ...run, about: null })) }),
    ...back('storage.restore'), ...back('dataset.restore'),
    ...start('storage.gc', ({ only }) => {
      const gone = (only as string[]).flatMap((id) => take(id) ?? [])
      return { report: { emptied: gone, total_bytes: gone.reduce((sum, { bytes }) => sum + bytes, 0), skipped: 0 }, more: madeBy(`G${ended.length}`, { operation: 'storage.gc', undoable: false }) }
    }),
    ...Object.fromEntries(Array.from({ length: 12 }, (_, at) => [`${LEVEL}/started/${at}`, () => ended[at]])),
    ...more,
  }
  return { now, calls, answers }
}
const names = (page: ShownPage) => page.all('.trash-entry td:first-child').map((cell) => cell.textContent)
const row = (page: ShownPage, name: string) => page.the('.trash-entry', name).textContent?.replace(/\s+/g, ' ') ?? ''
const restoreOf = (page: ShownPage, name: string) => page.button(`Restore ${name}`)
const question = (page: ShownPage) => page.the('[role=alertdialog]', 'for good?')

describe('what is in the trash', () => {
  it('shows each entry by its name, kind, size, age and days left, as the server says them', async () => {
    const page = await open(AT, { [TRASH]: REAL.trash.list })
    expect(names(page)).toEqual(REAL.trash.list.trash.map(({ name }) => name))
    expect(row(page, 'old')).toMatch(/scope.*0 B.*past its 7 days.*Restore/)
    expect(row(page, 'later')).toMatch(/file.*3 B.*7 days.*Restore/)
    expect(row(page, 'sales.orders')).toMatch(/lake table.*1\.2 KiB.*7 days.*Restore/)
    expect(page.text).toContain('3 entries, 1.2 KiB. 1 is past 7 days. An entry is kept for 7 days at least. toft empties nothing by itself.')
    expect(page.the('table', 'What is in the trash, the oldest first')).toBeTruthy()
    expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
  })
  it('marks the last day, says that a link is one, and sets a name apart from its folders', async () => {
    const page = await open(AT, consoleWith(FOUR).answers)
    expect(page.the('.trash-entry .strong', '1 day').textContent).toBe('1 day')
    expect(row(page, 'december')).toContain('a link')
    expect(page.the('.trash-entry td:first-child', 'november').querySelector('.muted')?.textContent).toBe('old-exports/')
    expect(page.the('.trash-entry td:first-child', 'orders_copy').querySelector('.muted')?.textContent).toBe('')
  })
  it('says that nothing is past its days yet', async () => {
    const page = await open(AT, consoleWith([SCOPE]).answers)
    expect(page.text).toContain('1 entry, 5.0 KiB. None is past 7 days yet.')
  })
  it('shows a name as the text it is', async () => {
    const page = await open(AT, consoleWith([entry('T1', 'raw/<img src=x onerror=alert(1)>'), entry('T2', 'raw/a\u202egpj.exe')]).answers)
    expect(names(page)).toEqual(['raw/<img src=x onerror=alert(1)>', 'raw/a⟨202E⟩gpj.exe'])
    expect(page.all('table img')).toHaveLength(0)
  })
  it('is filtered by name or kind, and by whether its days are over', async () => {
    const page = await open(AT, consoleWith(FOUR).answers)
    await page.click(page.the('label.choice', 'Past 7 days'))
    expect(names(page)).toEqual([OLD.name])
    expect(page.of('/storage/trash').at(-1)?.query).toMatchObject({ which: 'past', limit: '50' })
    await page.type('Filter by name or kind', 'scope')
    expect(page.text).toContain('Nothing in the trash matches')
    expect(page.the('label.choice', 'All').textContent).toContain('1')
    expect(page.text).toContain('4 entries, 9.0 KiB. 1 is past 7 days.') // of the whole trash
    await page.press('Alt+X')
    expect(names(page)).toHaveLength(4)
  })
  it('comes a page at a time', async () => {
    const page = await open(AT, consoleWith(Array.from({ length: 120 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`))).answers)
    expect(names(page)).toHaveLength(50)
    expect(page.text).toContain('50 of 120 shown')
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(100)
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(120)
    expect(page.text).not.toContain('More entries')
  })
  it('says how many of those it was filtered to are shown', async () => {
    const all = Array.from({ length: 120 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`, { days_left: at < 60 ? 0 : 5 }))
    const page = await open(AT, consoleWith(all).answers)
    await page.click(page.the('label.choice', 'Past 7 days'))
    expect(page.text).toContain('50 of 60 shown')
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(60)
    expect(page.text).not.toContain('More entries')
  })
  it('is there at once for who comes back to it', async () => {
    let quiet = false
    const { answers } = consoleWith(FOUR)
    const page = await open(AT, { ...answers, [TRASH]: async (asked: Asked) => {
      while (quiet) await new Promise((done) => setTimeout(done, 100))
      return trashOf(FOUR, asked)
    } })
    await page.click(page.link('Usage'))
    quiet = true
    await page.press('Alt+ArrowLeft')
    expect(names(page)).toHaveLength(4)
    expect(page.text).toContain('4 entries, 9.0 KiB.')
    quiet = false
    await later(200)
  })
  it('says what waits there when it is empty, and how long', async () => {
    const page = await open(AT)
    expect(page.text).toContain('Nothing is in the trash')
    expect(page.text).toContain('waits here for 7 days at least. It can be restored until the trash is emptied.')
    expect(page.text).toContain('Files of the Library and documents have a trash of their own')
    expect(page.all('button').filter((one) => one.textContent?.includes('Empty the trash'))).toHaveLength(0)
  })
  it('does not say that it is asking when the server gave no answer', async () => {
    const page = await open(AT, { [TRASH]: refused(503, 'CATALOG_BUSY', 'the catalog is busy', 'Try again.') })
    expect(page.text).toContain('the catalog is busy')
    expect(page.text).not.toMatch(/Asking for the trash|Nothing is in the trash/)
  })
  it('has nothing to press in an archived tenant', async () => {
    const page = await open(AT, { '/api/start': ARCHIVED, ...consoleWith(FOUR).answers })
    expect(names(page)).toHaveLength(4)
    expect(page.all('.trash-entry button')).toHaveLength(0)
    expect(page.button('Empty the trash').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.button('Empty the trash'))
    expect(page.of('/emptying')).toHaveLength(0)
    expect(page.text).toContain('acme is archived: nothing in it can be changed')
  })
  it('says of a module’s own that only the module brings it back', async () => {
    const page = await open(AT, consoleWith([entry('T1', 'runtimes/dev', { kind: 'scope', back: null })]).answers)
    expect(row(page, 'runtimes/dev')).toContain('a module’s own')
    expect(page.all('.trash-entry button')).toHaveLength(0)
  })
  it('is the fifth tab, with how many entries there are, and where Usage’s card leads', async () => {
    const { answers } = consoleWith(FOUR)
    const page = await open('/l/acme/storage/usage', answers)
    expect(page.all('.tabs a').map((tab) => tab.textContent?.trim().replace(/\s+/g, ' '))[4]).toBe('Trash 4')
    await page.click(page.link('Open the trash'))
    expect(names(page)).toHaveLength(4)
    expect(document.title).toContain('Trash')
  })
})

describe('an entry that is put back', () => {
  it('goes where it was, says so with an Undo, and the focus goes to the row in its place', async () => {
    const { calls, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    restoreOf(page, SCOPE.name).focus()
    await page.click(restoreOf(page, SCOPE.name))
    expect(calls).toEqual([{ operation: 'storage.restore', params: { trash_id: 'T2' } }])
    expect(notice.value?.text).toBe('The scope work/raw is back where it was (storage.restore).')
    expect(names(page)).toEqual([OLD.name, TABLE.name, LINK.name])
    expect(focused()).toContain(`Restore ${TABLE.name}`)
    expect(page.the('.tabs a', 'Trash').textContent).toContain('3')
    await page.press('Ctrl+Z')
    expect(names(page)).toContain(SCOPE.name)
  })
  it('takes the row above when it was the last one, and the heading when it was the only one', async () => {
    const page = await open(AT, consoleWith([OLD, LINK]).answers)
    restoreOf(page, LINK.name).focus()
    await page.click(restoreOf(page, LINK.name))
    expect(focused()).toContain(`Restore ${OLD.name}`)
    await later(500)
    await page.click(restoreOf(page, OLD.name))
    expect(page.text).toContain('Nothing is in the trash')
    expect(document.activeElement?.tagName).toBe('H1')
  })
  it('leaves the focus where the reader took it meanwhile', async () => {
    const { answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    restoreOf(page, SCOPE.name).focus()
    const going = page.click(restoreOf(page, SCOPE.name))
    page.the('input', 'Filter by name').focus()
    await going
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Filter by name or kind')
  })
  it('is a lake’s to put back when it is a lake table', async () => {
    const { calls, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    await page.click(restoreOf(page, TABLE.name))
    expect(calls).toEqual([{ operation: 'dataset.restore', params: { trash_id: 'T3' } }])
    expect(notice.value?.text).toBe('sales.orders_copy is back where it was (dataset.restore).')
    await page.press('Alt+D')
    expect(window.location.pathname).toBe('/l/acme/lakes/sales.orders_copy')
  })
  it.each([
    [entry('T1', 'raw/2026/a b.csv'), '/l/acme/storage/scopes/raw', '?dir=2026'],
    [entry('T1', 'raw/a.csv'), '/l/acme/storage/scopes/raw', ''],
    [SCOPE, '/l/acme/storage/scopes/work%2Fraw', ''],
  ])('can be opened where it is now: %o', async (one, path, query) => {
    const page = await open(AT, consoleWith([one]).answers)
    await page.click(restoreOf(page, one.name))
    await page.press('Alt+D')
    expect(window.location.pathname + window.location.search).toBe(path + query)
  })
  it('says so when a lake’s alias is another one than it was', async () => {
    const note = "the alias 'erp' is taken, so the lake's alias is now 'erp-2'"
    const report = { trash_id: 'T1', kind: 'scope', scope: 'erp', path: null, note }
    const { answers } = consoleWith([entry('T1', 'erp', { kind: 'scope' })])
    const page = await open(AT, { ...answers, [`${LEVEL}/started/0`]: { operation: 'storage.restore', ended: true, run_id: 'R0', status: 'success', errors: [], warnings: [], cut: {}, report, ...madeBy('R0') } })
    await page.click(restoreOf(page, 'erp'))
    expect(notice.value).toMatchObject({ text: 'The scope erp is back where it was (storage.restore).', hint: "The alias 'erp' is taken, so the lake's alias is now 'erp-2'." })
  })
  it('says so when it is not in the trash any more', async () => {
    const gone = { code: 'TRASH_NOT_FOUND', message: 'nothing in the trash has this id', hint: 'toft storage trash lists it.' }
    const { now, answers } = consoleWith(FOUR, {}, () => gone)
    const page = await open(AT, answers)
    now.trash = [OLD]
    await page.click(restoreOf(page, SCOPE.name))
    expect(notice.value).toMatchObject({ text: gone.message, failed: true })
    expect(names(page)).toEqual([OLD.name])
    expect(page.all('.trash-refused')).toHaveLength(0)
  })
})

/** A key on the button that has the focus. As in a browser it presses that, unless somebody says no. */
async function pressIt(key: string, repeat = false): Promise<void> {
  const at = document.activeElement as HTMLElement
  if (at.dispatchEvent(new KeyboardEvent('keydown', { key, repeat, bubbles: true, cancelable: true }))) at.click()
  await settled()
}
describe('the Restore that takes the place of the one that was pressed', () => {
  const restored = async (one: TrashEntry, all = FOUR) => {
    const { calls, answers } = consoleWith(all)
    const page = await open(AT, answers)
    restoreOf(page, one.name).focus()
    await pressIt('Enter')
    expect(calls).toHaveLength(1)
    return { page, calls }
  }
  it.each(['Enter', ' '])('takes no second press for half a second: "%s"', async (key) => {
    const { page, calls } = await restored(OLD)
    for (const ms of [100, 320, 50]) { // 470 in all: a change may be made again after 400
      await later(ms)
      await pressIt(key)
    }
    expect(calls).toHaveLength(1)
    await later(60)
    await pressIt(key)
    expect(calls.map(({ params }) => params.trash_id)).toEqual(['T1', 'T2'])
    expect(names(page)).toEqual([TABLE.name, LINK.name])
  })
  it('takes none of a key that is held', async () => {
    const { calls } = await restored(OLD)
    for (let ms = 0; ms < 2000; ms += 100) {
      await later(100)
      await pressIt('Enter', true)
    }
    expect(calls).toHaveLength(1)
  })
  it.each([[SCOPE, 'ArrowDown', TABLE, LINK], [LINK, 'ArrowUp', TABLE, SCOPE]] as const)('is where the arrow leads that comes right after, and is walked on from: %o', async (one, key, beside, further) => {
    const { page } = await restored(one)
    await page.press(key)
    expect(focused()).toContain(`Restore ${beside.name}`)
    await page.press(key)
    expect(document.activeElement).toBe(page.the('.trash-entry', further.name))
  })
  it('is in a row before it when the next one is a module’s own, and an arrow goes on from there', async () => {
    const own = entry('T5', 'a runtime', { back: null })
    const { page } = await restored(SCOPE, [OLD, SCOPE, own, LINK])
    expect(focused()).toContain(`Restore ${OLD.name}`)
    await page.press('ArrowDown')
    expect(document.activeElement).toBe(page.the('.trash-entry', own.name))
  })
})

const TAKEN = { code: 'RESTORE_CONFLICT', message: 'old-exports:november.csv is taken again, by a file of 96.0 KiB, changed 2026-11-03 16:20', hint: 'Restore it under a free name.' }
const MISSING = { code: 'SCOPE_NOT_FOUND', message: 'its scope is in the trash too', hint: 'Restore the scope first.' }
describe('an entry whose place is taken', () => {
  const taken = () => consoleWith(FOUR, { [`${TRASH}/T1/place`]: { ...REAL.trash.place, free: 'november-2.csv' } },
    ({ params }) => (params.trash_id === 'T1' && [undefined, 'again.csv'].includes(params.as_ as string) ? TAKEN : undefined))
  it('says so under its row, with a free name to bring it back under', async () => {
    const { calls, answers } = taken()
    const page = await open(AT, answers)
    await page.click(restoreOf(page, OLD.name))
    expect(page.the('.trash-refused', 'RESTORE_CONFLICT').textContent).toContain(TAKEN.message)
    expect(notice.value).toBeNull()
    expect((document.activeElement as HTMLInputElement).value).toBe('november-2.csv')
    await later(500)
    await page.press('Enter')
    expect(calls.at(-1)?.params).toEqual({ trash_id: 'T1', as_: 'november-2.csv' })
    expect(notice.value?.text).toBe('old-exports/november-2.csv is back under its new name (storage.restore).')
    expect(page.all('.trash-refused')).toHaveLength(0)
    expect(focused()).toContain(`Restore ${SCOPE.name}`)
  })
  it('keeps what was typed when that is taken too, and takes no empty name', async () => {
    const { calls, answers } = taken()
    const page = await open(AT, answers)
    await page.click(restoreOf(page, OLD.name))
    await later(500)
    await page.fill('Bring it back as', '  ')
    expect(page.button('Use this name').getAttribute('aria-disabled')).toBe('true')
    await page.press('Enter')
    expect(calls).toHaveLength(1)
    await page.fill('Bring it back as', 'again.csv')
    await page.press('Enter')
    expect(calls.at(-1)?.params.as_).toBe('again.csv')
    expect((page.the('.trash-refused', 'RESTORE_CONFLICT').querySelector('input') as HTMLInputElement).value).toBe('again.csv')
  })
  it('is left in the trash with Esc, and the focus is on its row again', async () => {
    const { calls, answers } = taken()
    const page = await open(AT, answers)
    await page.click(restoreOf(page, OLD.name))
    await page.press('Escape')
    expect(page.all('.trash-refused')).toHaveLength(0)
    expect(focused()).toContain(`Restore ${OLD.name}`)
    expect(calls).toHaveLength(1)
    expect(names(page)).toHaveLength(4)
  })
  it('has its scope restored first when that is in the trash too', async () => {
    const { calls, now, answers } = consoleWith([{ ...OLD, name: 'work/raw/a.csv' }, SCOPE], { [`${TRASH}/T1/place`]: { free: null, scope_trash_id: 'T2' } },
      ({ params }) => (params.trash_id === 'T1' && now.trash.some(({ trash_id }) => trash_id === 'T2') ? MISSING : undefined))
    const page = await open(AT, answers)
    await page.click(restoreOf(page, 'work/raw/a.csv'))
    expect(page.text).not.toContain('Bring it back as')
    expect(focused()).toContain('Restore the scope first')
    await later(500)
    await page.click(document.activeElement as HTMLElement)
    expect(calls.at(-1)).toEqual({ operation: 'storage.restore', params: { trash_id: 'T2' } })
    expect(names(page)).toEqual(['work/raw/a.csv'])
    expect(page.all('.trash-refused')).toHaveLength(0)
    expect(focused()).toContain('Restore work/raw/a.csv')
    await later(500)
    await page.click(document.activeElement as HTMLElement)
    expect(names(page)).toHaveLength(0)
  })
  it('waits for its scope when that is on its way by its own row', async () => {
    const start = `POST ${LEVEL}/commands/storage.restore/start`
    const { now, calls, answers } = consoleWith([{ ...OLD, name: 'work/raw/a.csv' }, SCOPE], { [`${TRASH}/T1/place`]: { free: null, scope_trash_id: 'T2' } },
      ({ params }) => (params.trash_id === 'T1' && now.trash.some(({ trash_id }) => trash_id === 'T2') ? MISSING : undefined))
    const page = await open(AT, answers)
    await page.click(restoreOf(page, 'work/raw/a.csv'))
    await later(500)
    const answer = answers[start] as (asked: Asked) => unknown
    let done = () => {}
    page.answers[start] = async (asked: Asked) => { await new Promise<void>((give) => { done = give }); return answer(asked) }
    const [own] = page.all('.trash-entry').filter((one) => one.textContent?.includes('5.0 KiB')).map((one) => one.querySelector('button'))
    await page.click(own as HTMLElement)
    const scopeFirst = page.the('.trash-refused button', 'Restore the scope first')
    expect(scopeFirst.getAttribute('aria-disabled')).toBe('true')
    await page.click(scopeFirst)
    done()
    await settled()
    expect(calls.map(({ params }) => params.trash_id)).toEqual(['T1', 'T2'])
    expect(names(page)).toEqual(['work/raw/a.csv'])
    expect(page.all('.trash-refused')).toHaveLength(0)
  })
  it('says so when its scope was restored by somebody else, and offers that no more', async () => {
    const gone = { code: 'TRASH_NOT_FOUND', message: 'nothing in the trash has this id', hint: 'toft storage trash lists it.' }
    const { now, answers } = consoleWith([{ ...OLD, name: 'work/raw/a.csv' }, SCOPE], { [`${TRASH}/T1/place`]: { free: null, scope_trash_id: 'T2' } }, ({ params }) => (params.trash_id === 'T1' ? MISSING : gone))
    const page = await open(AT, answers)
    await page.click(restoreOf(page, 'work/raw/a.csv'))
    now.trash = now.trash.filter(({ trash_id }) => trash_id !== 'T2')
    await later(500)
    await page.press('Alt+Y')
    expect(notice.value).toMatchObject({ text: gone.message, failed: true })
    expect(page.all('.trash-refused')).toHaveLength(0)
    expect(names(page)).toEqual(['work/raw/a.csv'])
  })
  it('is back where it was when its own name is given again', async () => {
    let there = true // what has its name
    const { calls, answers } = consoleWith(FOUR, { [`${TRASH}/T1/place`]: { free: 'november-2.csv', scope_trash_id: null } }, () => (there ? TAKEN : undefined))
    const page = await open(AT, answers)
    await page.click(restoreOf(page, OLD.name))
    there = false
    await later(500)
    await page.fill('Bring it back as', 'november.csv')
    await page.press('Enter')
    expect(calls.at(-1)?.params).toEqual({ trash_id: 'T1' })
    expect(notice.value?.text).toBe('old-exports/november.csv is back where it was (storage.restore).')
  })
  it('is still asked about when another row was pressed right after it, and came back', async () => {
    const { calls, answers } = taken()
    const page = await open(AT, answers)
    restoreOf(page, OLD.name).click()
    await page.click(restoreOf(page, LINK.name))
    expect(calls.map(({ params }) => params.trash_id)).toEqual(['T1', 'T4'])
    expect(names(page)).toEqual([OLD.name, SCOPE.name, TABLE.name])
    expect(page.the('.trash-refused', 'RESTORE_CONFLICT').textContent).toContain(TAKEN.message)
    expect((document.activeElement as HTMLInputElement).value).toBe('november-2.csv')
    await later(500)
    await page.click(restoreOf(page, SCOPE.name)) // its reader goes on with another one
    expect(page.all('.trash-refused')).toHaveLength(0)
  })
  it('asks about the first of two, and says by name that the other was not restored either', async () => {
    const { calls, answers } = consoleWith(FOUR, { [`${TRASH}/T1/place`]: REAL.trash.place }, ({ params }) => (params.trash_id === 'T1' ? TAKEN : MISSING))
    const page = await open(AT, answers)
    restoreOf(page, OLD.name).click()
    await page.click(restoreOf(page, LINK.name))
    expect(calls).toHaveLength(2)
    expect(page.all('.trash-refused')).toHaveLength(1)
    expect(page.all('.trash-refused')[0]?.textContent).toContain(TAKEN.message)
    expect(notice.value).toMatchObject({ text: `files/december was not restored: ${MISSING.message}`, failed: true })
  })
  it('says why without help when no other name or scope would help', async () => {
    const { answers } = consoleWith(FOUR, { [`${TRASH}/T3/place`]: refused(403, 'PATH_OUTSIDE_SCOPE', 'it leads out', 'Look at it.') }, () => TAKEN)
    const page = await open(AT, answers)
    await page.click(restoreOf(page, TABLE.name))
    const box = page.the('.trash-refused', 'RESTORE_CONFLICT')
    expect([...box.querySelectorAll('button')].map((one) => one.textContent?.trim())).toEqual([expect.stringContaining('Leave it in the trash')])
  })
})

describe('emptying the trash', () => {
  it('asks how much goes, what is past its days first, and names it', async () => {
    const page = await open(AT, consoleWith(FOUR).answers)
    await page.click(page.button('Empty the trash'))
    expect(question(page).textContent).toContain('Delete 1 entry for good?')
    expect(question(page).textContent).toContain('3.0 KiB becomes free. This can’t be undone.')
    expect(page.all('.trash-going li').map((one) => one.textContent)).toEqual([`${OLD.name}3.0 KiB`])
    expect(page.the('.command', 'storage gc').textContent).not.toContain('--older-than')
    await page.click(page.the('[role=alertdialog] label.choice', 'Everything'))
    expect(question(page).textContent).toContain('Delete 4 entries for good?')
    expect(page.all('.trash-going li').map((one) => one.textContent)).toEqual([`${OLD.name}3.0 KiB`, 'work/raw5.0 KiB', 'sales.orders_copy1.0 KiB', 'files/decembera link'])
    expect(page.the('.command', 'storage gc').textContent).toContain('toft --tenant acme storage gc --older-than 0s')
  })
  it('names the first six and says how many more there are', async () => {
    const page = await open(AT, consoleWith(Array.from({ length: 1240 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`))).answers)
    await page.click(page.button('Empty the trash'))
    expect(page.all('.trash-going li')).toHaveLength(7)
    expect(page.the('.trash-going li', 'more').textContent).toBe('and 1,234 more')
    expect(question(page).textContent).toContain('Delete 1,240 entries for good?')
  })
  it('picks everything when nothing is past its days, and takes no yes for nothing', async () => {
    const { calls, answers } = consoleWith([SCOPE])
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    expect(question(page).textContent).toContain('Delete 1 entry for good?')
    await page.click(page.the('[role=alertdialog] label.choice', 'Past 7 days'))
    expect(question(page).textContent).toContain('Nothing is past its 7 days, so nothing would go.')
    await later(500)
    await page.press('Alt+Y')
    expect(calls).toHaveLength(0)
    expect(question(page)).toBeTruthy()
  })
  it('deletes what the question named and nothing that came since, says how much, and has no Undo', async () => {
    const { calls, now, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    await page.click(page.the('[role=alertdialog] label.choice', 'Everything'))
    now.trash = [...now.trash, entry('T5', 'raw/new.csv')] // while the question stands
    await later(12_000)
    expect(question(page).textContent).toContain('Delete 4 entries for good?')
    await page.press('Enter') // is no yes to what nothing takes back
    expect(calls).toHaveLength(0)
    await page.press('Alt+Y')
    expect(calls).toEqual([{ operation: 'storage.gc', params: { only: ['T1', 'T2', 'T3', 'T4'], older_than: '0s' } }])
    expect(names(page)).toEqual(['raw/new.csv'])
    expect(notice.value).toMatchObject({ text: 'Emptied the trash of 4 entries, 9.0 KiB (storage.gc).', hint: "This can't be undone." })
    expect(notice.value?.undo).toBeUndefined()
  })
  it('is not passed over by Ctrl+Z, which says that nothing takes it back', async () => {
    const { now, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    await page.click(restoreOf(page, SCOPE.name))
    await later(500)
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    await later(500)
    await page.press('Ctrl+Z')
    expect(notice.value?.text).toContain('Emptied the trash of 1 entry')
    expect(now.trash.map(({ trash_id }) => trash_id)).toEqual(['T3', 'T4']) // the scope did not go there again
  })
  it('asks storage for those past their days, which looks at that again', async () => {
    const { calls, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    expect(calls).toEqual([{ operation: 'storage.gc', params: { only: ['T1'] } }])
    expect(names(page)).toHaveLength(3)
  })
  it('closes the question with its yes, and takes no other while it empties', async () => {
    const { calls, answers } = consoleWith(FOUR)
    let done = false
    const ended = answers[`${LEVEL}/started/0`] as () => object
    const page = await open(AT, { ...answers, [`${LEVEL}/started/0`]: () => (done ? ended() : { operation: 'storage.gc', ended: false }) })
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    expect(page.all('[role=alertdialog]')).toHaveLength(0)
    expect(page.button('Emptying…').getAttribute('aria-disabled')).toBe('true')
    await page.click(page.button('Emptying…'))
    expect(page.of('/emptying')).toHaveLength(1)
    done = true
    await later(3000)
    expect(notice.value?.text).toBe('Emptied the trash of 1 entry, 3.0 KiB (storage.gc).')
    expect(page.button('Empty the trash…').getAttribute('aria-disabled')).not.toBe('true')
    expect(calls).toHaveLength(1)
  })
  it('counts those too that the answer leaves out of a long list', async () => {
    const all = Array.from({ length: 1800 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`))
    const { answers } = consoleWith(all)
    const report = { emptied: all.slice(0, 200), total_bytes: 1800 * 1024, skipped: 0 }
    const page = await open(AT, { ...answers, [`${LEVEL}/started/0`]: { operation: 'storage.gc', ended: true, run_id: 'G0', status: 'success', errors: [], warnings: [], cut: { emptied: 1800 }, report, ...madeBy('G0', { undoable: false }) } })
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    expect(notice.value?.text).toBe('Emptied the trash of 1,800 entries, 1.8 MiB (storage.gc).')
  })
  it('names a great many in several calls, and tells of them as one', async () => {
    const { calls, answers } = consoleWith(Array.from({ length: 4500 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`)))
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    await later(100)
    expect(calls.map(({ params }) => (params.only as string[]).length)).toEqual([2000, 2000, 500])
    expect(new Set(calls.flatMap(({ params }) => params.only as string[])).size).toBe(4500)
    expect(notice.value?.text).toBe('Emptied the trash of 4,500 entries, 4.4 MiB (storage.gc).')
    expect(page.text).toContain('Nothing is in the trash')
  })
  it('says how many are gone when it is stopped on the way', async () => {
    const { calls, now, answers } = consoleWith(Array.from({ length: 2500 }, (_, at) => entry(`T${at}`, `raw/${at}.csv`)), {},
      ({ params }) => ((params.only as string[]).includes('T2000') ? { code: 'CATALOG_BUSY', message: 'the catalog is busy', hint: 'Try again.' } : undefined))
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    expect(calls).toHaveLength(2)
    expect(now.trash).toHaveLength(500)
    expect(notice.value).toMatchObject({ text: 'Emptied the trash of 2,000 entries, 2.0 MiB, and stopped there (storage.gc).', failed: true })
    expect(notice.value?.warnings?.map(({ code }) => code)).toEqual(['CATALOG_BUSY'])
    expect(page.text).toContain('500 entries')
    await page.press('Ctrl+Z')
    expect(notice.value?.text).toContain('Emptied the trash of 2,000 entries, 2.0 MiB, and stopped there')
  })
  it('names what a program held open, which stays', async () => {
    const held = { code: 'TRASH_NOT_EMPTIED', message: 'another program has trash item T2 open', hint: 'Close it.', category: 'RESOURCE' }
    const { answers } = consoleWith(FOUR)
    const page = await open(AT, { ...answers, [`${LEVEL}/started/0`]: { operation: 'storage.gc', ended: true, run_id: 'G0', status: 'success', errors: [], warnings: [held], cut: {}, report: { emptied: [OLD], total_bytes: 3072 }, ...madeBy('G0', { undoable: false }) } })
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Alt+Y')
    expect(notice.value?.text).toBe('Emptied the trash of 1 entry, 3.0 KiB (storage.gc).')
    expect(notice.value?.warnings?.map(({ message }) => message)).toEqual([held.message])
  })
  it('says that nothing was deleted when all of it was restored while the question stood', async () => {
    const { now, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    await page.click(page.button('Empty the trash'))
    now.trash = [SCOPE]
    await later(500)
    await page.press('Alt+Y')
    expect(notice.value?.text).toContain('Nothing was deleted: what was to go is not in the trash any more')
    expect(names(page)).toEqual([SCOPE.name])
    for (const keys of ['Alt+3', 'Alt+0']) {
      await page.press(keys)
      expect(page.the('.notice-said', '').textContent?.trim()).toBe('In acme: nothing was deleted from the trash.')
    }
  })
  it('keeps them all with Esc', async () => {
    const { calls, answers } = consoleWith(FOUR)
    const page = await open(AT, answers)
    page.button('Empty the trash').focus()
    await page.click(page.button('Empty the trash'))
    await later(500)
    await page.press('Escape')
    expect(page.all('[role=alertdialog]')).toHaveLength(0)
    expect(calls).toHaveLength(0)
    expect(focused()).toContain('Empty the trash')
  })
  it('says what is wrong when it can’t tell what would go, or when it fails', async () => {
    const page = await open(AT, consoleWith(FOUR, { [`${TRASH}/emptying`]: refused(503, 'CATALOG_BUSY', 'the catalog is busy', 'Try again.') }).answers)
    await page.click(page.button('Empty the trash'))
    expect(page.all('[role=alertdialog]')).toHaveLength(0)
    expect(notice.value).toMatchObject({ text: 'the catalog is busy', failed: true })
    close()
    const other = await open(AT, consoleWith(FOUR, {}, () => ({ code: 'CATALOG_BUSY', message: 'the catalog is busy', hint: 'Try again.' })).answers)
    await other.click(other.button('Empty the trash'))
    await later(500)
    await other.press('Alt+Y')
    expect(notice.value).toMatchObject({ text: 'the catalog is busy', failed: true })
    expect(names(other)).toHaveLength(4)
  })
})
