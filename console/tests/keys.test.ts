import { afterEach, describe, expect, it, vi } from 'vitest'
import { createApp, defineComponent, h, nextTick, reactive } from 'vue'
import type { Act } from '../src/acts'
import KeyButton from '../src/components/KeyButton.vue'
import { focusedNow, keysNow, onKey, openedBy, shownKeys, useKey, useOwnKeys, usePartKeys } from '../src/keys'
import { meant } from '../src/letters'
import { broken } from '../src/opened'

const offs: (() => void)[] = []
const on = (act: Act, run: () => void, more: Parameters<typeof onKey>[2] = {}) => offs.push(onKey(act, run, more))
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
    on('copyLink', run)
    // a Mac types another letter with Alt: the key's place tells
    expect(press({ key: 'ç', code: 'KeyC', altKey: true }).defaultPrevented).toBe(true)
    press({ key: 'c', code: 'KeyC' })
    press({ key: 'c', code: 'KeyC', altKey: true, ctrlKey: true })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('gives the key to what was put on last, and back when it goes', () => {
    const page = vi.fn()
    const dialog = vi.fn()
    on('cancel', page)
    const off = onKey('cancel', dialog)
    press({ key: 'Escape', code: 'Escape' })
    off()
    press({ key: 'Escape', code: 'Escape' })
    expect([page.mock.calls.length, dialog.mock.calls.length]).toEqual([1, 1])
  })
  it('says which button a key presses as it does, and not a moment later', async () => {
    const button = document.body.appendChild(document.createElement('button'))
    const by: (Element | null)[] = []
    offs.push(onKey('run', () => by.push(openedBy()), { button: () => button }))
    press({ key: 'r', code: 'KeyR', altKey: true })
    await new Promise((later) => setTimeout(later))
    by.push(openedBy()) // a button that is pressed by hand by then opened what it opens itself
    expect(by).toEqual([button, null])
    button.focus()
    expect(openedBy()).toBe(button)
  })
  it('says why its button cannot be pressed now, and leaves the key to who can take it', () => {
    const [run, shell] = [vi.fn(), vi.fn()]
    const refuse = vi.fn(() => true)
    on('keepVersion', run, { enabled: () => false, refuse, view: { above: 2 } })
    expect(press({ key: 's', code: 'KeyS', ctrlKey: true }).defaultPrevented).toBe(true)
    expect([run.mock.calls.length, refuse.mock.calls.length]).toEqual([0, 1])
    on('keepVersion', shell)
    press({ key: 's', code: 'KeyS', ctrlKey: true })
    expect([shell.mock.calls.length, refuse.mock.calls.length]).toEqual([1, 1])
  })
  it('says nothing of a Del that is meant for what is typed', () => {
    const refuse = vi.fn(() => true)
    on('remove', vi.fn(), { enabled: () => false, refuse })
    const field = document.body.appendChild(document.createElement('input'))
    field.focus()
    expect(press({ key: 'Delete', code: 'Delete', on: field }).defaultPrevented).toBe(false)
    expect(refuse).not.toHaveBeenCalled()
  })
  it('says nothing of a letter of a word that is typed, nor of a button under an open box', () => {
    const refuse = vi.fn(() => true)
    on('follow', vi.fn(), { enabled: () => false, refuse, view: { above: 0 } })
    const field = document.body.appendChild(document.createElement('input'))
    field.focus()
    expect(press({ key: 'f', code: 'KeyF', on: field }).defaultPrevented).toBe(false)
    field.remove() // as a form that closes while its reader types on
    press({ key: 'f', code: 'KeyF' })
    expect(refuse).not.toHaveBeenCalled()
    meant()
    const box = createApp({ setup: () => { useOwnKeys(true); return () => h('p') } })
    box.mount(document.body.appendChild(document.createElement('div')))
    press({ key: 'f', code: 'KeyF' })
    expect(refuse).not.toHaveBeenCalled()
    box.unmount()
    meant()
    press({ key: 'f', code: 'KeyF' })
    expect(refuse).toHaveBeenCalledTimes(1)
  })
  it('leaves Back and Forward to the browser where toft has no page to go to', () => {
    const refuse = vi.fn(() => true)
    for (const act of ['back', 'forward'] as const) on(act, vi.fn(), { enabled: () => false, refuse })
    for (const key of ['ArrowLeft', 'ArrowRight']) expect(press({ key, code: key, altKey: true }).defaultPrevented).toBe(false)
    expect(refuse).not.toHaveBeenCalled()
  })
  it('shows the reason beside the button for a moment, until it can be pressed', async () => {
    vi.useFakeTimers()
    const now = reactive({ why: 'It needs a name' as string | null })
    const yes = vi.fn()
    const place = document.body.appendChild(document.createElement('div'))
    const app = createApp(() => h(KeyButton, { act: 'keepVersion', unavailable: now.why, onPress: yes }, () => 'Save'))
    app.mount(place)
    const seen = () => [place.querySelector('button')?.classList.contains('told'), place.querySelector('[role=alert]')?.textContent.trim()]
    const pressIt = async () => { press({ key: 's', code: 'KeyS', ctrlKey: true }); await nextTick() }
    expect(seen()).toEqual([false, undefined])
    const inSight = vi.fn()
    Object.assign(place.querySelector('button') ?? {}, { scrollIntoView: inSight })
    await pressIt()
    expect(seen()).toEqual([true, 'It needs a name'])
    expect(inSight).toHaveBeenCalledWith({ block: 'nearest' }) // it may be far down the page
    vi.advanceTimersByTime(5000)
    await nextTick()
    expect(seen()).toEqual([false, undefined])
    await pressIt()
    now.why = null
    await nextTick()
    expect([...seen(), yes.mock.calls.length]).toEqual([false, undefined, 0])
    await pressIt()
    expect(yes).toHaveBeenCalledTimes(1)
    app.unmount()
    vi.useRealTimers()
  })
  it('leaves a letter to the field it is typed in, but not a key with Alt or Ctrl', () => {
    const letter = vi.fn()
    const alt = vi.fn()
    on('follow', letter)
    on('run', alt)
    const input = document.body.appendChild(document.createElement('input'))
    press({ key: 'f', code: 'KeyF', on: input })
    press({ key: 'r', code: 'KeyR', altKey: true, on: input })
    expect([letter.mock.calls.length, alt.mock.calls.length]).toEqual([0, 1])
    press({ key: 'f', code: 'KeyF' })
    expect(letter).toHaveBeenCalledTimes(1)
  })
  it('takes a key of the top row from a field too: nothing is typed with it', () => {
    const run = vi.fn()
    on('rowsAndBack', run)
    press({ key: 'F6', code: 'F6', on: document.body.appendChild(document.createElement('textarea')) })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('leaves Enter to the button or link that has the focus, and a held key does nothing', () => {
    const run = vi.fn()
    on('confirm', run)
    const other = document.body.appendChild(document.createElement('button'))
    press({ key: 'Enter', code: 'Enter', on: other })
    press({ key: 'Enter', code: 'Enter', repeat: true })
    expect(run).not.toHaveBeenCalled()
    press({ key: 'Enter', code: 'Enter' })
    expect(run).toHaveBeenCalledTimes(1)
  })
  it('knows the keys that a part of the page takes itself: nothing else in the view may have one', async () => {
    const said = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    const box = document.body.appendChild(document.createElement('div'))
    const lines = [['Go over there', 'ArrowDown | Enter'], ['Undo what was typed', 'Ctrl+Z'], ['Show it', 'Ctrl+S']] as const
    const app = createApp({
      setup() {
        usePartKeys({ name: 'In it', at: () => box, later: 'Tab goes into it.', lines: () => lines })
        return () => null
      },
    })
    app.mount(document.body.appendChild(document.createElement('div')))
    on('confirm', () => undefined) // what each has while it has the focus: Enter, the arrows, an undo
    on('undo', () => undefined)
    await nextTick()
    // the page does nothing for it, and leaves it to who has the focus
    expect([press({ key: 's', code: 'KeyS', ctrlKey: true }).defaultPrevented, broken.value]).toEqual([false, null])
    on('keepVersion', () => undefined)
    await nextTick()
    expect(String(broken.value)).toContain('Ctrl+S is for two things in one view')
    app.unmount()
    broken.value = null
    said.mockRestore()
  })
  it('has a part of the page take a key of the page’s only where it says that it does the same there', async () => {
    const part = (takes?: readonly Act[]) => defineComponent(() => {
      useKey(() => 'pin', () => undefined, { does: () => 'Pin this page' })
      usePartKeys({ name: 'In a list', takes, at: () => null, later: '', lines: () => [['Pin it', 'Alt+.']] })
      return () => null
    })
    const said = vi.spyOn(console, 'error').mockImplementation(() => undefined)
    for (const takes of [undefined, ['rename'] as const, ['pin'] as const]) {
      broken.value = null
      const app = createApp(part(takes))
      app.mount(document.createElement('div'))
      await nextTick()
      await nextTick()
      expect(String(broken.value)).toContain(takes?.[0] === 'pin' ? 'null' : 'Alt+. is for two things in one view')
      app.unmount()
    }
    broken.value = null
    said.mockRestore()
  })
  it('takes ? by what is typed, whatever key types it, and never from a field', () => {
    const run = vi.fn()
    on('keysToo', run)
    press({ key: '?', code: 'Slash', shiftKey: true })
    press({ key: '?', code: 'Minus' })
    expect(run).toHaveBeenCalledTimes(2)
    press({ key: '/', code: 'Slash' })
    press({ key: '?', code: 'Slash', shiftKey: true, on: document.body.appendChild(document.createElement('input')) })
    press({ key: '?', code: 'Slash', altKey: true })
    expect(run).toHaveBeenCalledTimes(2)
  })
  it('takes Del for the page’s own thing only while nothing has the focus, or that thing has it', () => {
    const run = vi.fn()
    const make = (tag: string, has: Record<string, string> = {}, ...inside: Element[]) => {
      const one = document.createElement(tag)
      for (const [name, value] of Object.entries(has)) one.setAttribute(name, value)
      one.append(...inside)
      return one
    }
    const button = make('button')
    const its: Element[] = [make('h1'), button, make('button')]
    const page = make(
      'main', {}, make('div', { 'data-del': '' }, ...its, make('input'), make('a', { href: '/other' })), make('ul', {}, make('li', {}, make('button'), make('a', { href: '/row' }))),
      make('div', { role: 'grid' }), make('div', { role: 'listbox' }), make('div', { contenteditable: 'true' }), make('div', { role: 'radiogroup' }, make('button')),
      make('textarea'), make('select'), make('input', { type: 'checkbox' }), make('section'),
    )
    document.body.append(page)
    on('remove', run, { button: () => button })
    const does = (one: Element) => {
      run.mockClear()
      press({ key: 'Delete', code: 'Delete', on: one })
      return run.mock.calls.length > 0
    }
    expect([document.body, page].map(does), 'nothing has the focus').toEqual([true, true])
    expect(its.map(does), 'its title and its buttons').toEqual([true, true, true])
    expect([...page.querySelectorAll('*')].filter((one) => !its.includes(one) && !one.matches('[data-del]') && does(one)).map((one) => `${one.parentElement?.tagName} ${one.tagName}`)).toEqual([])
    run.mockClear()
    press({ key: 'Delete', code: 'Delete', repeat: true })
    expect(run, 'a held key').not.toHaveBeenCalled()
  })
  it('says what works now, in the words of the buttons, and what waits for the focus to go elsewhere', () => {
    const button = (words: string, keys = '') => {
      const one = document.body.appendChild(document.createElement('button'))
      const shown = document.createElement('span')
      shown.className = 'keys'
      shown.textContent = keys
      one.append(words, shown)
      return { button: () => one }
    }
    const none = () => undefined
    on('remove', none, button('Move to trash', 'Del'))
    on('rename', none, button('Rename…'))
    on('compare', none, { ...button('Compare'), enabled: () => false })
    on('menu', none, { does: () => '' }) // done already
    on('undo', none, { does: () => 'Undo the last change' })
    on('undoToo', none, { does: () => 'Undo the last change' })
    for (const level of ['level1', 'level2', 'level3'] as const) on(level, none, button(level))
    // in the order of the acts, with one line for the keys of one thing
    const lines = [
      { does: 'Change the level', keys: 'Alt+1 | 3', joined: 'to' }, { does: 'Rename…', keys: 'F2' }, { does: 'Move to trash', keys: 'Delete' }, { does: 'Undo the last change', keys: 'Ctrl+Z | Alt+Z' },
    ]
    expect(keysNow()).toEqual([{ name: 'On every page', lines }])
    const field = document.body.appendChild(document.createElement('input'))
    field.focus()
    expect(focusedNow()).toBe(field)
    expect(keysNow()).toEqual([{ name: 'On every page', lines: lines.filter(({ keys }) => keys !== 'Delete'), later: 'Once you are out of here: Del, Move to trash.' }])
  })
  it('shows keys as they are on the keyboard', () => {
    expect(shownKeys('Alt+ArrowLeft')).toEqual(['Alt', '←'])
    expect(shownKeys('Ctrl+Shift+Space')).toEqual(['Ctrl', 'Shift', 'Space'])
    expect(shownKeys('Escape')).toEqual(['Esc'])
    expect(['Ctrl+]', '+', 'Shift+Alt+ArrowUp'].map(shownKeys)).toEqual([['Ctrl', ']'], ['+'], ['Shift', 'Alt', '↑']])
  })
  it('knows a field in a tree of its own, and leaves it what it did itself', () => {
    const [letter, escape] = [vi.fn(), vi.fn()]
    on('follow', letter)
    on('cancel', escape)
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
