// The script that the console's server puts into JupyterLab's page (public/lab.js): which keys it
// hands over and which it leaves, what it says of the notebooks, and to whom.
import { beforeEach, describe, expect, it, vi } from 'vitest'
import script from '../public/lab.js?raw'

const CONSOLE = 'http://127.0.0.1:8700'
type Heard = (event: Record<string, unknown>) => void
interface Document { path: string; isReady: boolean; model: { dirty: boolean; readOnly?: boolean }; contentsModel?: { writable: boolean }; save: () => Promise<void> }
const file = (path: string, dirty = false, more: Partial<Document> = {}): Document => {
  const one: Document = { path, isReady: true, model: { dirty }, save: () => { one.model.dirty = false; return Promise.resolve() }, ...more }
  return one
}

/** Something in JupyterLab's page; `took` tells how often it got the keyboard. */
let now: { activeElement: unknown } // the page's document
let Thing: new () => { isConnected: boolean; took: number; how: unknown; focus: (how?: unknown) => void }
beforeEach(() => { Thing = class { isConnected = true; took = 0; how: unknown; focus(how?: unknown) { this.took += 1; this.how = how; now.activeElement = this } } })

/** JupyterLab's page with `open` documents, the first in front; `alone` in a tab of its own. */
function labPage(open: Document[] = [], { alone = false, more = () => ({}) }: { alone?: boolean; more?: () => Record<string, unknown> } = {}) {
  const heard: Record<string, Heard> = {}
  const told: [message: unknown, to: string][] = []
  const opened = vi.fn(() => null)
  const sent = vi.fn((asked: Request | string) => Promise.resolve(new Response(typeof asked === 'string' ? asked : asked.url)))
  const around = { postMessage: (message: unknown, to: string) => { told.push([message, to]) } }
  const shell = {
    currentWidget: open[0] ? { context: open[0], activate: vi.fn() } : null,
    widgets: () => [...open.map((context) => ({ context })), { title: 'Launcher' }][Symbol.iterator](),
  }
  const page: Record<string, unknown> = {
    location: { href: 'http://127.0.0.1:8701/lab/tree/a.ipynb' },
    jupyterapp: { shell },
    open: opened,
    fetch: sent,
    matchMedia: () => ({ addEventListener: () => undefined }),
    addEventListener: (type: string, run: Heard, capture?: boolean) => { heard[type] = run; if (type === 'keydown') expect(capture).toBe(true) },
    HTMLElement: Thing,
    ...more(),
  }
  page.top = alone ? page : around
  const document = { currentScript: { dataset: { console: CONSOLE } }, body: { dataset: {} as Record<string, string> }, activeElement: null as unknown, focused: true, hasFocus: () => document.focused }
  document.activeElement = document.body
  now = document
  new Function('window', 'document', script)(page, document)
  const press = (code: string, key: string, more = {}) => {
    const event = { code, key, preventDefault: vi.fn(), stopImmediatePropagation: vi.fn(), ...more }
    heard.keydown?.(event)
    return event.preventDefault.mock.calls.length === 1 && event.stopImmediatePropagation.mock.calls.length === 1
  }
  const say = (data: unknown, from: unknown = around, origin = CONSOLE) => heard.message?.({ data, source: from, origin })
  return { page: page as unknown as Window, shell, told, heard, press, say, opened, sent, document, open }
}
beforeEach(() => { vi.useFakeTimers() })
const said = ({ told }: { told: [unknown, string][] }) => told.map(([message]) => message)

it.each([
  ['Ctrl+K', 'KeyK', 'k', { ctrlKey: true }],
  ['Ctrl+Shift+Space', 'Space', ' ', { ctrlKey: true, shiftKey: true }],
  ['Alt+1', 'Digit1', '1', { altKey: true }],
  ['Alt+9', 'Digit9', '9', { altKey: true }],
  ['Alt+2', 'Digit2', 'é', { altKey: true }], // a French keyboard: by its place, as the console does
  ['Alt+E', 'KeyE', 'e', { altKey: true }],
  ['Alt+E', 'KeyD', 'e', { altKey: true }], // Dvorak
  ['F1', 'F1', 'F1', {}],
])('it hands %s over, before JupyterLab has it', (keys, code, key, held) => {
  const lab = labPage()
  expect(lab.press(code, key, held)).toBe(true)
  expect(lab.told).toEqual([[{ toft: 'lab', keys }, CONSOLE]])
})

