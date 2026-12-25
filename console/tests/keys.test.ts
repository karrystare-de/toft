import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, nextTick } from 'vue'
import { onKey, openedBy, shownKeys, useTakenKey } from '../src/keys'
import { broken } from '../src/opened'

const offs: (() => void)[] = []
const on = (keys: string, run: () => void) => offs.push(onKey(keys, run))
const press = (init: KeyboardEventInit & { on?: Element }) => {
  const event = new KeyboardEvent('keydown', { bubbles: true, cancelable: true, ...init })
  ;(init.on ?? document.body).dispatchEvent(event)
  return event
}
afterEach(() => {
  while (offs.length) offs.pop()?.()
  document.body.replaceChildren()
})

describe('keys', () => {
  it('runs what the key is for, with its modifiers and no others', () => {
    const run = vi.fn()
    on('Alt+C', run)
    // a Mac types another letter with Alt: the key's place tells
    expect(press({ key: 'ç', code: 'KeyC', altKey: true }).defaultPrevented).toBe(true)
    press({ key: 'c', code: 'KeyC' })
    press({ key: 'c', code: 'KeyC', altKey: true, ctrlKey: true })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('gives the key to what was put on last, and back when it goes', () => {
    const page = vi.fn()
    const dialog = vi.fn()
    on('Escape', page)
    const off = onKey('Escape', dialog)
    press({ key: 'Escape', code: 'Escape' })
    off()
    press({ key: 'Escape', code: 'Escape' })
    expect([page.mock.calls.length, dialog.mock.calls.length]).toEqual([1, 1])
  })
  it('says which button a key presses as it does, and not a moment later', async () => {
    const button = document.body.appendChild(document.createElement('button'))
    const by: (Element | null)[] = []
    offs.push(onKey('Alt+R', () => by.push(openedBy()), { button: () => button }))
    press({ key: 'r', code: 'KeyR', altKey: true })
    await new Promise((later) => setTimeout(later))
    by.push(openedBy()) // a button that is pressed by hand by then opened what it opens itself
    expect(by).toEqual([button, null])
    button.focus()
    expect(openedBy()).toBe(button)
  })
  it('leaves a letter to the field it is typed in, but not a key with Alt or Ctrl', () => {
    const letter = vi.fn()
    const alt = vi.fn()
    on('F', letter)
    on('Alt+R', alt)
    const input = document.body.appendChild(document.createElement('input'))
    press({ key: 'f', code: 'KeyF', on: input })
    press({ key: 'r', code: 'KeyR', altKey: true, on: input })
    expect([letter.mock.calls.length, alt.mock.calls.length]).toEqual([0, 1])
    press({ key: 'f', code: 'KeyF' })
    expect(letter).toHaveBeenCalledTimes(1)
  })
  it('takes a key of the top row from a field too: nothing is typed with it', () => {
    const run = vi.fn()
    on('F6', run)
    press({ key: 'F6', code: 'F6', on: document.body.appendChild(document.createElement('textarea')) })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('leaves Enter to the button or link that has the focus, and a held key does nothing', () => {
    const run = vi.fn()
    on('Enter', run)
    const other = document.body.appendChild(document.createElement('button'))
    press({ key: 'Enter', code: 'Enter', on: other })
    press({ key: 'Enter', code: 'Enter', repeat: true })
    expect(run).not.toHaveBeenCalled()
    press({ key: 'Enter', code: 'Enter' })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('knows a key that the editor takes itself: nothing else in the view may have it', async () => {
    const said = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const ran = vi.fn()
    const app = createApp({
      setup() {
        useTakenKey(() => 'Ctrl+/', 'comments lines')
        return () => null
      },
    })
    app.mount(document.body.appendChild(document.createElement('div')))
    await nextTick()
    // the page does nothing for it, and leaves it to who has the focus
    expect([press({ key: '/', code: 'Slash', ctrlKey: true }).defaultPrevented, broken.value]).toEqual([false, null])
    on('Ctrl+/', ran)
    await nextTick()
    expect(String(broken.value)).toContain('Ctrl+/ is for two things in one view')
    app.unmount()
    broken.value = null
    said.mockRestore()
  })
  it('shows keys as they are on the keyboard', () => {
    expect(shownKeys('Alt+ArrowLeft')).toEqual(['Alt', '←'])
    expect(shownKeys('Ctrl+Shift+Space')).toEqual(['Ctrl', 'Shift', 'Space'])
    expect(shownKeys('Escape')).toEqual(['Esc'])
  })
  it('knows a field in a tree of its own, and leaves it what it did itself', () => {
    const [letter, escape] = [vi.fn(), vi.fn()]
    on('F', letter)
    on('Escape', escape)
    const host = document.body.appendChild(document.createElement('div'))
    const field = host.attachShadow({ mode: 'open' }).appendChild(document.createElement('textarea'))
    expect(press({ key: 'f', code: 'KeyF', on: field, composed: true }).defaultPrevented).toBe(false)
    field.addEventListener('keydown', (event) => event.preventDefault(), { once: true }) // its search closes
    press({ key: 'Escape', code: 'Escape', on: field, composed: true })
    expect([letter.mock.calls.length, escape.mock.calls.length]).toEqual([0, 0])
    press({ key: 'Escape', code: 'Escape', on: field, composed: true })
    expect(escape).toHaveBeenCalledTimes(1)
  })
})
