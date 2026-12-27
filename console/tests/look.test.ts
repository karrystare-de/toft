// The look of the console (ticket 132): light, dark, or as the computer has it, picked once for every
// level. The page has it in one place, which the server wrote before the page came.
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { isDark } from '../src/look'
import { type Answers, close, later, open, refused, settled, START } from './page'

const KEPT = '/api/levels/personal/screens/everywhere'
type Page = Awaited<ReturnType<typeof open>>
const meta = () => document.head.querySelector<HTMLMetaElement>('meta[name=color-scheme]')
const look = () => meta()?.content
/** What the server wrote into the page, as `toft.console.pages` does. */
const served = (content: string) => { (meta() as HTMLMetaElement).content = content }
beforeEach(() => { document.head.append(Object.assign(document.createElement('meta'), { name: 'color-scheme', content: 'light dark' })) })
afterEach(() => { close(); meta()?.remove(); vi.restoreAllMocks() })

const nameOf = (one: Element) => [...one.childNodes].find((part) => part.nodeType === Node.TEXT_NODE && part.textContent?.trim())?.textContent?.trim()
const buttons = (page: Page) => page.all('nav .look button')
const current = (page: Page) => buttons(page).filter((one) => one.getAttribute('aria-current') === 'true').map((one) => nameOf(one))
const press = (page: Page, name: string) => page.click(buttons(page).find((one) => nameOf(one) === name) as HTMLElement)
const sent = (page: Page) => page.of('/personal/screens/everywhere', 'POST').map(({ body }) => (body as { changed: object }).changed)
const saying = (look: unknown): Answers => ({ '/api/start': { ...START, look } })

describe('the switch at the foot of the menu', () => {
  it('has the look that the page came with, and a press changes the page at once, for every level', async () => {
    served('dark')
    const page = await open('/l/acme/runs')
    expect(page.the('nav [role=group]', 'Light').getAttribute('aria-labelledby')).toBe(page.the('nav .look-name', 'Look, for all levels').id)
    expect(buttons(page).map((one) => nameOf(one))).toEqual(['Light', 'Dark', 'As the computer'])
    expect(current(page)).toEqual(['Dark'])
    for (const [name, content, kept] of [['Light', 'light', 'light'], ['As the computer', 'light dark', ''], ['Dark', 'dark', 'dark']] as const) {
      await press(page, name)
      expect([look(), current(page)]).toEqual([content, [name]])
      await later(400)
      expect(sent(page).at(-1)).toEqual({ look: kept })
    }
    expect(sent(page)).toHaveLength(3)
    await page.click(page.the('header button', 'borealis'))
    expect([look(), current(page)]).toEqual(['dark', ['Dark']])
  })
  it('is the same in Global, which is no level', async () => {
    const page = await open('/global')
    expect(current(page)).toEqual(['As the computer'])
    await press(page, 'Dark')
    await later(400)
    expect([look(), sent(page)]).toEqual(['dark', [{ look: 'dark' }]])
  })
  it('leaves whether the menu is folded as it is, and that the look', async () => {
    const page = await open('/l/acme/runs')
    await press(page, 'Dark')
    await page.press('Ctrl+\\')
    await later(400)
    expect([sent(page), look(), page.all('nav').length]).toEqual([[{ look: 'dark', folded: 'yes' }], 'dark', 0])
  })
})