it.each([
  ['a letter', 'KeyK', 'k', {}],
  ['the letter e', 'KeyE', 'e', {}],
  ['a digit', 'Digit1', '1', {}],
  ['AltGr and K, which types a sign', 'KeyK', 'ĸ', { altKey: true, ctrlKey: true }],
  ['Alt+0, which only the console’s page has', 'Digit0', '0', { altKey: true }],
  ['AltGr and E, which types €', 'KeyE', '€', { altKey: true, ctrlKey: true }],
  ['Alt with the number pad, which types a sign', 'Numpad1', '1', { altKey: true }],
  ['Shift+Alt+1', 'Digit1', '1', { altKey: true, shiftKey: true }],
  ['Ctrl+Shift+K', 'KeyK', 'k', { ctrlKey: true, shiftKey: true }],
  ['Ctrl+Enter', 'Enter', 'Enter', { ctrlKey: true }],
  ['Shift+F1', 'F1', 'F1', { shiftKey: true }],
  ['a ?, which a notebook is full of', 'Slash', '?', { shiftKey: true }],
  ['Ctrl+K while a sign is composed', 'KeyK', 'k', { ctrlKey: true, isComposing: true }],
  ['Meta+K', 'KeyK', 'k', { metaKey: true }],
  ['Ctrl+Meta+K', 'KeyK', 'k', { ctrlKey: true, metaKey: true }],
])('it leaves %s to JupyterLab', (_, code, key, held) => {
  const lab = labPage()
  expect(lab.press(code, key, held)).toBe(false)
  expect(lab.told).toEqual([])
})

it('a key that is held down is handed over once, and never reaches JupyterLab', () => {
  const lab = labPage()
  expect(lab.press('KeyK', 'k', { ctrlKey: true })).toBe(true)
  expect(lab.press('KeyK', 'k', { ctrlKey: true, repeat: true })).toBe(true)
  expect(lab.told).toHaveLength(1)
})

it('it says which notebook is in front, what is open and what is not saved, and says it again only when that changes', () => {
  const [a, b] = [file('q3/orders.ipynb'), file('notes.md', true)]
  const lab = labPage([a, b, b]) // one of them in two of its tabs
  vi.advanceTimersByTime(3000)
  expect(said(lab)).toEqual([{ toft: 'lab', notebook: 'q3/orders.ipynb', open: ['q3/orders.ipynb', 'notes.md'], unsaved: ['notes.md'] }])
  a.model.dirty = true
  vi.advanceTimersByTime(600)
  expect(said(lab).at(-1)).toEqual({ toft: 'lab', notebook: 'q3/orders.ipynb', open: ['q3/orders.ipynb', 'notes.md'], unsaved: ['q3/orders.ipynb', 'notes.md'] })
  lab.shell.currentWidget = { context: b, activate: vi.fn() } // a file that is no notebook
  vi.advanceTimersByTime(600)
  expect(said(lab).at(-1)).toMatchObject({ notebook: null })
  lab.shell.currentWidget = null
  vi.advanceTimersByTime(3000)
  expect(lab.told).toHaveLength(3)
})

it('it waits for JupyterLab, which is there later than this script', () => {
  const lab = labPage([file('a.ipynb')])
  const { jupyterapp } = lab.page as unknown as Record<string, unknown>
  delete (lab.page as unknown as Record<string, unknown>).jupyterapp
  vi.advanceTimersByTime(2000)
  expect(lab.told).toEqual([])
  Object.assign(lab.page, { jupyterapp })
  vi.advanceTimersByTime(600)
  expect(lab.told).toHaveLength(1)
})

