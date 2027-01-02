// G, then the letter of a screen. What must never happen is that a letter somebody types into a field,
// an editor, rows or a box takes them to another screen, or that a jump loses what was typed.
import { afterEach, describe, expect, it, vi } from 'vitest'
import { keysNow } from '../src/keys'
import { going } from '../src/shell/going'
import { GLOBAL, SCREENS } from '../src/screens'
import { addresses, SAMPLES } from './addresses'
import { REAL } from './answers'
import { later, open, openLate, refused, settled, type ShownPage, START } from './page'
import { kept, Level } from './pinned'
import { FURTHER, leave, type State } from './states'

afterEach(leave)
const RUNS = '/l/acme/runs'
const at = () => location.pathname
const PANEL = '.go-panel'
/** One key as a keyboard sends it; whether the page took it. */
async function key(name: string, { on = document.activeElement ?? document.body, ...more }: KeyboardEventInit & { on?: Element } = {}): Promise<boolean> {
  const code = /^[a-z]$/i.test(name) ? `Key${name.toUpperCase()}` : /^\d$/.test(name) ? `Digit${name}` : name
  const event = new KeyboardEvent('keydown', { key: name, code, bubbles: true, cancelable: true, composed: true, ...more })
  on.dispatchEvent(event)
  await settled()
  return event.defaultPrevented
}
const keys = async (...all: string[]) => { for (const one of all) await key(one) }
const click = () => document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))
/** Leave what has the focus, as a click beside it does. */
function away(): void {
  click()
  ;(document.activeElement as HTMLElement).blur()
}
/** Where the focus can be typed in: its own tree too, as an editor's text is. */
const fields = (page: ShownPage): HTMLElement[] => [document.body, ...page.all('*')].flatMap((one) => (one.shadowRoot ? [...one.shadowRoot.querySelectorAll<HTMLElement>('*')] : [one]))
  .filter((one) => one.matches('textarea, select, input:not([type=radio], [type=checkbox])') || one.getAttribute('contenteditable') === 'true' || one.getAttribute('role') === 'grid')

