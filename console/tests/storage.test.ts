// Screen 33: the scopes of a level and their sizes, one scope and its folders, storage usage, and
// Doctor with the commands that fix what it finds.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { humanSize } from '../src/size'
import { formOf, LOOK, REAL } from './answers'
import { type Answers, close, focused, later, madeBy, open, refused, settled, type ShownPage, START } from './page'

afterEach(close)
const AT = '/api/levels/acme/storage'
const { scopes: LISTED, scope: SCOPE, files: FILES } = REAL.storage
const [first] = LISTED.scopes
const line = (name: string, more = {}) => ({ ...first, id: `I${name}`, name, kind: 'folder', owner: null, purpose: null, bytes: 10, size_problem: null, ...more })
const storageOf = (scopes: object[], more = {}): object => ({ scopes, personal: [], trash: { entries: 0, bytes: 0, oldest: null, trash_days: 7 }, left: 0, warnings: [], ...more })
const list = (scopes: object[], more = {}) => ({ [`${AT}/scopes`]: storageOf(scopes, more) })
/** The one button of `card` that is called `name`. */
const buttonIn = (card: HTMLElement, name: string): HTMLElement => {
  const [found, ...others] = [...card.querySelectorAll('button')].filter((button) => button.textContent?.startsWith(name))
  if (!found || others.length) throw new Error(`not one ${name}: ${card.textContent}`)
  return found
}
const ARCHIVED = { ...START, levels: START.levels.map((one) => (one.name === 'acme' ? { ...one, status: 'archived' } : one)) }
const names = (page: ShownPage) => page.all('table.scopes tbody a').map((a) => a.textContent)

describe('the scopes of a level', () => {
  it('shows each with its kind, status, classification, owner and size, and personal’s beside them', async () => {
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: LISTED })
    expect(names(page)).toEqual([...LISTED.scopes, ...LISTED.personal].map(({ name }) => name))
    const said = (name: string) => page.all('table.scopes tbody tr').find((row) => row.querySelector('a')?.textContent === name)?.textContent ?? ''
    expect(said('erp')).toMatch(/read-only here.*lake.*open.*not set.*dataset.*16 B/)
    expect(said('sales')).toMatch(/What the <b>sales<\/b> reports.*folder.*open.*you/)
    expect(said('sales')).not.toContain('read-only')
    expect(said('kept')).toContain('no folder')
    expect(said('snippets')).toMatch(/Personal.*read-only here/)
    expect(said('../outside')).toContain('TEMP_BAD_NAME')
    expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
    expect(page.text).toContain(`${LISTED.scopes.length} scopes in acme`)
  })
  it('filters by name, purpose, kind, status and classification, and says how many each would show', async () => {
    const page = await open('/l/acme/storage', list([
      line('raw'), line('erp', { kind: 'lake', owner: 'dataset' }), line('old', { status: 'archived', classification: 'restricted', purpose: 'raw things' }),
    ]))
    await page.click(page.the('label.choice', 'lake'))
    expect(names(page)).toEqual(['erp'])
    expect(page.the('label.choice', 'folder').textContent).toContain('2')
    await page.click(page.button('Clear filters'))
    await page.type('Filter scopes', 'RAW')
    expect(names(page)).toEqual(['raw', 'old'])
    await page.click(page.the('label.choice', 'archived'))
    expect(names(page)).toEqual(['old'])
    await page.click(page.the('label.choice', 'not set'))
    expect(page.text).toContain('No scopes match these filters')
    expect(page.of('/storage/scopes').length).toBeLessThan(3) // no filter asks the server
  })
  it('says what to do next in a level with none', async () => {
    const page = await open('/l/acme/storage')
    expect(page.text).toContain('No scopes in acme yet')
    expect(page.text).toContain('toft --tenant acme storage create NAME')
  })
  it('says it in a tenant that has only personal’s to read too, and not in one where nothing can be made', async () => {
    const theirs = { scopes: [], personal: [line('snippets')] }
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: storageOf([], theirs) })
    expect(names(page)).toEqual(['snippets'])
    expect(page.text).toContain('toft --tenant acme storage create NAME')
    await page.type('Filter scopes', 'snip')
    expect(page.text).not.toContain('storage create NAME') // the reader looks for one there is
    close()
    const archived = await open('/l/acme/storage', { '/api/start': ARCHIVED, [`${AT}/scopes`]: storageOf([]) })
    expect(archived.text).toContain('acme is archived: nothing in it can be changed')
    expect(archived.text).not.toContain('storage create NAME')
  })
  it('keeps the name of a new scope that was refused, with why', async () => {
    const taken = { code: 'SCOPE_EXISTS', message: 'there is a scope raw', hint: 'Give another name.', field: null }
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: LISTED, ...started('storage.create', () => ({ status: 'failed', errors: [taken] })) })
    await page.press('Alt+N')
    await page.fill('scope', 'raw')
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(page.the('.form-box', '').textContent).toContain('there is a scope raw')
    expect(page.all<HTMLInputElement>('.form-box .run-form input')[0]?.value).toBe('raw')
  })
  it('gives each of its tables a name', async () => {
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: LISTED })
    expect(page.the('table', 'Scopes of acme')).toBeTruthy()
    close()
    const usage = await open('/l/acme/storage/usage', { [`${AT}/scopes`]: LISTED })
    expect(usage.the('table', 'Storage used, by kind')).toBeTruthy()
    close()
    const scope = await open('/l/acme/storage/scopes/sales', sales())
    expect(scope.the('table', 'In sales')).toBeTruthy()
  })
  it('shows a name as the text it is', async () => {
    const long = `a${'b'.repeat(249)}`
    const page = await open('/l/acme/storage', list([line('<img src=x onerror=alert(1)>'), line('a\u202egpj.exe'), line(long)]))
    expect(names(page)).toEqual(['<img src=x onerror=alert(1)>', 'a⟨202E⟩gpj.exe', long])
    expect(page.all('table img')).toHaveLength(0)
  })
  it('shows what is known while the rest is counted, asks soon again, and counts again only when asked', async () => {
    let answer = storageOf([line('raw'), line('big', { bytes: null, sized_at: null })], { left: 1 })
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: () => answer, [`POST ${AT}/sizes`]: { left: 2 } })
    expect(page.text).toContain('10 B')
    expect(page.text).toContain('counting…')
    expect(page.text).toContain('1 size is being counted')
    expect(page.button('Count again').getAttribute('aria-disabled')).toBe('true')
    answer = storageOf([line('raw'), line('big', { bytes: 3 * 1024 ** 3, sized_at: '2026-12-22T14:55:00Z' })])
    await later(1600)
    expect(page.text).toContain('3.0 GiB')
    expect(page.text).toMatch(/Counted today \d\d:\d\d/)
    const asked = page.of('/storage/scopes').length
    await later(10_000)
    expect(page.of('/storage/scopes')).toHaveLength(asked)
    expect(page.of('/storage/sizes', 'POST')).toHaveLength(0)
    await page.click(page.button('Count again'))
    expect(page.of('/storage/sizes', 'POST').map(({ body }) => body)).toEqual([{}])
  })
  it('asks soon again while sizes are counted, also after an answer that took long', async () => {
    let answer = storageOf([line('big', { bytes: null, sized_at: null })], { left: 1 })
    let takes = 1000 // the level's session opens for the first one
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: () => new Promise((ok) => { setTimeout(() => ok(answer), takes) }) })
    await later(1000)
    expect(page.text).toContain('counting…')
    answer = storageOf([line('big', { bytes: 3 * 1024 ** 3 })])
    takes = 20
    await later(3100) // it rested ten times as long as the first answer took
    expect(page.text).toContain('3.0 GiB')
    takes = 1000
    const asked = page.of('/storage/scopes').length
    await later(14_000)
    expect(page.of('/storage/scopes')).toHaveLength(asked) // nothing is on its way
  })
  it('tells a screen reader that sizes are counted, and that they are there, and nothing between', async () => {
    let left = 3
    const page = await open('/l/acme/storage', { [`${AT}/scopes`]: () => storageOf([line('a')], { left }) })
    const heard = () => page.all('main [role=status]').map((region) => region.textContent)
    const start = heard()
    expect(start).toEqual(['Sizes are being counted.'])
    for (left of [2, 1]) {
      await later(1600)
      expect(page.text).toContain(`${left} size${left === 1 ? ' is' : 's are'} being counted`)
      expect(heard()).toEqual(start)
    }
    left = 0
    await later(1600)
    expect(heard()).toEqual(['The sizes are counted.'])
    close()
    const known = await open('/l/acme/storage', list([line('a')]))
    expect(known.all('main [role=status]').map((region) => region.textContent)).toEqual([''])
  })
  it('says of a size what it leaves out, and that a folder is gone', async () => {
    const problem = (code: string, message: string) => ({ size_problem: { code, message, hint: 'Look at it.' } })
    const page = await open('/l/acme/storage', list([
      line('partly', { bytes: 2048, ...problem('SIZE_INCOMPLETE', '1 folder(s) could not be read') }),
      line('lost', { bytes: 0, ...problem('SCOPE_FOLDER_MISSING', 'its folder is missing') }),
      line('refused', { bytes: null, ...problem('PATH_OUTSIDE_SCOPE', 'it leads out') }),
    ]))
    expect(page.the('table tbody tr', 'partly').textContent).toMatch(/2\.0 KiB.*not all of it.*could not be read/)
    expect(page.the('table tbody tr', 'lost').textContent).toMatch(/no folder.*is missing/)
    expect(page.the('table tbody tr', 'lost').textContent).not.toContain('0 B')
    expect(page.the('table tbody tr', 'refused').textContent).toMatch(/not counted.*leads out/)
  })
  it('shows a hundred at first, and the others when asked', async () => {
    const page = await open('/l/acme/storage', list(Array.from({ length: 500 }, (_, at) => line(`s${at}`))))
    expect(names(page)).toHaveLength(100)
    await page.press('Alt+M')
    expect(names(page)).toHaveLength(200)
  })
})