it('it saves what is not saved when the console asks, and says what still is not', async () => {
  const kept = file('b.ipynb', true, { save: () => Promise.reject(new Error('it was changed on the disk')) })
  const fixed = file('c.ipynb', true, { model: { dirty: true, readOnly: true }, save: vi.fn() })
  const others = file('d.ipynb', true, { contentsModel: { writable: false }, save: vi.fn() }) // as the disk has it
  const lab = labPage([file('a.ipynb', true), kept, fixed, others])
  lab.say({ toft: 'console', save: 7 })
  await vi.advanceTimersByTimeAsync(0)
  expect(said(lab).at(-1)).toEqual({ toft: 'lab', saved: 7, left: ['b.ipynb', 'c.ipynb', 'd.ipynb'] })
  expect(fixed.save).not.toHaveBeenCalled()
  expect(others.save).not.toHaveBeenCalled()
})

describe('a notebook that the console names', () => {
  const withCommands = (open: Document[], execute = vi.fn(() => Promise.resolve())) => {
    const lab = labPage(open)
    let there: () => void = () => undefined
    Object.assign((lab.page as unknown as { jupyterapp: object }).jupyterapp, { restored: new Promise<void>((ok) => { there = ok }), commands: { execute } })
    return { ...lab, execute, there: async () => { there(); await vi.advanceTimersByTimeAsync(0) } }
  }
  it('is opened once JupyterLab is all there, and it says so', async () => {
    const lab = withCommands([])
    lab.say({ toft: 'console', open: 'orders.ipynb' })
    await vi.advanceTimersByTimeAsync(0)
    expect(lab.execute).not.toHaveBeenCalled()
    await lab.there()
    expect(lab.execute.mock.calls).toEqual([['docmanager:open', { path: 'orders.ipynb' }]])
    expect(said(lab)).toEqual([{ toft: 'lab', opened: 'orders.ipynb' }])
  })
  it('that it can’t open is said', async () => {
    const lab = withCommands([], vi.fn(() => Promise.reject(new Error('gone'))))
    lab.say({ toft: 'console', open: 'orders.ipynb' })
    await lab.there()
    expect(said(lab)).toEqual([{ toft: 'lab', notOpened: 'orders.ipynb' }])
  })
  it('is closed with its kernel when it was taken back, but not with something written in it', async () => {
    const shutdown = vi.fn(() => Promise.resolve())
    const [mine, other] = [file('orders.ipynb', true), file('b.ipynb')]
    for (const one of [mine, other]) Object.assign(one, { sessionContext: { shutdown } })
    const lab = labPage([mine, other])
    const widgets = [mine, other].map((context) => ({ context, close: vi.fn() }))
    lab.shell.widgets = () => widgets[Symbol.iterator]() as never
    lab.say({ toft: 'console', close: 'orders.ipynb' })
    await vi.advanceTimersByTimeAsync(0)
    expect([shutdown, ...widgets.map((one) => one.close)].map((one) => one.mock.calls.length)).toEqual([0, 0, 0])
    mine.model.dirty = false
    lab.say({ toft: 'console', close: 'orders.ipynb' })
    await vi.advanceTimersByTimeAsync(0)
    expect([shutdown, ...widgets.map((one) => one.close)].map((one) => one.mock.calls.length)).toEqual([1, 1, 0])
  })
  it('has nothing that is not saved while it is still read, though JupyterLab counts it as changed', async () => {
    const mine = Object.assign(file('orders.ipynb', true, { isReady: false }), { sessionContext: { shutdown: () => Promise.resolve() } })
    const lab = labPage([mine])
    vi.advanceTimersByTime(500)
    expect(said(lab).at(-1)).toMatchObject({ open: ['orders.ipynb'], unsaved: [] })
    const its = { context: mine, close: vi.fn() }
    lab.shell.widgets = () => [its][Symbol.iterator]() as never
    lab.say({ toft: 'console', close: 'orders.ipynb' })
    await vi.advanceTimersByTimeAsync(0)
    expect(its.close).toHaveBeenCalledOnce()
  })
  it('shows in front without the keyboard: what had it before is behind it', () => {
    const lab = labPage([file('a.ipynb')])
    const [behind, front] = [{ context: file('a.ipynb'), isVisible: false }, { context: file('orders.ipynb'), isVisible: true }]
    Object.assign(lab.shell, { currentWidget: behind, widgets: () => [behind, front][Symbol.iterator]() })
    vi.advanceTimersByTime(500)
    expect(said(lab).at(-1)).toMatchObject({ notebook: 'orders.ipynb' })
  })
})

