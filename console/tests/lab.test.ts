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
function labPage(open: Document[] = [], { alone = false } = {}) {
  const heard: Record<string, Heard> = {}
  const told: [message: unknown, to: string][] = []
  const opened = vi.fn(() => null)
  const sent = vi.fn((asked: Request | string) => Promise.resolve(new Response(typeof asked === 'string' ? asked : asked.url)))
  const turning: (() => void)[] = []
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
    matchMedia: (query: string) => ({ addEventListener: (type: string, run: () => void) => { if (`${type} ${query}` === 'change (prefers-color-scheme: dark)') turning.push(run) } }),
    addEventListener: (type: string, run: Heard, capture?: boolean) => { heard[type] = run; if (type === 'keydown') expect(capture).toBe(true) },
    HTMLElement: Thing,
  }
  page.top = alone ? page : around
  const document = { currentScript: { dataset: { console: CONSOLE } }, body: {}, activeElement: null as unknown, focused: true, hasFocus: () => document.focused }
  document.activeElement = document.body
  now = document
  new Function('window', 'document', script)(page, document)
  const press = (code: string, key: string, more = {}) => {
    const event = { code, key, preventDefault: vi.fn(), stopImmediatePropagation: vi.fn(), ...more }
    heard.keydown?.(event)
    return event.preventDefault.mock.calls.length === 1 && event.stopImmediatePropagation.mock.calls.length === 1
  }
  const say = (data: unknown, from: unknown = around, origin = CONSOLE) => heard.message?.({ data, source: from, origin })
  return { page: page as unknown as Window, shell, told, heard, press, say, opened, sent, turning, document, open }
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

describe('its theme, which goes with the look of the console', () => {
  const THEMES = 'http://127.0.0.1:8701/lab/api/settings/@jupyterlab/apputils-extension:themes'
  const write = (raw: string, to = THEMES) => new Request(to, { method: 'PUT', body: JSON.stringify({ raw }) })
  // as JupyterLab 4.7 writes one: with its schema's words over it
  const TURNED = '{\n    // Theme\n    // @jupyterlab/apputils-extension:themes\n\n    // Selected Theme\n    "theme": "JupyterLab Dark"\n}'
  it.each([['in the console', false], ['in a tab of its own', true]])('%s is not written into its owner’s settings as the look changes: nobody picked it', async (_, alone) => {
    const lab = labPage([], { alone })
    for (const turn of lab.turning) turn()
    const said = await lab.page.fetch(write(TURNED))
    expect([said.status, lab.sent.mock.calls.length]).toEqual([204, 0]) // what JupyterLab takes for written
    await lab.page.fetch(write(TURNED)) // the next is somebody's
    expect(lab.sent).toHaveBeenCalledOnce()
  })
  it('is not written either when it is said to be fetched with its signs covered, or beside what its owner did pick', async () => {
    const lab = labPage()
    lab.turning[0]?.()
    expect((await lab.page.fetch(write('{"overrides": {"code-font-size": "15px"}, "adaptive-theme": true, "theme": "JupyterLab Light"}', `${THEMES.replace(':themes', '%3Athemes')}?1767`))).status).toBe(204)
    expect(lab.sent).not.toHaveBeenCalled()
  })
  it.each([
    ['a theme that is picked, as no look changed', false, write(TURNED)],
    ['a theme that is picked just after: JupyterLab stops following then', true, write('{"adaptive-theme": false, "theme": "JupyterLab Dark"}')],
    ['the size of its letters', true, write('{"overrides": {"code-font-size": "15px"}}')],
    ['a setting of another part', true, write('{"theme": "x"}', 'http://127.0.0.1:8701/lab/api/settings/@jupyterlab/terminal-extension:plugin')],
    ['what it reads', true, new Request(THEMES)],
    ['an address alone', true, THEMES],
  ])('goes out as it is: %s', async (_, turns, asked) => {
    const lab = labPage()
    if (turns) for (const turn of lab.turning) turn()
    expect((await lab.page.fetch(asked)).status).toBe(200)
    expect(lab.sent).toHaveBeenCalledWith(asked)
    if (typeof asked !== 'string') expect(asked.bodyUsed).toBe(false)
  })
  it('is somebody’s again once JupyterLab had the time to come to it', async () => {
    const lab = labPage()
    lab.turning[0]?.()
    vi.advanceTimersByTime(11_000)
    await lab.page.fetch(write(TURNED))
    expect(lab.sent).toHaveBeenCalledOnce()
  })
})

it('in a tab of its own JupyterLab’s page is as it always is', () => {
  const lab = labPage([file('a.ipynb', true)], { alone: true })
  vi.advanceTimersByTime(3000)
  expect(lab.heard).toEqual({})
  expect(lab.page.open).toBe(lab.opened)
})