describe('storage usage', () => {
  it('adds up each kind, the trash and the level', async () => {
    const page = await open('/l/acme/storage/usage', list(
      [line('a', { bytes: 1024 }), line('b', { bytes: 2048 }), line('erp', { kind: 'lake', bytes: 5120 })],
      { trash: { entries: 2, bytes: 1024, oldest: '2026-12-01T00:00:00Z', trash_days: 7 } },
    ))
    expect(page.the('.total', '').textContent).toBe('9.0 KiB')
    const bars = Object.fromEntries(page.all('.bars tbody tr').map((row) => [row.querySelector('th')?.textContent?.trim(), row.lastElementChild?.textContent]))
    expect(bars).toMatchObject({ 'Folders 2': '3.0 KiB', 'Lakes 1': '5.0 KiB', 'Trash 2': '1.0 KiB', 'Runtimes 0': '0 B' })
    expect(page.the('section.card', 'Biggest scopes Biggest').textContent).toMatch(/erp5.0 KiB.*b2.0 KiB.*a1.0 KiB/)
    expect(page.the('section.card', 'Trash Trash').textContent).toMatch(/the oldest from (30 Nov|1 Dec) \d\d:\d\d/)
  })
  it('leads to the trash, where it is emptied, and says the command that does it', async () => {
    const trash = { entries: 2, bytes: 1024, oldest: '2026-12-01T00:00:00Z', trash_days: 30 }
    const page = await open('/l/acme/storage/usage', list([line('a')], { trash }))
    expect(page.text).toContain('This empties it of what is older than 30 days:')
    expect(page.text).toContain('toft --tenant acme storage gc')
    expect(page.link('Open the trash').getAttribute('href')).toBe('/l/acme/storage/trash')
    close()
    const archived = await open('/l/acme/storage/usage', { ...list([line('a')], { trash }), '/api/start': ARCHIVED })
    expect(archived.text).not.toContain('storage gc')
    expect(archived.link('Open the trash')).toBeTruthy() // to look into
    expect(archived.the('.personal-note', '').textContent).toContain('toft tenant unarchive acme')
  })
  it('writes sizes as toft does', () => {
    expect([0, 1023, 1024, 1536, 50 * 1024 ** 3, 2 * 1024 ** 5].map(humanSize)).toEqual(['0 B', '1023 B', '1.0 KiB', '1.5 KiB', '50.0 GiB', '2048.0 TiB'])
  })
})