it('it goes to the notebook in front when the console gives it the keyboard, unless something has it', () => {
  const lab = labPage([file('a.ipynb')])
  const { activate } = lab.shell.currentWidget as { activate: ReturnType<typeof vi.fn> }
  lab.say({ toft: 'console', focus: true })
  expect(activate).toHaveBeenCalledTimes(1)
  lab.document.activeElement = { a: 'cell' }
  lab.say({ toft: 'console', focus: true })
  expect(activate).toHaveBeenCalledTimes(1)
})

it('the notebook in front is the one that shows, before the reader was in there', async () => {
  const lab = labPage([file('behind.ipynb'), file('shown.ipynb')])
  const shown = { context: lab.open[1], isVisible: true, activate: vi.fn() }
  Object.assign(lab.shell, { currentWidget: null, widgets: () => [{ context: lab.open[0], isVisible: false }, shown][Symbol.iterator]() })
  await vi.advanceTimersByTimeAsync(600)
  expect(said(lab)).toEqual([{ toft: 'lab', notebook: 'shown.ipynb', open: ['behind.ipynb', 'shown.ipynb'], unsaved: [] }])
  lab.say({ toft: 'console', focus: true })
  expect(shown.activate).toHaveBeenCalledTimes(1)
})

it('it gives the keyboard back to what had it: a cell that was being written goes on, and no letter is a command', () => {
  const lab = labPage([file('a.ipynb')])
  const { activate } = lab.shell.currentWidget as { activate: ReturnType<typeof vi.fn> }
  const [cell, dialog] = [new Thing(), new Thing()]
  const comesBack = () => { lab.document.activeElement = lab.document.body; lab.say({ toft: 'console', focus: true }) }
  lab.heard.focusout?.({ target: cell, relatedTarget: null }) // the page has it now
  comesBack()
  expect([cell.took, activate.mock.calls.length]).toEqual([1, 0])
  lab.heard.focusout?.({ target: dialog, relatedTarget: cell }) // it only went on in there
  comesBack()
  expect([cell.took, dialog.took]).toEqual([2, 0])
  cell.isConnected = false // it was deleted meanwhile
  comesBack()
  expect([cell.took, activate.mock.calls.length]).toEqual([2, 1])
})

it('it takes the keyboard from nobody: what asks for it meanwhile has it once the reader comes', () => {
  const lab = labPage([file('a.ipynb')])
  const [cell, next] = [new Thing(), new Thing()]
  lab.document.focused = false // the reader writes in the console, or in another window
  cell.focus() // JupyterLab is there now, and goes to its first cell
  next.focus()
  expect([cell.took, next.took]).toEqual([0, 0])
  lab.document.focused = true
  lab.heard.focus?.({}) // by a click, or as the window comes back: the browser gives it to the first
  expect([cell.took, next.took]).toEqual([0, 1])
  expect(next.how).toEqual({ preventScroll: true }) // a click finds what it was on
  lab.heard.focus?.({})
  expect(next.took).toBe(1)
  cell.focus() // and here everything has it that asks
  expect(cell.took).toBe(1)
})

it('a click brings the keyboard: an editor asks for it itself, instead of the browser', async () => {
  const lab = labPage([file('a.ipynb')])
  const [cell, next] = [new Thing(), new Thing()]
  lab.document.focused = false
  lab.heard.mousedown?.({})
  cell.focus()
  expect(cell.took).toBe(1)
  await vi.advanceTimersByTimeAsync(1)
  next.focus() // the click is over
  expect(next.took).toBe(0)
})

