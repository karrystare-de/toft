// The script that the console's server puts into JupyterLab's page (public/lab.js): which keys it
// hands over and which it leaves, what it says of the notebooks, and to whom.
import { beforeEach, expect, it, vi } from 'vitest'
import script from '../public/lab.js?raw'

const CONSOLE = 'http://127.0.0.1:8700'
type Heard = (event: Record<string, unknown>) => void
interface Document { path: string; model: { dirty: boolean; readOnly?: boolean }; save: () => Promise<void> }
const file = (path: string, dirty = false, more: Partial<Document> = {}): Document => {
  const one: Document = { path, model: { dirty }, save: () => { one.model.dirty = false; return Promise.resolve() }, ...more }
  return one
}

/** JupyterLab's page with `open` documents, the first in front; `alone` in a tab of its own. */
function labPage(open: Document[] = [], { alone = false } = {}) {
  const heard: Record<string, Heard> = {}
  const told: [message: unknown, to: string][] = []
  const opened = vi.fn(() => null)
  const around = { postMessage: (message: unknown, to: string) => { told.push([message, to]) } }
  const shell = {
    currentWidget: open[0] ? { context: open[0], activate: vi.fn() } : null,
    widgets: () => [...open.map((context) => ({ context })), { title: 'Launcher' }][Symbol.iterator](),
  }
  const page: Record<string, unknown> = {
    location: { href: 'http://127.0.0.1:8701/lab/tree/a.ipynb' },
    jupyterapp: { shell },
    open: opened,
    addEventListener: (type: string, run: Heard, capture?: boolean) => { heard[type] = run; if (type === 'keydown') expect(capture).toBe(true) },
  }
  page.top = alone ? page : around
  const document = { currentScript: { dataset: { console: CONSOLE } }, body: {}, activeElement: null as unknown }
  document.activeElement = document.body
  new Function('window', 'document', script)(page, document)
  const press = (code: string, key: string, more = {}) => {
    const event = { code, key, preventDefault: vi.fn(), stopImmediatePropagation: vi.fn(), ...more }
    heard.keydown?.(event)
    return event.preventDefault.mock.calls.length === 1 && event.stopImmediatePropagation.mock.calls.length === 1
  }
  const say = (data: unknown, from: unknown = around, origin = CONSOLE) => heard.message?.({ data, source: from, origin })
  return { page: page as unknown as Window, shell, told, heard, press, say, opened, document, open }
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
])('it hands %s over, before JupyterLab has it', (keys, code, key, held) => {
  const lab = labPage()
  expect(lab.press(code, key, held)).toBe(true)
  expect(lab.told).toEqual([[{ toft: 'lab', keys }, CONSOLE]])
})

it.each([
  ['a letter', 'KeyK', 'k', {}],
  ['Alt+0, which only the console’s page has', 'Digit0', '0', { altKey: true }],
  ['AltGr and E, which types €', 'KeyE', '€', { altKey: true, ctrlKey: true }],
  ['Alt with the number pad, which types a sign', 'Numpad1', '1', { altKey: true }],
  ['Shift+Alt+1', 'Digit1', '1', { altKey: true, shiftKey: true }],
  ['Ctrl+Shift+K', 'KeyK', 'k', { ctrlKey: true, shiftKey: true }],
  ['Ctrl+Enter', 'Enter', 'Enter', { ctrlKey: true }],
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

it('it says which notebook is in front and what is not saved, and says it again only when that changes', () => {
  const [a, b] = [file('q3/orders.ipynb'), file('notes.md', true)]
  const lab = labPage([a, b, b]) // one of them in two of its tabs
  vi.advanceTimersByTime(3000)
  expect(said(lab)).toEqual([{ toft: 'lab', notebook: 'q3/orders.ipynb', unsaved: ['notes.md'] }])
  a.model.dirty = true
  vi.advanceTimersByTime(600)
  expect(said(lab).at(-1)).toEqual({ toft: 'lab', notebook: 'q3/orders.ipynb', unsaved: ['q3/orders.ipynb', 'notes.md'] })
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
  const lab = labPage([file('a.ipynb', true), kept, fixed])
  lab.say({ toft: 'console', save: 7 })
  await vi.advanceTimersByTimeAsync(0)
  expect(said(lab).at(-1)).toEqual({ toft: 'lab', saved: 7, left: ['b.ipynb', 'c.ipynb'] })
  expect(fixed.save).not.toHaveBeenCalled()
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

it('it gives the keyboard back to what had it: a cell that was being written goes on, and no letter is a command', () => {
  const lab = labPage([file('a.ipynb')])
  const { activate } = lab.shell.currentWidget as { activate: ReturnType<typeof vi.fn> }
  const [cell, dialog] = [{ isConnected: true, focus: vi.fn() }, { isConnected: true, focus: vi.fn() }]
  lab.heard.focusout?.({ target: cell, relatedTarget: null }) // the page has it now
  lab.say({ toft: 'console', focus: true })
  expect([cell.focus.mock.calls.length, activate.mock.calls.length]).toEqual([1, 0])
  lab.heard.focusout?.({ target: dialog, relatedTarget: cell }) // it only went on in there
  lab.say({ toft: 'console', focus: true })
  expect([cell.focus.mock.calls.length, dialog.focus.mock.calls.length]).toEqual([2, 0])
  cell.isConnected = false // it was deleted meanwhile
  lab.say({ toft: 'console', focus: true })
  expect([cell.focus.mock.calls.length, activate.mock.calls.length]).toEqual([2, 1])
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
  lab.page.open('/lab/tree/b.ipynb', '_blank')
  expect(lab.opened).toHaveBeenLastCalledWith('/lab/tree/b.ipynb', '_blank')
})

it('in a tab of its own JupyterLab’s page is as it always is', () => {
  const lab = labPage([file('a.ipynb', true)], { alone: true })
  vi.advanceTimersByTime(3000)
  expect(lab.heard).toEqual({})
  expect(lab.page.open).toBe(lab.opened)
})