describe('G and a letter', () => {
  it.each(SCREENS.flatMap(({ go, path, label }) => (go ? [[go, label, path === 'global' ? '/global' : `/l/acme/${path}`] as const] : [])))('%s opens %s', async (go, _label, address) => {
    const page = await open(path(address))
    await keys('g', ...go.toLowerCase().split(' '))
    expect(at()).toBe(address)
    expect(page.all('main')).toContain(document.activeElement?.closest('main'))
    expect(going.value).toBeNull()
  })
  /** A page that is not the one that the letter opens. */
  const path = (address: string) => (address === RUNS ? '/l/acme/artifacts' : RUNS)

  it('opens the page that says a screen is not built yet, as the menu does', async () => {
    const page = await open(RUNS)
    await keys('g', 'd', 's')
    expect(page.the('main', '').textContent).toContain('This screen is not built yet.')
  })
  it('goes to the level’s screen from any page of it, and in Global to what Global shows of it', async () => {
    await open('/l/borealis/artifacts')
    await keys('g', 'q')
    expect(at()).toBe('/l/borealis/scratch')
    await keys('g', '0')
    expect(at()).toBe('/global')
    await keys('g', 'q')
    expect(at()).toBe('/global/scratch')
  })
  it('changes the side that has the focus, as Ctrl+K does', async () => {
    const page = await open(RUNS)
    await page.press('Alt+J')
    const side = page.the('.beside-page', '')
    side.focus()
    await keys('g', 'q')
    expect(at()).toBe(RUNS)
    expect(page.the('.beside-page', 'Queries')).toBeTruthy()
    page.the('main', '').focus()
    await keys('g', 'a')
    expect(at()).toBe('/l/acme/artifacts')
    expect(page.the('.beside-page', 'Queries')).toBeTruthy()
  })
  it('leaves the focus to a page that takes it, and puts it at the start of any other', async () => {
    const page = await open(RUNS)
    page.link('Artifacts').focus() // in the menu
    await keys('g', 'f')
    expect(document.activeElement?.getAttribute('aria-label')).toBe('Search everything')
    leave()
    const other = await open(RUNS)
    other.link('Artifacts').focus()
    await keys('g', 'q')
    expect(document.activeElement?.id).toBe('main')
  })
  it('does nothing without a letter: Esc, a click, another window, another page and a letter of no screen end it', async () => {
    const page = await open(RUNS)
    const ends: [string, () => unknown][] = [
      ['Esc', () => key('Escape')],
      ['a click', () => document.body.dispatchEvent(new Event('pointerdown', { bubbles: true }))],
      ['another window', () => window.dispatchEvent(new Event('blur'))],
      ['a letter of no screen', () => key('z')],
      ['a number of no screen', () => key('7')],
      ['a second letter of no screen', () => keys('d', 'z')],
      ['a space', () => key(' ', { code: 'Space' })],
      ['a field that takes the focus', () => page.all('main input[type=search]')[0]?.focus()],
    ]
    for (const [name, end] of ends) {
      away()
      expect(await key('g'), name).toBe(true)
      expect(going.value, name).toBe('')
      await end()
      await settled()
      expect(going.value, name).toBeNull()
      away()
      await key('q') // a letter by itself
      expect(at(), name).toBe(RUNS)
    }
    await keys('g')
    await page.click(page.link('Artifacts'))
    expect(going.value).toBeNull()
  })
  it('waits as long as it takes, and through a Shift that is let go of', async () => {
    await open(RUNS)
    await keys('g')
    await later(60_000)
    await key('Shift', { shiftKey: true })
    expect(going.value).toBe('')
    await key('Q', { shiftKey: true })
    expect(at()).toBe('/l/acme/scratch')
  })
  it('lets a key that is no letter do what it does: Ctrl+K, F1, Enter', async () => {
    const page = await open(RUNS)
    await keys('g')
    await page.press('Ctrl+K')
    expect(page.all('dialog.palette')).toHaveLength(1)
    await page.press('Escape')
    await keys('g')
    await page.press('F1')
    expect(page.all('.key-sheet')).toHaveLength(1)
    await page.press('F1')
    await keys('g')
    expect(await key('Enter', { on: page.link('Open sessions') })).toBe(false) // the link's own
    expect(going.value).toBeNull()
    await keys('g')
    await page.press('Alt+2')
    expect([at(), going.value]).toEqual([RUNS, null])
  })
  it('hears one G of a key that is held down, and nothing of a letter that still is as the page has come', async () => {
    const page = await open(RUNS)
    await key('g')
    for (let i = 0; i < 5; i += 1) expect(await key('g', { repeat: true })).toBe(true)
    expect([at(), going.value]).toEqual([RUNS, ''])
    await key('f')
    const field = document.activeElement as HTMLInputElement
    expect(field.getAttribute('aria-label')).toBe('Search everything')
    expect(await key('f', { repeat: true })).toBe(true) // or the field would fill with it
    expect(await key('f')).toBe(false)
    expect(await key('f', { repeat: true })).toBe(false)
    expect(page.all('main')).toContain(field.closest('main'))
  })
  it('goes by what is typed, wherever the key is, and by its place where another alphabet is typed', async () => {
    await open(RUNS)
    expect(await key('i', { code: 'KeyG' })).toBe(false) // Dvorak has an i there
    away()
    await key('g', { code: 'KeyU' })
    await key('q', { code: 'KeyX' })
    expect(at()).toBe('/l/acme/scratch')
    await key('п', { code: 'KeyG' })
    await key('к', { code: 'KeyR' })
    expect(at()).toBe(RUNS)
    await key('G') // Caps Lock
    await key('Q')
    expect(at()).toBe('/l/acme/scratch')
    await key('g')
    expect(await key('Process', { code: 'KeyR', isComposing: true })).toBe(false)
    expect([at(), going.value]).toEqual(['/l/acme/scratch', null])
  })
  it.each([
    ['Greek', 'γ', ';', 'KeyQ', 'scratch'], ['Bulgarian', 'ж', ',', 'KeyQ', 'scratch'], ['Hebrew', 'ע', '/', 'KeyQ', 'scratch'], ['Hebrew', 'ע', "'", 'KeyW', 'review'],
  ])('and there, if it types no letter at all: %s, %s then %s', async (_, g, sign, code, screen) => {
    await open(RUNS)
    await key(g, { code: 'KeyG' })
    await key(sign, { code })
    expect(at()).toBe(`/l/acme/${screen}`)
  })
  it('is heard by nothing else: what has the focus does not get the letter after G', async () => {
    const page = await open(RUNS)
    const link = page.all('main a')[0] as HTMLElement
    const had: string[] = []
    link.addEventListener('keydown', (event) => had.push(event.key))
    link.focus()
    await keys('g', 'q')
    expect([had, at()]).toEqual([['g'], '/l/acme/scratch'])
  })
  it.each(['CapsLock', 'Shift', 'AltGraph'])('%s between the two is no letter, and does not end the wait', async (name) => {
    await open(RUNS)
    await key('g')
    expect(await key(name)).toBe(false)
    expect(going.value).toBe('')
    await key('Q', { code: 'KeyQ' })
    expect(at()).toBe('/l/acme/scratch')
  })
  it('but a sign is none where the keyboard has the letter elsewhere', async () => {
    await open(RUNS)
    await key('g', { code: 'KeyU' }) // Dvorak
    expect(await key("'", { code: 'KeyQ' })).toBe(false)
    expect([at(), going.value]).toEqual([RUNS, null])
    await key('Escape')
    await key('γ', { code: 'KeyG' })
    await key('Escape')
    await key('g') // and the other keyboard again
    await key(';', { code: 'KeyQ' })
    expect([at(), going.value]).toEqual([RUNS, null])
  })
  it('is not Ctrl+G, Alt+G, AltGr+G or Shift+G', async () => {
    await open(RUNS)
    for (const more of [{ ctrlKey: true }, { altKey: true }, { ctrlKey: true, altKey: true }, { metaKey: true }, { shiftKey: true }]) await key('g', more)
    expect(going.value).toBeNull()
  })
  it('never meets the page’s own F: G then F is Search, on a run whose log F follows', async () => {
    const run = FURTHER.find(({ name }) => name === 'a run that goes on, and its log scrolled up') as State
    const page = await there(run)
    const follows = () => page.all('button').find((one) => one.textContent?.includes('Follow'))?.getAttribute('aria-pressed')
    const before = follows()
    expect(before).toBeTruthy()
    await keys('g', 'd', 'f') // no screen
    expect([at(), follows()]).toEqual(['/l/acme/runs/A', before])
    away()
    await keys('g', 'f')
    expect(at()).toBe('/l/acme/search')
  })
})