it('it hears nobody but the console', async () => {
  const lab = labPage([file('a.ipynb', true)])
  lab.say({ toft: 'console', save: 1 }, {}) // another window
  lab.say({ toft: 'console', save: 2 }, undefined, 'http://127.0.0.1:8702') // another level's
  lab.say(null)
  lab.say('save')
  await vi.advanceTimersByTimeAsync(100)
  expect(lab.open[0]?.model.dirty).toBe(true)
  expect(lab.told).toEqual([])
})

it('a tab opened without an address, which a frame of the console can’t have, opens with it', () => {
  const lab = labPage()
  const tab = lab.page.open() as Window
  tab.opener = null
  expect(lab.opened).not.toHaveBeenCalled()
  tab.location.href = '/files/a.html'
  expect(lab.opened).toHaveBeenCalledWith('http://127.0.0.1:8701/files/a.html', '_blank', 'noopener')
  const ways: ((tab: Window) => void)[] = [
    (one) => { one.location.assign('/files/b.html') },
    (one) => { one.location.replace('/files/b.html') },
    (one) => { Object.assign(one, { location: '/files/b.html' }) },
  ]
  for (const way of ways) {
    lab.opened.mockClear()
    way(lab.page.open() as Window)
    expect(lab.opened).toHaveBeenCalledWith('http://127.0.0.1:8701/files/b.html', '_blank', 'noopener')
  }
  lab.page.open('/lab/tree/b.ipynb', '_blank')
  expect(lab.opened).toHaveBeenLastCalledWith('/lab/tree/b.ipynb', '_blank')
})

