import { afterEach, describe, expect, it, vi } from 'vitest'
import { onKey, shownKeys } from '../src/keys'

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
  it('shows keys as they are on the keyboard', () => {
    expect(shownKeys('Alt+ArrowLeft')).toEqual(['Alt', '←'])
    expect(shownKeys('Ctrl+Shift+Space')).toEqual(['Ctrl', 'Shift', 'Space'])
    expect(shownKeys('Escape')).toEqual(['Esc'])
  })
})