describe('Ctrl+K', () => {
  const doIt = (page: Page) => page.all('.palette [role=group]').filter((one) => one.querySelector('.palette-group')?.textContent === 'Do it').flatMap((one) => [...one.querySelectorAll('[role=option]')].map((line) => (line.textContent ?? '').replace(/\s+/g, ' ').trim()))
  const ask = async (page: Page, text: string) => {
    await page.press('Ctrl+K')
    await page.fill('Search and commands', text)
    await later(1000)
  }
  const ALL = ['Look: light', 'Look: dark', 'Look: as the computer']
  it.each(['/l/acme/runs', '/global'])('has the three, by the words that a person has for them, at %s', async (address) => {
    served('light')
    const page = await open(address)
    for (const [typed, names] of [['look', ALL], ['theme', ALL], ['dark mode', ['Look: dark']], ['dark', ['Look: dark']], ['light', ['Look: light']], ['dark theme', ['Look: dark']], ['night', ['Look: dark']], ['new', []], ['li', ['Look: light']]] as const) {
      await ask(page, typed)
      expect(doIt(page).filter((line) => line.startsWith('Look:')).map((line) => line.replace(/ ?for all levels.*$/, '')), typed).toEqual(names)
      await page.press('Escape')
    }
    await ask(page, 'look')
    expect(doIt(page).map((line) => line.replace(/^.*?(for all levels)/, '$1'))).toEqual(['for all levels · on now', 'for all levels', 'for all levels'])
  })
  it.each(['look', 'theme', 'dark'])('has them before the operations that only have the word: %s', async (typed) => {
    const page = await open('/l/acme/runs', { '/api/levels/acme/commands': { operations: ['look', 'theme', 'dark'].map((word) => ({ name: `demo.${word}_up`, help: `The ${word} of it.`, tier: 'S1', in: 'main' })) } })
    await ask(page, typed)
    const groups = page.all('.palette .palette-group').map((one) => one.textContent)
    expect(groups).toEqual(expect.arrayContaining(['Do it', 'Operations']))
    expect(groups.indexOf('Do it')).toBeLessThan(groups.indexOf('Operations'))
  })
  it('changes it by Enter, also while the menu is folded, and the page has the focus again', async () => {
    const page = await open('/l/acme/runs')
    await page.press('Ctrl+\\')
    await ask(page, 'dark mode')
    expect(page.all('.palette [aria-selected=true]').map((one) => one.textContent)).toEqual([expect.stringContaining('Look: dark')])
    await page.press('Enter')
    await later(400)
    expect([look(), page.all('.palette').length, location.pathname]).toEqual(['dark', 0, '/l/acme/runs'])
    expect(sent(page)).toEqual([{ folded: 'yes' }, { look: 'dark' }])
    await ask(page, 'look')
    expect(doIt(page).filter((line) => line.endsWith('on now'))).toEqual([expect.stringMatching(/^Look: dark/)])
  })
})

describe('what the server says of it, as it is asked now and again', () => {
  it('is taken: another console on this computer changed it', async () => {
    const page = await open('/l/acme/runs', saying('dark'))
    expect([look(), current(page)]).toEqual(['dark', ['Dark']])
    page.answers['/api/start'] = { ...START, look: '' }
    await later(31_000)
    expect([look(), sent(page)]).toEqual(['light dark', []])
  })
  it.each([null, undefined, 'purple', 7])('turns no page when it can’t say, or says what this page doesn’t know: %s', async (said) => {
    served('dark')
    const page = await open('/l/acme/runs', saying(said))
    await later(31_000)
    expect(look()).toBe('dark')
    expect(page.of('/api/start').length).toBeGreaterThan(1)
  })
  it('is older than what was picked while it was asked', async () => {
    let answer: (said: object) => void = () => undefined
    const page = await open('/l/acme/runs', saying(''))
    page.answers['/api/start'] = () => new Promise<object>((done) => { answer = done })
    await later(31_000)
    await press(page, 'Dark')
    await later(1000) // it is kept by now
    answer({ ...START, look: '' })
    await settled()
    expect(look()).toBe('dark')
    page.answers['/api/start'] = { ...START, look: 'light' }
    await later(61_000)
    expect(look()).toBe('light') // and the next one counts again
  })
  it('is older too than one that was kept while it was asked, though that was picked before', async () => {
    const says: Record<string, (said: object) => void> = {}
    const page = await open('/l/acme/runs', { ...saying(''), [`POST ${KEPT}`]: () => new Promise<object>((done) => { says.kept = done }) })
    page.answers['/api/start'] = () => new Promise<object>((done) => { says.start = done })
    await later(29_000)
    await press(page, 'Dark')
    await later(2000) // it is on its way as the question goes out
    expect(Object.keys(says)).toEqual(['kept', 'start'])
    says.kept?.({})
    await settled()
    says.start?.({ ...START, look: '' })
    await settled()
    expect(look()).toBe('dark')
  })
  it('counts for nothing as long as what was picked here could not be kept', async () => {
    const page = await open('/l/acme/runs', { ...saying(''), [`POST ${KEPT}`]: refused(500, 'CATALOG_BUSY', 'locked', 'Wait.') })
    await press(page, 'Dark')
    await later(31_000)
    expect(look()).toBe('dark')
  })
})