describe('its theme, which goes with the look of the console until its owner picks one', () => {
  const THEMES = '@jupyterlab/apputils-extension:themes', ALL = 'http://127.0.0.1:8701/lab/api/settings', ITS = `${ALL}/${THEMES}`
  const [LIGHT, DARK, HIGH] = ['JupyterLab Light', 'JupyterLab Dark', 'JupyterLab Dark High Contrast'] as const
  type Settings = Record<string, unknown>
  interface Its { id: string; raw: string; settings: Settings; schema: { properties: Record<string, { default: unknown }> } }
  const other = { id: 'a:b', raw: '{}', settings: {}, schema: { properties: { theme: { default: 'x' } } } }
  const of = (settings: Settings): Its => ({ id: THEMES, raw: raw(settings), settings, schema: { properties: {
    theme: { default: LIGHT }, 'adaptive-theme': { default: false }, 'preferred-light-theme': { default: LIGHT }, 'preferred-dark-theme': { default: DARK },
  } } })
  // as JupyterLab 4.7 writes them: with its schema's words over each
  const raw = (settings: Settings) => `{\n    // Theme\n    // ${THEMES}\n${Object.entries(settings).map(([name, value]) => `\n    // Its "theme"\n    // What it is\n    "${name}": ${JSON.stringify(value)}`).join(',\n')}\n}`
  const put = (settings: Settings, to = ITS) => new Request(to, { method: 'PUT', body: JSON.stringify({ raw: raw(settings) }) })
  const read = (text: string) => JSON.parse(text.replace(/^\s*\/\/.*$/gm, '')) as Settings
  /** JupyterLab 4.7 as far as its theme goes, over a server that keeps what its owner picked (`owner`): it reads what
   * is set from its text, and has of each default what it was told of it first, as long as its page is there. */
  async function jupyter(owner: Settings = {}, { alone = false, isDark = false, starts = true } = {}) {
    const turned: (() => void)[] = [], written: Settings[] = []
    const looks = { matches: isDark, addEventListener: (type: string, run: () => void) => { if (type === 'change') turned.push(run) } }
    let kept = owner, slow = Promise.resolve(), its: Settings = {}, first: Settings | undefined, styles = 0
    const server = vi.fn(async (asked: Request) => {
      if (asked.method === 'GET') return Response.json(asked.url.includes('themes') ? of(kept) : { settings: [other, of(kept), other] })
      const { raw: text } = await asked.json() as { raw: string }
      kept = read(text)
      written.push(kept)
      return new Response(null, { status: 204 })
    })
    const lab = labPage([], { alone, more: () => ({ fetch: server, matchMedia: (query: string) => (query === '(prefers-color-scheme: dark)' ? looks : null) }) })
    const shown = () => lab.document.body.dataset.jpThemeName
    const ask = async (asked: Request) => (await lab.page.fetch(asked)).json() as Promise<Its>
    const load = ({ raw: text, schema }: Its) => {
      its = read(text)
      first ??= Object.fromEntries(Object.entries(schema.properties).map(([name, one]) => [name, one.default]))
      const { theme } = { ...first, ...its }
      const shows = () => { lab.document.body.dataset.jpThemeName = theme as string } // once its styles are there
      if (styles) setTimeout(shows, styles)
      else shows()
    }
    async function save(all: Settings): Promise<void> {
      its = all
      const asked = put(all)
      await slow
      await lab.page.fetch(asked)
      load(await ask(new Request(ITS)))
    }
    const set = (some: Settings) => save({ ...its, ...some })
    const execute = vi.fn((name: string, { theme }: { theme: string }) => {
      if (name !== 'apputils:change-theme' || theme === shown()) return Promise.resolve()
      return set(its['adaptive-theme'] ? { 'adaptive-theme': false } : { theme })
    })
    const onItsPage = (some: Settings) => save({ ...first, ...its, ...some }) // which writes each of them
    const settings = { fetch: (id: string) => ask(new Request(`${ALL}/${id}`)) }
    const app = { shell: lab.shell, restored: Promise.resolve(), commands: { execute }, serviceManager: { settings } }
    Object.assign(lab.page, { jupyterapp: undefined })
    const start = async () => {
      const list = await ask(new Request(`${ALL}?1767`)) as unknown as { settings: Its[] }
      load(list.settings.find(({ id }) => id === THEMES) as Its)
      Object.assign(lab.page, { jupyterapp: app })
      await vi.advanceTimersByTimeAsync(5000)
    }
    if (starts) await start()
    const turn = (to: 'dark' | 'light') => { looks.matches = to === 'dark'; for (const run of turned) run() }
    const quiet = () => vi.advanceTimersByTimeAsync(5000)
    return { ...lab, shown, written, server, set, save, onItsPage, execute, start, turn, quiet, pick: (theme: string) => execute('apputils:change-theme', { theme }), loadsFor: (ms: number) => { styles = ms }, slowly: (ms: number) => { slow = new Promise((done) => { setTimeout(done, ms) }) } }
  }

  it.each([['in the console', false], ['in a tab of its own', true]])('%s it is the one of the look from its first moment and after each turn, and none is written: nobody picked it', async (_, alone) => {
    const lab = await jupyter({ 'theme-scrollbars': true }, { alone, isDark: true })
    expect([lab.shown(), lab.execute.mock.calls.length]).toEqual([DARK, 0])
    for (const [look, theme] of [['light', LIGHT], ['dark', DARK], ['light', LIGHT]] as const) {
      lab.turn(look)
      await lab.quiet()
      expect([look, lab.shown()]).toEqual([look, theme])
    }
    expect(lab.written).toEqual([])
  })
  it('it is what JupyterLab is told of a theme that nobody set, and nothing else of its settings is another', async () => {
    const lab = await jupyter({ 'theme-scrollbars': true }, { isDark: true })
    const told = { 'theme-scrollbars': true, theme: DARK }
    const expected = { ...of(told), raw: JSON.stringify(told, null, 4) }
    expected.schema.properties.theme = { default: DARK } // so its settings page finds nothing that was changed
    const read = async (address: string) => (await lab.page.fetch(new Request(address))).json() as Promise<unknown>
    expect(await read(`${ALL}?1767`)).toEqual({ settings: [other, expected, other] })
    for (const address of [ITS, `${ITS}?1767`, ITS.replace(':themes', '%3Athemes')]) expect(await read(address)).toEqual(expected)
  })
  it('it is the one that its owner prefers for that look', async () => {
    const lab = await jupyter({ 'preferred-dark-theme': HIGH })
    lab.turn('dark')
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([HIGH, []])
  })
  it.each([
    ['long after a turn', 5000, 0], ['right after a turn', 30, 0], ['at once', 0, 0], ['while JupyterLab still comes to the turn', 100, 400],
  ])('one that is picked %s is written whole at the first try, and no look changes it again', async (_, ms, slow) => {
    for (const [look, picked] of [['dark', LIGHT], ['dark', HIGH], ['light', HIGH]] as const) {
      const lab = await jupyter({}, { isDark: look === 'light' })
      if (slow) lab.slowly(slow)
      lab.turn(look)
      await vi.advanceTimersByTimeAsync(ms)
      void lab.pick(picked)
      await lab.quiet()
      const none = picked === LIGHT && slow // it still shows: picking that one is nothing to JupyterLab
      expect([lab.shown(), lab.written]).toEqual(none ? [DARK, []] : [picked, [{ theme: picked }]])
      if (none) continue
      for (const to of ['light', 'dark'] as const) { lab.turn(to); await lab.quiet() }
      expect([lab.shown(), lab.written.length]).toEqual([picked, 1])
    }
  })
  it.each([
    [{ theme: LIGHT }, LIGHT], [{ theme: HIGH, 'preferred-dark-theme': DARK, 'adaptive-theme': false }, HIGH],
    [{ 'adaptive-theme': true }, LIGHT], // JupyterLab goes with the look by itself then
  ])('its settings are its owner’s once one is picked there: %j', async (owner, theme) => {
    const lab = await jupyter(owner, { isDark: true })
    lab.turn('light')
    lab.turn('dark')
    await lab.quiet()
    expect([lab.shown(), lab.written, lab.execute.mock.calls.length]).toEqual([theme, [], 0])
    expect(await (await lab.page.fetch(new Request(ITS))).json()).toEqual(of(owner))
  })
  it('one that is picked on its settings page is written with all that is on it, and what is changed there beside the theme is written without', async () => {
    const lab = await jupyter({}, { isDark: true })
    await lab.onItsPage({ 'theme-scrollbars': true })
    const all = { 'adaptive-theme': false, 'preferred-light-theme': LIGHT, 'preferred-dark-theme': DARK, 'theme-scrollbars': true }
    expect(lab.written).toEqual([all])
    lab.turn('light')
    await lab.quiet()
    expect([lab.shown(), lab.written.length]).toEqual([LIGHT, 1])
    await lab.onItsPage({ theme: DARK })
    expect([lab.shown(), lab.written.at(-1)]).toEqual([DARK, { ...all, theme: DARK }])
    await lab.save({ 'theme-scrollbars': true }) // its "Restore to Defaults" takes them out
    expect([lab.shown(), lab.written.at(-1)]).toEqual([LIGHT, { 'theme-scrollbars': true }])
  })
  it.each([['before', 5000, 0], ['during', 100, 400]])('the size of its letters, changed %s a turn is done, is written without a theme', async (_, ms, slow) => {
    const lab = await jupyter({}, { isDark: true })
    if (slow) lab.slowly(slow)
    lab.turn('light')
    await vi.advanceTimersByTimeAsync(ms)
    const overrides = { 'code-font-size': '15px' }
    void lab.set({ overrides })
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([LIGHT, [{ overrides }]])
  })
  it('it is the one of the look too when that turns back while JupyterLab loads the other one’s styles, and shows the old one still', async () => {
    const lab = await jupyter({}, { isDark: true })
    lab.loadsFor(300)
    lab.turn('light')
    await vi.advanceTimersByTimeAsync(100)
    lab.turn('dark')
    await vi.advanceTimersByTimeAsync(300)
    expect(lab.shown()).toBe(LIGHT)
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([DARK, []])
  })
  it('one that JupyterLab still comes to as the look is turned back, and another part of it reads that, is no pick', async () => {
    const lab = await jupyter({}, { isDark: false })
    lab.slowly(400)
    lab.turn('dark')
    await vi.advanceTimersByTimeAsync(100)
    lab.turn('light')
    await lab.page.fetch(new Request(ALL))
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([LIGHT, []])
  })
  it('a text of its owner’s own that is no plain JSON is written as it is', async () => {
    const lab = await jupyter({}, { isDark: true })
    const text = `{'theme': '${DARK}',}`
    const asked = new Request(ITS, { method: 'PUT', body: JSON.stringify({ raw: text }) })
    lab.server.mockImplementationOnce((sent) => sent.json().then((said) => Response.json(said)))
    expect(await (await lab.page.fetch(asked)).json()).toEqual({ raw: text })
  })
  it('it is the one of the look too when that changed before JupyterLab was there, twice at once, or while JupyterLab was at it', async () => {
    const lab = await jupyter({}, { starts: false })
    lab.turn('dark')
    await lab.start()
    lab.turn('light')
    await lab.quiet()
    expect(lab.shown()).toBe(LIGHT)
    lab.slowly(200)
    lab.turn('dark')
    await vi.advanceTimersByTimeAsync(100)
    lab.turn('light') // which shows still: JupyterLab comes to the dark one after it
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([LIGHT, []])
  })
  it('a turn that JupyterLab can’t follow takes nobody’s pick with it, and is not tried for ever', async () => {
    const lab = await jupyter()
    lab.execute.mockImplementationOnce(() => Promise.reject(new Error('no such theme')))
    lab.turn('dark')
    await lab.quiet()
    void lab.pick(HIGH)
    await lab.quiet()
    expect([lab.shown(), lab.written]).toEqual([HIGH, [{ theme: HIGH }]])
    const never = await jupyter()
    never.execute.mockImplementation(() => Promise.resolve())
    never.turn('dark')
    await vi.advanceTimersByTimeAsync(60_000)
    expect(never.execute.mock.calls.length).toBeLessThan(6)
  })
  it.each([
    ['a setting of another part', put({ theme: LIGHT }, `${ALL}/@jupyterlab/terminal-extension:plugin`)], ['the size of its letters', put({ overrides: { 'code-font-size': '15px' } })],
    ['a theme', put({ theme: DARK })], ['the settings of another part', new Request(`${ALL}/a:b`)], ['a file', new Request('http://127.0.0.1:8701/api/contents/a.ipynb')], ['an address alone', ITS],
  ])('what else is asked goes out and comes back as it is: %s', async (_, asked) => {
    const answer = new Response('{"settings": []}')
    const fetch = vi.fn(() => Promise.resolve(answer))
    const lab = labPage([], { more: () => ({ fetch }) })
    expect(await lab.page.fetch(asked)).toBe(answer)
    expect(fetch.mock.calls).toEqual([[asked]])
    if (typeof asked !== 'string') expect(asked.bodyUsed).toBe(false)
  })
  it.each([
    'no json', '[]', 'null', '{}', '{"settings": 7}', '{"settings": [7, {"id": 1}]}', `{"settings": [{"id": "${THEMES}"}]}`, `{"id": "${THEMES}", "schema": {}, "settings": {}}`,
    `{"settings": [{"id": "${THEMES}", "schema": {"properties": {}}, "settings": null}]}`,
  ])('settings that are not the known ones come as they are: %s', async (text) => {
    for (const status of [200, 404]) {
      const lab = labPage([], { more: () => ({ fetch: () => Promise.resolve(new Response(text, { status })) }) })
      const said = await lab.page.fetch(new Request(ALL))
      expect([said.status, await said.text()]).toEqual([status, text])
    }
  })
})