/** An operation that is started from its form here: `how` it goes, asked again and again. */
const started = (operation: string, how: () => object, form: Parameters<typeof formOf>[0] = 'storage.create'): Answers => ({
  [`/api/levels/acme/commands/${operation}`]: { ...formOf(form), name: operation },
  [`POST /api/levels/acme/commands/${operation}/start`]: { problems: [], asks: [], started: `S${operation}` },
  [`/api/levels/acme/started/S${operation}`]: () => ({ operation, ended: true, run_id: 'R', status: 'success', report: {}, errors: [], warnings: [], ...how() }),
})
const doctored = (more: Answers = {}): Answers => ({ [`${AT}/doctor`]: REAL.storage.doctor, [`POST ${AT}/doctor`]: REAL.storage.doctor, ...more })
const written = () => {
  const write = vi.fn((text: string) => Promise.resolve(void text))
  vi.stubGlobal('navigator', { ...window.navigator, clipboard: { writeText: write } })
  return write
}

describe('Doctor', () => {
  it('looks when the reader asks, once for two quick presses, and not by itself', async () => {
    let look: object | null = null
    const page = await open('/l/acme/storage/doctor', {
      [`${AT}/doctor`]: () => ({ look }),
      [`POST ${AT}/doctor`]: () => { look = { ...LOOK, going: true, doctors: [{ operation: 'a.doctor', state: 'running', seconds: 0, issues: [], more: 0 }] }; return { look } },
    })
    expect(page.text).toContain('Doctor has not looked at acme yet')
    await later(60_000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(0)
    const button = page.button('Run Doctor')
    button.click()
    button.click()
    await settled()
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(1)
    expect(page.button('Run Doctor again').getAttribute('aria-disabled')).toBe('true')
    look = LOOK
    await later(1100)
    expect(page.text).toContain('and found 6, each with how to fix it')
    await page.press('Alt+R')
    const [one, two] = page.of('/storage/doctor', 'POST').map(({ body }) => (body as { once: string }).once)
    expect(two).toBeTruthy()
    expect(two).not.toBe(one)
  })
  it('shows each finding with its code, its message, its fix and the commands, and who is clean', async () => {
    const clean = { operation: 'docs.doctor', state: 'ok', seconds: null, issues: [], more: 0 }
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: { look: { ...LOOK, doctors: [...LOOK.doctors, clean] } } }))
    expect(page.all('.finding')).toHaveLength(LOOK.doctors.flatMap(({ issues }) => issues).length)
    const drift = page.the('.finding', 'LAKE_TOML_DRIFT').textContent ?? ''
    expect(drift).toContain('toft --tenant acme storage mark --alias erp erp')
    expect(drift).toContain('How to fix:')
    expect(page.all('.finding').filter((card) => card.textContent?.includes('remove its row'))).toHaveLength(2)
    expect(page.the('.doctors', '').textContent).toMatch(/docs\s*clean/)
    await page.click(page.the('label.choice', 'artifacts'))
    expect(page.all('.finding').every((card) => card.textContent?.includes('artifacts.doctor'))).toBe(true)
  })
  it('copies a command exactly as it is shown', async () => {
    const page = await open('/l/acme/storage/doctor', doctored())
    const write = written()
    const card = page.the('.finding', 'LAKE_TOML_DRIFT')
    await page.click(buttonIn(card, 'Copy'))
    expect(write.mock.calls).toEqual([[card.querySelector('code')?.textContent]])
    expect(page.the('.notice', '').textContent).toContain('Copied')
  })
  it('runs a fix in its form, filled in, and looks again when it has ended', async () => {
    let ended = false
    const page = await open('/l/acme/storage/doctor', doctored({
      '/api/levels/acme/commands/storage.mark': { ...formOf('storage.create'), name: 'storage.mark' },
      'POST /api/levels/acme/commands/storage.mark/start': { problems: [], asks: [], started: 'S' },
      '/api/levels/acme/started/S': () => ({ operation: 'storage.mark', ended, run_id: 'R', status: ended ? 'success' : undefined, warnings: [] }),
    }))
    const card = page.the('.finding', 'LAKE_TOML_DRIFT')
    await page.click(buttonIn(card, 'Run'))
    expect(page.all<HTMLInputElement>('.form-box input[type=text]').filter(({ value }) => value === 'erp')).toHaveLength(2) // the alias too
    await later(500)
    await page.press('Ctrl+Enter')
    expect(page.of('/start', 'POST').map(({ body }) => body)).toMatchObject([{ params: { scope: 'erp', alias: 'erp' } }])
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(0)
    ended = true
    await later(6000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(1)
  })
  /** What Doctor answers while it looks again: what it found before stays under each doctor. */
  const looking = { ...LOOK, going: true, doctors: LOOK.doctors.map((each) => ({ ...each, state: 'running', seconds: 1 })) }
  const without = (code: string) => ({ ...LOOK, doctors: LOOK.doctors.map((each) => ({ ...each, issues: each.issues.filter((issue) => issue.code !== code) })) })
  it('keeps the cards, the focus and what a fix is about while it runs and Doctor looks again', async () => {
    let ended = false
    let look = LOOK as object
    const page = await open('/l/acme/storage/doctor', doctored({
      ...started('storage.mark', () => ({ ended })), [`${AT}/doctor`]: () => ({ look }), [`POST ${AT}/doctor`]: () => { look = looking; return { look } },
    }))
    const cards = page.all('.finding')
    const card = page.the('.finding', 'LAKE_TOML_DRIFT')
    buttonIn(card, 'Run').focus()
    await page.click(buttonIn(card, 'Run'))
    await later(500)
    await page.press('Ctrl+Enter')
    expect(card.textContent).toContain('its fix is running')
    expect(focused()).toMatch(/^Run…/)
    ended = true
    await later(6000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(1)
    expect(page.all('.finding')).toEqual(cards) // the same elements: nothing moves
    expect(page.text).toContain('What it found before shows until then')
    expect(card.textContent).toContain('its fix has ended')
    expect(document.activeElement).toBe(buttonIn(card, 'Run'))
    look = without('LAKE_TOML_DRIFT')
    await later(3000)
    expect(page.all('.finding')).toEqual(cards.filter((each) => each !== card))
    expect(document.activeElement).not.toBe(document.body)
    expect(page.the('.finding:last-of-type', '').contains(document.activeElement)).toBe(true) // the one in its place
    expect(page.text).not.toMatch(/its fix (is running|has ended)/)
  })
  it('keeps what is said of a fix on its card when one before it goes', async () => {
    const mark = LOOK.doctors.flatMap(({ issues }) => issues).find(({ code }) => code === 'LAKE_TOML_DRIFT')
    const other = { kind: 'warning', code: 'FIRST', message: 'before it', hint: '', fixes: [] }
    const looks = (...issues: object[]) => ({ ...LOOK, doctors: [{ operation: 'storage.doctor', state: 'found', seconds: null, issues, more: 0 }] })
    let look = looks(other, { ...mark, message: 'the first' }, { ...mark, message: 'the second' })
    const page = await open('/l/acme/storage/doctor', doctored({ ...started('storage.mark', () => ({ ended: false })), [`${AT}/doctor`]: () => ({ look }) }))
    const card = page.the('.finding', 'the first')
    await page.click(buttonIn(card, 'Run'))
    await later(500)
    await page.press('Ctrl+Enter')
    look = looks({ ...mark, message: 'the first' }, { ...mark, message: 'the second' })
    await later(16_000)
    expect(page.all('.finding').map((each) => each.textContent?.includes('its fix is running'))).toEqual([true, false])
    expect(page.the('.finding', 'the first')).toBe(card)
  })
  it('gives the focus to Run Doctor when the last finding has gone', async () => {
    let look: object = { ...LOOK, doctors: [{ ...LOOK.doctors[1], issues: [LOOK.doctors[1]?.issues.at(-1)] }] }
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: () => ({ look }) }))
    buttonIn(page.the('.finding', ''), 'Copy').focus()
    look = { ...LOOK, doctors: [] }
    await later(16_000)
    expect(page.all('.finding')).toHaveLength(0)
    expect(focused()).toMatch(/^Run Doctor again/)
  })
  it('looks again after the look that runs when a fix ends meanwhile, once for all that ended', async () => {
    let look = LOOK as object
    let ended = false
    const page = await open('/l/acme/storage/doctor', doctored({
      ...started('storage.mark', () => ({ ended })), [`${AT}/doctor`]: () => ({ look }), [`POST ${AT}/doctor`]: () => { look = looking; return { look } },
    }))
    await page.click(buttonIn(page.the('.finding', 'LAKE_TOML_DRIFT'), 'Run'))
    await later(500)
    await page.press('Ctrl+Enter')
    await page.press('Alt+R') // the owner looks again by hand
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(1)
    ended = true
    await later(6000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(1) // it began before the fix ended
    look = LOOK
    await later(3000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(2)
    look = without('LAKE_TOML_DRIFT')
    await later(6000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(2)
    expect(page.text).not.toMatch(/its fix (is running|has ended)/)
  })
  it('offers Undo after a fix whose run can be taken back', async () => {
    const page = await open('/l/acme/storage/doctor', doctored({
      ...started('artifacts.unlink', () => ({ report: { id: 'L', undo: 'R' }, ...madeBy('R') })), 'POST /api/levels/acme/changes/R/undo': { id: 'L' },
    }))
    const [unlink] = [...page.the('.finding', 'ARTIFACT_LINKS_BROKEN').querySelectorAll('button')].filter((b) => /^Run….*unlink/.test(b.textContent ?? ''))
    if (!unlink) throw new Error('no Run… of the unlink')
    await page.click(unlink)
    await later(500)
    await page.press('Ctrl+Enter')
    await later(1000)
    expect(page.the('.notice', '').textContent).toContain('artifacts.unlink ended well.')
    const looks = page.of('/storage/doctor', 'POST').length
    await page.press('Alt+Z')
    expect(page.of('/changes/R/undo', 'POST')).toHaveLength(1)
    expect(page.the('.notice', '').textContent).toContain('Undone: ')
    await later(3000)
    expect(page.of('/storage/doctor', 'POST')).toHaveLength(looks + 1)
  })
  it('asks nothing more when its reader has left while a fix ran', async () => {
    let ended = false
    const page = await open('/l/acme/storage/doctor', doctored(started('storage.mark', () => ({ ended }))))
    await page.click(buttonIn(page.the('.finding', 'LAKE_TOML_DRIFT'), 'Run'))
    await later(500)
    await page.press('Ctrl+Enter')
    await page.press('Alt+0') // to Global
    ended = true
    await later(6000)
    expect(page.the('.notice', '').textContent).toContain('storage.mark ended well.')
    const asked = page.of('/storage/doctor').length
    await later(120_000)
    expect(page.of('/storage/doctor')).toHaveLength(asked)
  })
  it('says how a doctor stands that hangs, waits or failed, and shows the others', async () => {
    const doctor = (operation: string, state: string, more = {}) => ({ operation, state, seconds: null, issues: [], more: 0, ...more })
    const issue = (kind: string, code: string) => ({ kind, code, message: 'm', hint: '', fixes: [] })
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: { look: { ...LOOK, doctors: [
      doctor('a.doctor', 'running', { seconds: 42 }), doctor('b.doctor', 'waiting'),
      doctor('c.doctor', 'failed', { issues: [issue('error', 'BROKEN')] }), doctor('d.doctor', 'ok', { issues: [issue('note', 'FINISHED')] }),
    ] } } }))
    expect(page.the('.doctors', '').textContent).toMatch(/a\s*running for 42 s.*b\s*waiting.*c\s*failed.*d\s*clean/)
    expect(page.all('.finding')).toHaveLength(1)
    expect(page.all('.note')).toHaveLength(1)
    expect(page.text).toContain('found 1,')
  })
  it('shows a note with its command, which can be run, and counts it nowhere', async () => {
    const restore = { command: 'toft --tenant acme storage restore T1', operation: 'storage.restore', level: 'acme', values: { trash_id: 'T1' },
      fill: [], only_answers: false, changes: true, folder: false, checkout: false }
    const note = { kind: 'note', code: 'LAKE_IN_TRASH', message: 'lake work/hr is in the trash', hint: 'Restore it: toft storage restore T1.', fixes: [restore] }
    const looked = (...issues: object[]) => ({ ...LOOK, doctors: [{ operation: 'dataset.doctor', state: 'ok', seconds: null, issues, more: 0 }] })
    let look = looked(note)
    const page = await open('/l/acme/storage/doctor', doctored({
      ...started('storage.restore', () => ({ ended: true })), [`${AT}/doctor`]: () => ({ look }), [`POST ${AT}/doctor`]: () => { look = looked(); return { look } },
    }))
    expect(page.all('.finding')).toHaveLength(0)
    expect(page.the('.doctors', '').textContent).toMatch(/dataset\s*clean/)
    expect(page.text).toContain('found nothing')
    expect(page.the('nav a', 'Storage, Doctor and backups').querySelector('.badge')).toBeNull()
    const its = page.the('.note', 'lake work/hr is in the trash')
    expect(its.querySelector('code')?.textContent).toBe(restore.command)
    buttonIn(its, 'Run').focus()
    await page.click(buttonIn(its, 'Run'))
    await later(500)
    await page.press('Ctrl+Enter')
    await later(6000)
    expect(page.of('/commands/storage.restore/start', 'POST')).toHaveLength(1)
    expect(page.all('.note')).toHaveLength(0)
    expect(focused()).toMatch(/^Run Doctor again/) // the note went, and the focus with it
  })
  it('has its findings beside the screen in the navigation, wherever its reader is in the level', async () => {
    let look: object | null = LOOK
    const page = await open('/l/acme/runs', { [`${AT}/doctor`]: () => ({ look }), '/api/levels/borealis/storage/doctor': { look: null } })
    const go = (screen: string) => page.click(page.the('nav a', screen))
    const badge = () => page.the('nav a', 'Storage, Doctor and backups').querySelector('.badge')?.textContent
    expect(badge()).toBe('6 found by Doctor')
    await later(60_000)
    expect(page.of('/storage/doctor')).toHaveLength(1) // asked once: only Storage's own pages follow it
    await go('Storage, Doctor and backups')
    look = without('LAKE_TOML_DRIFT')
    await later(16_000)
    await go('Runs and jobs')
    expect(badge()).toBe('5 found by Doctor')
    look = null // the console was started again
    await go('Storage, Doctor and backups')
    await later(16_000)
    expect(badge()).toBeUndefined()
    look = LOOK
    await later(16_000)
    expect(badge()).toBe('6 found by Doctor')
    await page.press('Alt+3')
    expect(window.location.pathname).toMatch(/^\/l\/borealis\//)
    expect(badge()).toBeUndefined()
  })
  it('tells a screen reader that Doctor looks, and what it found, and not when', async () => {
    let look: object = { ...LOOK, at: '2026-12-22T14:59:50Z' }
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: () => ({ look }) }))
    const heard = () => page.the('main [role=status]', '').textContent
    expect(heard()).toBe('Doctor found 6 in acme.')
    await later(180_000)
    expect(page.text).toMatch(/Doctor looked today \d\d:59/)
    expect(heard()).toBe('Doctor found 6 in acme.')
    look = looking
    await later(16_000)
    expect(heard()).toBe('Doctor is looking at acme.')
  })
  it('shows the first findings, and says how many the server left out once they all show', async () => {
    const issues = Array.from({ length: 30 }, (_, at) => ({ kind: 'warning', code: 'X', message: `m${at}`, hint: '', fixes: [] }))
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: { look: { ...LOOK, doctors: [{ operation: 'a.doctor', state: 'found', seconds: null, issues, more: 70 }] } } }))
    expect(page.all('.finding')).toHaveLength(20)
    expect(page.text).toContain('20 of 30 shown')
    expect(page.text).not.toContain('70 more')
    await page.press('Alt+M')
    expect(page.all('.finding')).toHaveLength(30)
    expect(page.text).toContain('70 more: toft --tenant acme doctor lists them all')
    expect(page.text).toContain('found 100,')
  })
  it('offers no run of what this level can’t: another level’s, a terminal’s, one in an archived level', async () => {
    const fix = (more: object) => ({ command: 'toft x', operation: 'a.b', level: 'acme', values: {}, fill: [], folder: false, checkout: false, only_answers: false, changes: true, ...more })
    const fixes = [fix({ command: 'toft 1', level: 'personal' }), fix({ command: 'toft 2', values: null, operation: null }), fix({ command: 'uv sync', checkout: true, operation: null }), fix({ command: 'toft 4', fill: ['NAME'] }), fix({ command: 'toft 5', only_answers: true, operation: null, values: null })]
    const finding = { kind: 'warning', code: 'X', message: 'm', hint: 'h', fixes }
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: { look: { ...LOOK, doctors: [{ ...LOOK.doctors[0], issues: [finding] }] } } }))
    const runs = page.all('.finding button').filter((b) => b.textContent?.startsWith('Run'))
    expect(runs.map((b) => b.querySelector('.tip')?.textContent?.trim() ?? null)).toEqual([
      'It changes personal: open that level to run it', 'It is run in a terminal', 'It is run in a terminal, in toft’s checkout', null,
    ])
    expect(page.text).toContain('Put your own for NAME.')
    expect(page.all('.finding button').filter((b) => b.textContent?.startsWith('Copy'))).toHaveLength(5) // the last one has no Run: nobody would see its answer
  })
  it('offers in an archived level only what it takes, and says how to change it again', async () => {
    const fix = (command: string, changes: boolean) => ({ command, operation: 'a.b', level: 'acme', values: {}, fill: [], folder: false, checkout: false, only_answers: false, changes })
    const finding = { kind: 'warning', code: 'X', message: 'm', hint: 'how', fixes: [fix('toft mark', true), fix('toft stop', false)] }
    const page = await open('/l/acme/storage/doctor', doctored({ '/api/start': ARCHIVED, [`${AT}/doctor`]: { look: { ...LOOK, doctors: [{ ...LOOK.doctors[0], issues: [finding] }] } } }))
    expect(page.all('.finding code').map((code) => code.textContent)).toEqual(['toft stop'])
    expect(buttonIn(page.the('.finding', ''), 'Run').getAttribute('aria-disabled')).toBeNull()
    expect(page.the('.personal-note', '').textContent).toContain('acme is archived: nothing in it can be changed until you run toft tenant unarchive acme')
  })
  it('shows nothing found as that, and a clean level', async () => {
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/doctor`]: { look: { ...LOOK, doctors: [{ operation: 'a.doctor', state: 'ok', seconds: null, issues: [], more: 0 }] } } }))
    expect(page.text).toContain('Doctor found nothing in acme')
  })
})

const sales = (more: Answers = {}): Answers => ({
  [`${AT}/scopes/sales`]: SCOPE.sales,
  [`${AT}/scopes/sales/files`]: ({ query }: { query: Record<string, string> }) => (query.dir ? { ...FILES.empty, dir: query.dir } : FILES.top),
  ...more,
})
describe('one scope', () => {
  it('shows its folders and files, and goes into a folder and back', async () => {
    const page = await open('/l/acme/storage/scopes/sales', sales())
    expect(page.the('h1', '').textContent).toBe('sales')
    const rows = page.all('table.files tbody tr').map((row) => row.textContent ?? '')
    expect(rows).toHaveLength(FILES.top.entries.length)
    expect(rows.find((row) => row.includes('orders.csv'))).toContain('5 B')
    await page.click(page.link('2026'))
    expect(page.of('/files').at(-1)?.query).toMatchObject({ dir: '2026' })
    expect(page.text).toContain('This folder is empty')
    expect(page.the('.folders', '').textContent).toBe('sales/2026')
    await page.click(page.the('.folders a', 'sales'))
    expect(page.all('table.files tbody tr')).toHaveLength(rows.length)
    expect(page.text).not.toMatch(/\bnull\b|undefined|NaN/)
  })
  it('shows no row of the folder that was left while the next one is read, and never loses the focus', async () => {
    let arrive: (folder: object) => void = () => {}
    const page = await open('/l/acme/storage/scopes/sales', sales({
      [`${AT}/scopes/sales/files`]: ({ query }: { query: Record<string, string> }) => (query.dir ? new Promise((ok) => { arrive = ok }) : FILES.top),
    }))
    page.link('2026').focus()
    await page.click(page.link('2026'))
    expect(page.all('table.files tbody tr')).toHaveLength(0) // its Trash would name a file of the new folder
    expect(page.text).toContain('Reading the folder…')
    arrive({ ...FILES.top, dir: '2026' })
    await settled()
    expect(page.all('table.files tbody tr')).toHaveLength(FILES.top.entries.length)
    expect(document.activeElement?.closest('tr') === page.all('table.files tbody tr')[0]).toBe(true) // the first of it
    const enter = () => {
      const event = new KeyboardEvent('keydown', { key: 'Enter', bubbles: true, cancelable: true })
      document.activeElement?.dispatchEvent(event)
      return event.defaultPrevented
    }
    expect(enter()).toBe(true) // a second one, of who opened the folder: nobody saw this row yet
    await later(500)
    expect(enter()).toBe(false)
    window.history.back()
    await later(50)
    expect(page.all('table.files tbody tr')).toHaveLength(FILES.top.entries.length)
    expect(document.activeElement?.textContent).toBe('2026') // the link it was left by
  })
  it('goes back to the folder that was opened, and to no other that has the focus meanwhile', async () => {
    const [folder] = FILES.top.entries
    const named = (dir: string, ...names: string[]) => ({ ...FILES.top, dir, entries: names.map((name) => ({ ...folder, name })) })
    const page = await open('/l/acme/storage/scopes/sales', sales({
      [`${AT}/scopes/sales/files`]: ({ query }: { query: Record<string, string> }) => (query.dir ? named(query.dir, 'x', 'y') : named('', 'a', 'b', 'c')),
    }))
    const link = page.the('table.files [data-row=b] a', '')
    link.focus()
    await page.click(link)
    expect(document.activeElement?.textContent).toBe('x')
    window.history.back()
    await later(50)
    expect(document.activeElement?.textContent).toBe('b')
  })
  it('names the file that a row’s Trash is for by the folder the row is in', async () => {
    const page = await open('/l/acme/storage/scopes/sales?dir=2026', sales({
      [`${AT}/scopes/sales/files`]: { ...FILES.top, dir: '2026' }, '/api/levels/acme/commands/storage.trash': formOf('storage.trash'),
    }))
    await page.click(page.the('table.files button', 'orders.csv'))
    expect(page.all<HTMLInputElement>('.form-box input[type=text]').map(({ value }) => value)).toEqual(['sales', '2026/orders.csv'])
  })
  it('has the changes of the owner’s own folder scope, each in its operation’s form', async () => {
    const page = await open('/l/acme/storage/scopes/sales?dir=2026', sales({ '/api/levels/acme/commands/storage.trash': formOf('storage.trash') }))
    expect(['Mark', 'Copy in', 'New folder'].map((name) => page.button(name).textContent)).toHaveLength(3)
    await page.click(page.button('Trash scope'))
    expect(page.all<HTMLInputElement>('.form-box input[type=text]').map(({ value }) => value)).toContain('sales')
  })
  it.each([
    ['a module’s own scope', { owner: 'docs' }, {}, /It belongs to docs.*SCOPE_OWNED/],
    ['a scope of an archived tenant', {}, { '/api/start': ARCHIVED }, /acme is archived.*toft tenant unarchive acme/],
  ])('changes nothing in %s, and says why', async (_, more, start, why) => {
    const page = await open('/l/acme/storage/scopes/sales', sales({ [`${AT}/scopes/sales`]: { ...SCOPE.sales, scope: { ...SCOPE.sales.scope, ...more } }, ...start }))
    expect(page.all('main button').map((b) => b.textContent).join(' ')).not.toMatch(/Mark|Trash|New folder|Copy in/)
    expect(page.the('.personal-note', '').textContent).toMatch(why)
  })
  it('copies into the folder that shows, and into the scope at its top', async () => {
    const forms = { '/api/levels/acme/commands/storage.copy_in': { ...formOf('storage.trash'), name: 'storage.copy_in' } }
    const typed = (page: ShownPage) => page.all<HTMLInputElement>('.form-box input[type=text]').map(({ value }) => value)
    const page = await open('/l/acme/storage/scopes/sales?dir=2026%2Fq3', sales(forms))
    await page.press('Alt+P')
    expect(typed(page)).toEqual(['sales', '2026/q3/']) // with / at its end: the folder to put it in
    close()
    const top = await open('/l/acme/storage/scopes/sales', sales(forms))
    await top.press('Alt+P')
    expect(typed(top)).toEqual(['sales', '']) // under its own name
  })
  it('goes back to the scopes when the whole scope is trashed, with an Undo that shows it again', async () => {
    let there = true
    const gone = refused(404, 'SCOPE_NOT_FOUND', "there is no scope 'sales'", 'See toft storage list.')
    const page = await open('/l/acme/storage/scopes/sales', sales({
      [`${AT}/scopes`]: () => storageOf(there ? [line('raw'), line('sales')] : [line('raw')]),
      [`${AT}/scopes/sales`]: () => (there ? SCOPE.sales : gone), [`${AT}/scopes/sales/files`]: () => (there ? FILES.top : gone),
      [`POST ${AT}/sizes`]: () => (there ? { left: 1 } : gone),
      ...started('storage.trash', () => { there = false; return { report: { trash_id: 'T', kind: 'scope', scope: 'sales', path: null }, ...madeBy('R') } }, 'storage.trash'),
      'POST /api/levels/acme/changes/R/undo': () => { there = true; return {} },
    }))
    await page.press('Delete')
    await later(500)
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(location.pathname).toBe('/l/acme/storage')
    expect(names(page)).toEqual(['raw'])
    expect(page.of('/storage/sizes', 'POST')).toHaveLength(0) // nothing is left of it to count
    expect(page.the('.notice', '').textContent).toContain('Moved it to the trash')
    expect(document.activeElement).not.toBe(document.body)
    await page.press('Alt+Z')
    await later(1000)
    expect(page.the('.notice', '').textContent).toContain('Undone: ')
    expect(names(page)).toEqual(['raw', 'sales']) // at once, not at the next poll
    expect(page.of('/storage/sizes', 'POST').map(({ body }) => body)).toEqual([{ scope: 'sales' }])
  })
  describe('says how a call ended', () => {
    const file = { trash_id: 'T', kind: 'file', scope: 'sales', path: 'orders.csv' }
    const issue = (message: string) => ({ code: 'X', message, hint: 'Do this.', field: null })
    /** The notice after a call of `storage.trash`, made from the page of its scope. */
    async function trashed(how: object, more: Answers = {}): Promise<ShownPage> {
      const page = await open('/l/acme/storage/scopes/sales', sales({ [`POST ${AT}/sizes`]: { left: 0 }, ...started('storage.trash', () => how, 'storage.trash'), ...more }))
      await page.click(page.the('table.files button', 'orders.csv'))
      await later(500)
      await page.press('Ctrl+Enter')
      await later(1000)
      return page
    }
    const undo = (page: ShownPage) => page.all('.notice button').filter((b) => b.textContent?.startsWith('Undo'))
    it('that failed: why and how to fix it, and no Undo', async () => {
      const page = await trashed({ status: 'failed', report: null, errors: [issue('another program holds it')] })
      expect(page.the('.notice.failed', '').textContent).toMatch(/storage.trash failed: another program holds it.*Do this\./)
      expect(undo(page)).toHaveLength(0)
      await later(60_000)
      expect(page.all('.notice')).toHaveLength(1) // until it is read
    })
    it('that can be taken back: with its warnings, and Undo', async () => {
      const page = await trashed({ report: file, warnings: [issue('its artifact stays')], ...madeBy('R') })
      expect(page.the('.notice', '').textContent).toMatch(/Moved it to the trash.*its artifact stays/)
      expect(undo(page)).toHaveLength(1)
    })
    it('with a warning, and nothing to take back', async () => {
      const page = await trashed({ report: { dry_run: true }, warnings: [issue('one folder is left')] })
      expect(page.the('.notice.failed', '').textContent).toMatch(/storage.trash ended, and says: one folder is left.*Do this\./)
      expect(undo(page)).toHaveLength(0)
    })
    it('whose Undo failed: why, and what there is now', async () => {
      const page = await trashed({ report: file, ...madeBy('R') }, { 'POST /api/levels/acme/changes/R/undo': refused(409, 'FILE_EXISTS', 'something is in its place', 'Do this.', { over: true }) })
      const counts = page.of('/storage/sizes', 'POST').length
      await page.press('Alt+Z')
      await later(1000)
      expect(page.the('.notice.failed', '').textContent).toMatch(/Something is in its place.*Do this\./)
      expect(page.text).not.toContain('Undone: ')
      expect(page.of('/storage/sizes', 'POST')).toHaveLength(counts + 1)
    })
  })
  it('stays where it is when a file is trashed, and leaves its reader alone who went on', async () => {
    const trash = started('storage.trash', () => ({ report: { trash_id: 'T', kind: 'file', scope: 'sales', path: 'orders.csv' } }), 'storage.trash')
    const page = await open('/l/acme/storage/scopes/sales', sales({ [`POST ${AT}/sizes`]: { left: 0 }, ...trash }))
    await page.click(page.the('table.files button', 'orders.csv'))
    await later(500)
    await page.press('Ctrl+Enter')
    await later(3000)
    expect(location.pathname).toBe('/l/acme/storage/scopes/sales')
    expect(page.of('/storage/sizes', 'POST').map(({ body }) => body)).toEqual([{ scope: 'sales' }])
    close()
    let ended = false
    const whole = started('storage.trash', () => ({ ended, report: { trash_id: 'T', kind: 'scope', scope: 'sales', path: null }, ...(ended ? madeBy('R', { operation: 'storage.trash' }) : {}) }), 'storage.trash')
    const other = await open('/l/acme/storage/scopes/sales', sales(whole))
    await other.press('Delete')
    await later(500)
    await other.press('Ctrl+Enter')
    await other.press('Alt+0')
    const at = location.pathname
    ended = true
    await later(3000)
    expect(location.pathname).toBe(at)
    expect(other.the('.notice', '').textContent).toMatch(/In acme: storage\.trash, today \d\d:\d\d\./) // Global names nothing of it
  })
  it('offers nothing any more of a scope that has gone', async () => {
    let answer: object = SCOPE.sales
    const page = await open('/l/acme/storage/scopes/sales', sales({ [`${AT}/scopes/sales`]: () => answer }))
    expect(page.button('Trash scope')).toBeTruthy()
    answer = refused(404, 'SCOPE_NOT_FOUND', 'no scope', 'See toft storage list.')
    await later(16_000)
    expect(page.the('[role=alert]', '').textContent).toContain('SCOPE_NOT_FOUND')
    expect(page.all('main button').map((b) => b.textContent).join(' ')).not.toMatch(/Mark|Trash|New folder|Copy in/)
    expect(page.link('See the scopes of acme')).toBeTruthy()
  })
  it.each(['erp', 'personal:snippets', '../outside'] as const)('has none in %s, and says why', async (name) => {
    const at = `${AT}/scopes/${encodeURIComponent(name)}`
    const page = await open(`/l/acme/storage/scopes/${encodeURIComponent(name)}`, { [at]: SCOPE[name], [`${at}/files`]: FILES.top })
    expect(page.all('main button').map((b) => b.textContent).join(' ')).not.toMatch(/Mark|Trash|New folder|Copy in/)
    expect(page.the('.personal-note', '').textContent).toMatch({ erp: /LAKE_READ_ONLY/, 'personal:snippets': /read-only in a tenant/, '../outside': /TEMP_MANAGED/ }[name])
    if (name === 'personal:snippets') expect(page.the('dl', 'In commands').textContent).toContain('snippets: with --tenant personal')
    if (name === '../outside') {
      expect(page.the('[role=alert]', 'TEMP_BAD_NAME').textContent).toContain('remove its row')
      expect(page.of('/files')).toHaveLength(0)
    }
  })
  it.each(['TEMP_BUSY', 'TEMP_ACCESS_DENIED', 'TEMP_BAD_NAME', 'TEMP_DISCARD_FAILED'])('shows a temp scope that stayed for %s with its fix, in the list and on its page', async (code) => {
    const stayed = { ...SCOPE['../outside'].scope, name: '01kd', discard_problem: code, fix: `How ${code} goes.` }
    const page = await open('/l/acme/storage', list([line('01kd', { kind: 'temp', owner: 'storage', discard_problem: code })]))
    expect(page.the('table.scopes tbody tr', '01kd').textContent).toContain(code)
    close()
    const its = await open('/l/acme/storage/scopes/01kd', { [`${AT}/scopes/01kd`]: { ...SCOPE['../outside'], scope: stayed } })
    expect(its.the('[role=alert]', code).textContent).toContain(`How ${code} goes.`)
  })
  it('shows a refusal of the server where the files would be, with its fix', async () => {
    const page = await open('/l/acme/storage/scopes/sales?dir=..%2F..', sales({
      [`${AT}/scopes/sales/files`]: refused(403, 'PATH_OUTSIDE_SCOPE', 'it leaves the scope', 'Give a path inside it.'),
    }))
    expect(page.the('.card [role=alert]', '').textContent).toContain('PATH_OUTSIDE_SCOPE')
    expect(page.the('h1', '').textContent).toBe('sales')
  })
  it('says that a scope is not there', async () => {
    const page = await open('/l/acme/storage/scopes/nowhere', { [`${AT}/scopes/nowhere`]: refused(404, 'SCOPE_NOT_FOUND', 'no scope', 'See toft storage list.') })
    expect(page.the('[role=alert]', '').textContent).toContain('SCOPE_NOT_FOUND')
    expect(page.link('See the scopes of acme')).toBeTruthy()
  })
  it('says how many entries a folder has, as it has no size of its own', async () => {
    const entry = (name: string, kind: string, entries: number | null, bytes: number | null = null) => ({ name, kind, bytes, entries, modified: null, why: null })
    const entries = [entry('one', 'folder', 1), entry('none', 'folder', 0), entry('big', 'folder', 1000), entry('shut', 'folder', null), entry('f.csv', 'file', null, 2048)]
    const page = await open('/l/acme/storage/scopes/sales', sales({ [`${AT}/scopes/sales/files`]: { ...FILES.top, entries } }))
    expect(page.all('table.files tbody tr td:nth-child(2)').map((cell) => cell.textContent)).toEqual(['1 entry', '0 entries', '1,000 entries or more', '–', '2.0 KiB'])
  })
  it('shows a file’s name as text, and a link as one that is not opened', async () => {
    const entry = (name: string, kind: string, why: string | null = null) => ({ name, kind, bytes: null, entries: null, modified: null, why })
    const entries = [entry('<img src=x onerror=alert(1)>', 'file'), entry('out', 'link'), entry('tail.', 'folder', 'Windows allows no such name')]
    const page = await open('/l/acme/storage/scopes/sales', sales({ [`${AT}/scopes/sales/files`]: { ...FILES.top, entries } }))
    expect(page.all('table.files img')).toHaveLength(0)
    expect(page.all('table.files a')).toHaveLength(0)
    expect(page.the('table.files', '').textContent).toMatch(/<img src=x onerror=alert\(1\)>.*link: not opened here.*toft can’t open it/)
  })
})

describe('Global and the rest', () => {
  it('shows what each level takes, never a name, and follows sizes that are being counted', async () => {
    let left = 1
    const used = () => ({ scopes: 2, bytes: left ? 1024 : 4096, left })
    const page = await open('/global/storage', Object.fromEntries(['personal', 'acme', 'borealis'].map((level) => [`/api/levels/${level}/storage/used`, used])))
    expect(page.the('main a', 'acme').textContent).toContain('1.0 KiB so far · 2 scopes')
    left = 0
    await later(1600)
    expect(page.the('main a', 'acme').textContent).toContain('4.0 KiB · 2 scopes')
    const asked = page.of('/storage/used').length
    await later(30_000)
    expect(page.of('/storage/used')).toHaveLength(asked)
    expect(page.of('/storage/scopes')).toHaveLength(0)
  })
  it('keeps nothing in the browser’s storage', async () => {
    const page = await open('/l/acme/storage/doctor', doctored({ [`${AT}/scopes`]: LISTED }))
    await page.click(page.link('Usage'))
    expect([window.localStorage.length, window.sessionStorage.length]).toEqual([0, 0])
  })
  it('leads from artifacts to their findings', async () => {
    const page = await open('/l/acme/artifacts', doctored())
    await page.click(page.link('Broken links in Doctor'))
    expect(page.all('.finding').every((card) => card.textContent?.includes('artifacts.doctor'))).toBe(true)
    expect(page.link('See the artifacts with a broken link')).toBeTruthy()
  })
})