describe('G and a number', () => {
  const PINS = [kept('queries', 'Queries'), kept('document:DOC1', 'Kế hoạch quý'), kept('runs?status=failed', 'Runs and jobs: Status failed'), kept('document:DOC2', 'Old plan', { gone: true, status: 'missing' })]
  const level = (pins = PINS) => new Level({ pins })
  const notice = (page: ShownPage) => page.all('.notice').map((one) => one.textContent).join()
  const groups = (page: ShownPage) => page.all(`${PANEL} h3`).map((one) => one.textContent)
  it.each([['1', '/l/acme/queries'], ['2', '/l/acme/documents/DOC1'], ['3', '/l/acme/runs?status=failed']])('opens pin %s: %s', async (digit, to) => {
    await open('/l/acme/vault', level().answers)
    await keys('g', digit)
    expect([location.pathname + location.search, going.value]).toEqual([to, null])
  })
  it.each([['a French keyboard', '&', { code: 'Digit1' }], ['a Vietnamese one', 'ă', { code: 'Digit1' }], ['the keys at the right', '1', { code: 'Numpad1' }]])('on %s too', async (_, name, more) => {
    await open('/l/acme/vault', level().answers)
    await key('g')
    await key(name, more)
    expect(at()).toBe('/l/acme/queries')
  })
  it('opens it on the side that has the focus', async () => {
    const page = await open('/l/acme/vault', level().answers)
    await page.press('Alt+J')
    page.the('.beside-page', '').focus()
    await keys('g', '1')
    expect(at()).toBe('/l/acme/vault')
    expect(page.the('.beside-page', 'Queries')).toBeTruthy()
  })
  it.each([[PINS, '9', 'Only 4 are pinned here.'], [PINS.slice(0, 1), '2', 'Only one is pinned here.'], [[], '1', 'Nothing is pinned here yet. Alt+. pins this page.']] as const)('says what there is when there is none at that number (%#)', async (pins, digit, says) => {
    const page = await open(RUNS, level([...pins]).answers)
    await keys('g', digit)
    expect([at(), going.value, notice(page)]).toEqual([RUNS, null, expect.stringContaining(says)])
  })
  it('says of a pin whose thing is gone that it is, and takes it off', async () => {
    const its = level()
    const page = await open(RUNS, its.answers)
    await keys('g', '4')
    expect([at(), its.sent, notice(page)]).toEqual([RUNS, [['unpin', { id: 'DOC2' }]], expect.stringContaining('“Old plan” is gone')])
  })
  it('says that it is not known, while the level has not said', async () => {
    const its = level()
    const page = await openLate(RUNS, { ...its.answers, [its.at]: () => new Promise(() => undefined) })
    await keys('g', '1')
    expect([at(), notice(page)]).toEqual([RUNS, expect.stringContaining('It is not known yet what is pinned here.')])
  })
  it('is nothing at Global, where Alt and a number is a level', async () => {
    const page = await open('/global', level().answers)
    await keys('g', '1')
    expect([at(), going.value, notice(page)]).toEqual(['/global', null, ''])
    await page.press('Alt+2')
    expect(at()).toMatch(/^\/l\/acme\//)
  })
  it('is no number after D or S', async () => {
    await open(RUNS, level().answers)
    await keys('g', 'd', '1')
    expect([at(), going.value]).toEqual([RUNS, null])
  })
  it('stands first in the list, and all levels last; a click on one opens it', async () => {
    const page = await open(RUNS, level(Array.from({ length: 12 }, (_, n) => kept(`document:D${n}`, `Plan ${n}`))).answers)
    await keys('g')
    await later(400)
    expect([groups(page)[0], groups(page).at(-1)]).toEqual(['Pinned', 'All levels'])
    const lines = page.all(`${PANEL} .go-group:first-child .go-line`)
    expect(lines.map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual(Array.from({ length: 9 }, (_, n) => `${n + 1} Plan ${n}`))
    await page.click(lines[2] as HTMLElement)
    expect([at(), going.value]).toEqual(['/l/acme/documents/D2', null])
    await keys('g', 'd')
    expect(groups(page)).toEqual(['Design space', 'Data'])
  })
  it('has no pins in the list where there are none, and at Global its own pages first', async () => {
    const page = await open(RUNS, level([]).answers)
    await keys('g')
    await later(400)
    expect(groups(page)[0]).toBe('Home')
    await key('Escape')
    await page.press('Alt+0')
    await keys('g')
    await later(400)
    expect(groups(page).slice(0, 2)).toEqual(['All levels', 'Home'])
    expect(page.all(`${PANEL} .go-group:first-child .go-line`).map((one) => one.textContent?.replace(/\s+/g, ' ').trim())).toEqual(['0 Overview', 'C Schedule', 'S T Tenants', 'S D Doctor and backups'])
    expect(page.all(`${PANEL} .go-line`).filter((one) => /Schedule/.test(one.textContent ?? ''))).toHaveLength(1)
  })
  it('stands on the sheet of keys too', async () => {
    const page = await open(RUNS, level().answers)
    await page.press('F1')
    const section = page.all('.key-sheet section').at(-1) as HTMLElement
    expect(section.textContent).toMatch(/Go to a screen or a pin: G, then the letter or the number.*Pinned/)
    await page.click(section.querySelector('.go-line') as HTMLElement)
    expect([at(), page.all('.key-sheet')]).toEqual(['/l/acme/queries', []])
  })
})

async function there({ address, answers, typed, go }: State): Promise<ShownPage> {
  const page = await open(address, typeof answers === 'function' ? answers() : answers, typed)
  await vi.dynamicImportSettled()
  await settled()
  await go(page)
  await later(500)
  return page
}

describe('a letter that is typed stays where it is typed', () => {
  it.each([...addresses.map((one) => ({ ...one, name: one.address, go: () => undefined })), ...FURTHER])('in each field, editor and rows of $name', async (state) => {
    const page = await there(state)
    const was = location.href
    for (const field of fields(page)) {
      click() // or what was typed in the one before would keep G from being heard, and not this one
      field.focus()
      const name = `${field.tagName} ${field.className} ${field.getAttribute('aria-label')}`
      expect(await key('g', { on: field }), name).toBe(false)
      expect(await key('q', { on: field }), name).toBe(false)
      expect([location.href, going.value], name).toEqual([was, null])
    }
    // and nowhere while Esc closes something: a question, a box, an open menu, a form in the page; but not
    // a preview, which the pointer may have opened by the way, nor what is lit in a text, which is read there, nor
    // focus mode, which goes on from page to page, nor the menu, whose letters these are, nor the filters, which
    // are as they are in their column
    away()
    const esc = keysNow().flatMap(({ lines }) => lines).some((line) => line.keys.split(' | ').includes('Escape') && !/^(Close the (preview|menu|filters)|Put them out|Leave focus mode)$/.test(line.does))
    await key('g')
    expect(going.value === null, state.name).toBe(esc)
  })
  it('also after a G that was pressed before the field had the focus', async () => {
    const page = await open(RUNS)
    await key('g')
    const field = page.all('main input[type=search]')[0] as HTMLInputElement
    expect(await key('q', { on: field })).toBe(false) // the focus came without a word
    expect([at(), going.value]).toEqual([RUNS, null])
    click()
    await key('g')
    const rows = document.body.appendChild(document.createElement('div'))
    rows.setAttribute('role', 'grid')
    expect(await key('q', { on: rows })).toBe(false)
    rows.remove()
    expect([at(), going.value]).toEqual([RUNS, null])
  })
  it('and a menu’s letters are its own', async () => {
    const page = await open('/l/acme/projects/scn-extract', SAMPLES['projects/:name']?.answers)
    await page.press('Alt+U')
    expect(await key('g')).toBe(false)
    expect(going.value).toBeNull()
    await page.press('Escape')
    await key('g')
    expect(going.value).toBe('')
  })
})

describe('a jump loses nothing that was typed', () => {
  const ID = SAMPLES['design/:id']?.at ?? ''
  const field = (page: ShownPage, label: string, inside = 'main') => page.all<HTMLInputElement>(`${inside} input`).find((one) => (one.getAttribute('aria-label') ?? one.labels?.[0]?.textContent ?? '').startsWith(label))
  const back = async () => { window.history.back(); await later(300) }
  async function typeIn(into: HTMLInputElement | undefined, text: string): Promise<void> {
    if (!into) throw new Error('no such field')
    into.focus()
    into.value = text
    into.dispatchEvent(new Event('input', { bubbles: true }))
    await settled()
  }
  /** An answer that comes when the test says so. */
  function late(answer: unknown) {
    let give = (): void => undefined
    const until = new Promise<void>((ok) => { give = ok })
    return { answer: () => until.then(() => answer), come: async () => { give(); await later(300) } }
  }
  const BUSY = refused(409, 'LEVEL_BUSY', 'something else writes', 'Try again.')
  const [TASK, DESIGN, INITIATIVE] = [SAMPLES['tasks/:id'], SAMPLES['design/:id'], SAMPLES['initiatives/:id']]
  const LINES = [
    ['a subtask', TASK, 'Add a subtask', '/tasks/add'], ['an initiative’s next task', INITIATIVE, 'Add a task to it', '/tasks/add'],
    ['a line of a checklist', DESIGN, 'Add a line for this design', '/lines/add'],
  ] as const
  it.each(LINES)('%s that is refused after it is there again, and the notice says which it was', async (_, sample, label, path) => {
    const page = await open(`/l/acme/${sample?.at}`, sample?.answers)
    const said = late(BUSY)
    page.answers[`POST /api/levels/acme${path === '/lines/add' ? `/designs/${ID.split('/')[1]}` : ''}${path}`] = said.answer
    await page.fill(label, 'ask the DBA tomorrow')
    await page.press('Enter')
    expect(field(page, label)?.value).toBe('')
    away()
    await keys('g', 'q')
    await said.come()
    expect(at()).toBe('/l/acme/scratch')
    expect(page.all('.notice').map((one) => one.textContent).join()).toContain('“ask the DBA tomorrow” was not added: something else writes')
    await back()
    expect(field(page, label)?.value).toBe('ask the DBA tomorrow')
  })
  it.each(LINES)('%s whose answer got lost may be added or not, says the notice', async (_, sample, label, path) => {
    const page = await open(`/l/acme/${sample?.at}`, sample?.answers)
    page.answers[`POST /api/levels/acme${path === '/lines/add' ? `/designs/${ID.split('/')[1]}` : ''}${path}`] = () => { throw new TypeError('Failed to fetch') }
    await page.fill(label, 'ask the DBA tomorrow')
    await page.press('Enter')
    const notice = page.the('.notice', '').textContent
    expect(notice).toContain('“ask the DBA tomorrow” may be added or not: the connection broke before the console said what came of this')
    expect(notice).toContain('look at what shows here before you do it again')
  })
  it.each(LINES)('%s that is refused while one is back already, and has begun another', async (_, sample, label, path) => {
    const page = await open(`/l/acme/${sample?.at}`, sample?.answers)
    const said = late(BUSY)
    page.answers[`POST /api/levels/acme${path === '/lines/add' ? `/designs/${ID.split('/')[1]}` : ''}${path}`] = said.answer
    await page.fill(label, 'ask the DBA')
    await page.press('Enter')
    away()
    await keys('g', 'q')
    await back()
    await page.fill(label, 'and')
    await said.come()
    expect(field(page, label)?.value).toBe('ask the DBA and')
  })
  it.each(LINES)('%s with the same page on both sides: neither takes the other’s away', async (_, sample, label) => {
    const page = await open(`/l/acme/${sample?.at}`, sample?.answers)
    await page.press('Alt+J')
    await vi.waitFor(async () => { await settled(); expect(field(page, label, '.beside-page')).toBeTruthy() })
    await typeIn(field(page, label), 'ask the DBA')
    away()
    page.the('main', '').focus()
    await keys('g', 'q')
    expect(field(page, label, '.beside-page')?.value).toBe('') // each side has its own line
    await page.press('Alt+J')
    expect(page.all('.beside-page')).toEqual([])
    await back()
    expect(field(page, label)?.value).toBe('ask the DBA')
  })
  it('two lines of one page are both there', async () => {
    const page = await open(`/l/acme/${TASK?.at}`, TASK?.answers)
    await page.press('Alt+J')
    await vi.waitFor(async () => { await settled(); expect(field(page, 'Add a subtask', '.beside-page')).toBeTruthy() })
    await typeIn(field(page, 'Add a subtask'), 'ask the DBA')
    away()
    page.the('main', '').focus()
    await keys('g', 'q')
    await typeIn(field(page, 'Add a subtask', '.beside-page'), 'write it down')
    away()
    await page.press('Alt+J')
    await back()
    expect(field(page, 'Add a subtask')?.value).toBe('ask the DBA write it down')
  })
  it('a line that is there again is read again: its day and its tags show', async () => {
    const page = await open(`/l/acme/${TASK?.at}`, { ...TASK?.answers, 'POST /api/levels/acme/tasks/line': { read: [{ what: 'due', value: '2026-12-23', words: 'tomorrow' }], read_on: '2026-12-22' } })
    await page.fill('Add a subtask', 'ask the DBA tomorrow')
    away()
    await keys('g', 'q')
    await back()
    await later(200)
    expect(page.all('.read-chip').length).toBeGreaterThan(0)
  })
  it('the title of a design that was made does not come back, wherever its reader is by then', async () => {
    const NEW = 'POST /api/levels/acme/documents/new'
    const page = await open('/l/acme/designs/new', { ...SAMPLES['designs/new']?.answers, ...DESIGN?.answers, [NEW]: { ...REAL.documents.made, id: ID.split('/')[1] } })
    await page.fill('Title', 'Orders extract')
    await page.press('Ctrl+Enter')
    await later(300)
    expect(at()).toBe(`/l/acme/${ID}`)
    await back()
    expect(field(page, 'Title')?.value).toBe('')
    const made = late(page.answers[NEW]) // and again, left before the answer comes
    page.answers[NEW] = made.answer
    await page.fill('Title', 'Orders extract')
    await page.press('Ctrl+Enter')
    away()
    await keys('g', 'q')
    await made.come()
    await back()
    expect(field(page, 'Title')?.value).toBe('')
  })
  it('a title that was refused after the page was left is there again', async () => {
    const made = late(BUSY)
    const page = await open('/l/acme/designs/new', { ...SAMPLES['designs/new']?.answers, 'POST /api/levels/acme/documents/new': made.answer })
    await page.fill('Title', 'Orders extract')
    await page.press('Ctrl+Enter')
    away()
    await keys('g', 'q')
    await made.come()
    await back()
    expect(field(page, 'Title')?.value).toBe('Orders extract')
  })
  it.each([
    ['a subtask’s line', SAMPLES['tasks/:id'], 'Add a subtask'], ['an initiative’s next task', SAMPLES['initiatives/:id'], 'Add a task to it'],
    ['a line of a design’s checklist', { ...SAMPLES['design/:id'], at: ID }, 'Add a line for this design'], ['the title of a new design', SAMPLES['designs/new'], 'Title'],
  ])('%s is there again, by whatever way one comes back', async (_, sample, label) => {
    const address = `/l/acme/${sample?.at}`
    const page = await open(address, { ...SAMPLES['designs/new']?.answers, ...sample?.answers })
    const field = () => page.all<HTMLInputElement>('main input').find((one) => (one.getAttribute('aria-label') ?? one.labels?.[0]?.textContent ?? '').startsWith(label))
    await page.fill(label, 'ask the DBA tomorrow')
    away()
    await keys('g', 'q')
    expect([at(), field()]).toEqual(['/l/acme/scratch', undefined])
    window.history.back()
    await later(300)
    expect(field()?.value).toBe('ask the DBA tomorrow')
    await page.fill(label, '')
    away()
    await keys('g', 'q')
    window.history.back()
    await later(300)
    expect(field()?.value).toBe('')
  })
  it('nor is it on the page of another thing', async () => {
    const page = await open('/l/acme/designs/new', SAMPLES['designs/new']?.answers)
    await page.fill('Title', 'Orders')
    away()
    await page.press('Alt+3')
    expect([at(), page.all<HTMLInputElement>('main input[type=text]').map(({ value }) => value).join('')]).toEqual(['/l/borealis/designs/new', ''])
    await page.press('Alt+2')
    expect(page.all<HTMLInputElement>('main input[type=text]').map(({ value }) => value)).toContain('Orders')
  })
})

describe('the list', () => {
  const lines = (page: ShownPage) => page.all(`${PANEL} a`).map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
  it('opens a third of a second after G, with every screen and its letters, and says which are not built', async () => {
    const page = await open(RUNS)
    await key('g')
    await later(300)
    expect(page.all(PANEL)).toEqual([])
    await later(60)
    expect(lines(page)).toHaveLength(33) // Quick capture has a key of its own
    expect(lines(page)).toEqual(expect.arrayContaining(['Q Queries', 'D L Design library', 'F Search and commands (find)', 'X Review queue (cross them off)', '0 Global schedule and metrics']))
    expect(page.all(`${PANEL} a b`).map((one) => one.textContent).join('')).toMatch(/^TIW/)
    expect(page.the(PANEL, '').textContent).toContain('G …')
    await key('Escape')
    expect(page.all(PANEL)).toEqual([])
  })
  it('never shows for who knows the letter', async () => {
    const page = await open(RUNS)
    await keys('g', 'q')
    await later(1000)
    expect(page.all(PANEL)).toEqual([])
  })
  it('shows at once what a second letter opens, after D and after S', async () => {
    const page = await open(RUNS)
    await keys('g', 'd')
    expect(lines(page)).toEqual(['D L Design library', 'D N New design', 'D P Design page', 'D S Sources · not built yet', 'D I Dictionaries · not built yet'])
    expect(page.the(PANEL, '').textContent).toContain('now the second letter')
    await key('Escape')
    await keys('g', 's')
    expect(lines(page)).toEqual(['S V Vault', 'S P Promote', 'S T Tenants and settings', 'S D Storage, Doctor and backups'])
  })
  it('opens what is clicked in it', async () => {
    const page = await open(RUNS)
    await key('g')
    await later(400)
    const queries = page.the(`${PANEL} a`, 'Queries')
    queries.dispatchEvent(new Event('pointerdown', { bubbles: true })) // no click elsewhere
    await settled()
    await page.click(queries)
    expect(at()).toBe('/l/acme/scratch')
    expect(page.all(PANEL)).toEqual([])
  })
  it('says to a screen reader what it waits for', async () => {
    const page = await open(RUNS)
    const said = () => page.all('[role=status].go-said').map((one) => one.textContent?.trim()).join()
    expect(said()).toBe('')
    await key('g')
    await later(400)
    expect(said()).toBe('Go to a screen: now its letter, or the number of a pin. F1 has them all.')
    await key('d')
    expect(said()).toBe('G D: now the second letter.')
    await key('Escape')
    expect(said()).toBe('')
  })
})

describe('the letters are said', () => {
  it('in the menu, at each screen, and lit while one is waited for', async () => {
    const page = await open(RUNS)
    const nav = page.the('nav', 'toft')
    expect([...nav.querySelectorAll('.go-key')].map((one) => one.textContent)).toEqual(SCREENS.filter((one) => one !== GLOBAL).map(({ go }) => go ?? '').filter(Boolean))
    expect(page.the('nav a', 'Design library').title).toBe('G, then D, then L')
    expect(page.the('nav a', 'Queries').title).toBe('G, then Q')
    expect(nav.textContent).toContain('G and a letter goes to a screen')
    expect(nav.matches('.lit')).toBe(false)
    await key('g')
    expect(nav.matches('.lit')).toBe(true)
  })
  it('on the sheet of keys, where G does it now, and that it waits while one is in a field', async () => {
    const page = await open(RUNS)
    await page.press('F1')
    const letters = () => page.all('.key-sheet .go-list a')
    const heading = () => page.all('.key-sheet h3').map((one) => one.textContent).find((text) => text?.startsWith('Go to a screen'))
    expect(letters()).toHaveLength(33)
    expect(heading()).toBe('Go to a screen or a pin: G, then the letter or the number')
    await page.click(letters().find((one) => one.textContent?.includes('Artifacts')) as HTMLElement)
    expect(at()).toBe('/l/acme/artifacts')
    expect(page.all('.key-sheet')).toEqual([])
    await page.press('Alt+Q')
    await page.press('F1')
    expect(heading()).toBe('Go to a screen or a pin: G, then the letter or the number, once you are out of here')
    await page.press('F1')
    await page.press('Ctrl+K')
    await page.press('F1')
    expect([letters(), heading()]).toEqual([[], undefined]) // under a box no key of the page does anything
  })
})

it('goes from an archived level and from one that is gone, as the menu does', async () => {
  await open(RUNS, { '/api/start': { ...START, levels: START.levels.map((one) => ({ ...one, status: one.name === 'acme' ? 'archived' : one.status })) } })
  await keys('g', 'a')
  expect(at()).toBe('/l/acme/artifacts')
  leave()
  const gone = await open('/l/gone/runs')
  await keys('g', 'a')
  expect(at()).toBe('/l/gone/artifacts')
  expect(gone.text).toContain('There is no level gone')
})