describe('one that can’t be kept', () => {
  const told = (page: Page) => page.all('.notice').map((one) => (one.textContent ?? '').replace(/\s+/g, ' ').trim())
  const ALONE = 'This look is for this page alone, as it could not be kept'
  it.each([
    ['another program has Personal’s catalog', '/l/acme/runs', refused(500, 'CATALOG_BUSY', 'personal is locked', 'Wait.'), 'personal is locked'],
    ['the console is held to a tenant', '/l/acme/runs', refused(403, 'TENANT_LOCKED', 'this process is held to acme', 'Unset TOFT_TENANT.'), 'this process is held to acme'],
    ['a new home has no Personal', '/', refused(404, 'LEVEL_NOT_FOUND', 'no level has that name', 'Pick personal or a tenant in the switcher'), 'there is no Personal yet, which would keep it Pick it again once there is one.'],
  ])('turns the page and says once that it is for that alone: %s', async (_, address, refusal, why) => {
    const page = await open(address, { ...saying(''), [`POST ${KEPT}`]: refusal })
    await press(page, 'Dark')
    expect([look(), told(page)]).toEqual(['dark', []])
    await later(400)
    expect(told(page)).toEqual([expect.stringContaining(`${ALONE}: ${why}`)])
    await page.click(page.the('.notice button', 'Hide'))
    await press(page, 'Light')
    await later(400)
    expect([look(), told(page), sent(page).length]).toEqual(['light', [], 2])
    page.answers[`POST ${KEPT}`] = {}
    await press(page, 'Dark')
    await later(400)
    expect([look(), told(page)]).toEqual(['dark', []])
    page.answers[`POST ${KEPT}`] = refusal // and once more after it was kept
    await press(page, 'Light')
    await later(400)
    expect(told(page)).toHaveLength(1)
  })
  it('says so too when the console is not reached, and nothing of a fold of the menu', async () => {
    const page = await open('/l/acme/runs', { ...saying(''), [`POST ${KEPT}`]: () => Promise.reject(new TypeError('Failed to fetch')) })
    await page.press('Ctrl+\\')
    await later(400)
    expect(told(page)).toEqual([])
    await page.press('Ctrl+\\')
    await press(page, 'Dark')
    await later(400)
    expect(told(page)).toEqual([expect.stringMatching(/The look may be kept or not|This look is for this page alone/)])
  })
})

describe('another tab', () => {
  class Tabs {
    static open: Tabs[] = []
    onmessage?: () => unknown
    said: unknown[] = []
    constructor() { Tabs.open.push(this) }
    postMessage(what: unknown) { this.said.push(what) }
    close() { Tabs.open = Tabs.open.filter((one) => one !== this) }
  }
  it('is told once the server has it, and asks the server for it', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', saying(''))
    const [tab, ...more] = Tabs.open
    expect(more).toEqual([])
    await press(page, 'Dark')
    expect(tab?.said).toEqual([])
    await later(400)
    expect(tab?.said).toEqual([null]) // no word of it: whoever has this address may hear it
    await page.press('Ctrl+\\')
    await later(400)
    expect(tab?.said).toHaveLength(1) // that is this tab's own
    page.answers['/api/start'] = { ...START, look: 'light' } // the other one picked
    tab?.onmessage?.()
    await settled()
    expect([look(), tab?.said.length]).toEqual(['light', 1])
  })
  it('is told of one that is picked as the page is left, which goes out with its last word', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs')
    await press(page, 'Dark')
    window.dispatchEvent(new Event('pagehide'))
    await settled()
    expect([sent(page), Tabs.open[0]?.said]).toEqual([[{ look: 'dark' }], [null]])
  })
  it('hears nothing of one that could not be kept', async () => {
    vi.stubGlobal('BroadcastChannel', Tabs)
    const page = await open('/l/acme/runs', { [`POST ${KEPT}`]: refused(500, 'CATALOG_BUSY', 'locked', 'Wait.') })
    await press(page, 'Dark')
    await later(1000)
    expect(Tabs.open[0]?.said).toEqual([])
  })
})

it('is dark for what can’t take a colour’s name, by what is picked, else by the computer as it changes', async () => {
  const computer = window.matchMedia('(prefers-color-scheme: dark)')
  const { device } = (window as unknown as { happyDOM: { settings: { device: { prefersColorScheme: string } } } }).happyDOM.settings
  /** As the computer turns, which the page is told of here with its window's next size. */
  const turn = (to: string) => { device.prefersColorScheme = to; window.dispatchEvent(new Event('resize')) }
  const page = await open('/l/acme/runs')
  expect([computer.matches, isDark.value]).toEqual([false, false])
  turn('dark')
  expect([computer.matches, isDark.value]).toEqual([true, true])
  await press(page, 'Light')
  expect(isDark.value).toBe(false)
  turn('light')
  await press(page, 'Dark')
  expect(isDark.value).toBe(true)
  await press(page, 'Light')
  expect(isDark.value).toBe(false)
})
