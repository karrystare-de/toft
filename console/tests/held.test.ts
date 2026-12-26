// A key that is held writes nothing in a text it was not pressed in (`held.ts`). `¦` is the cursor.
import type { EditorView } from '@codemirror/view'
import { expect, it, vi } from 'vitest'
import { arrive } from '../src/editor/held'
import { now, opened, pressIn, typeIn, useEditors } from './hands'

useEditors()
const again = (view: EditorView, key: string, more = {}) => pressIn(view, key, { repeat: true, ...more })

it.each(['Enter', 'Delete', 'Backspace', 'ArrowDown', 'Ctrl+B', 'Ctrl+.', 'Tab', 'a'])('%s that was held on the way in does nothing, until it is pressed anew', (key) => {
  const view = opened('- a\n- [ ] b¦c\n- d')
  for (let i = 0; i < 3; i += 1) expect(again(view, key)).toBe(true) // and nothing is left to the browser
  expect(now(view)).toBe('- a\n- [ ] b¦c\n- d')
  view.contentDOM.dispatchEvent(new KeyboardEvent('keyup', { code: key, key, bubbles: true }))
  if (key === 'a' || key === 'Tab') return expect(pressIn(view, key)).toBe(false) // the browser's
  pressIn(view, key)
  expect(now(view)).not.toBe('- a\n- [ ] b¦c\n- d')
})
it('one that is pressed in the text goes on as long as it is held', () => {
  const view = opened('a¦')
  pressIn(view, 'Enter')
  for (let i = 0; i < 2; i += 1) again(view, 'Enter')
  expect(now(view)).toBe('a\n\n\n¦')
})
it('nor does the Enter that chose something, and the focus that went and came back ends one', async () => {
  const view = opened('¦')
  await typeIn(view, '/h2\n')
  expect(again(view, 'Enter')).toBe(true)
  expect(now(view)).toBe('## ¦')
  vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 501)
  pressIn(view, 'Enter')
  view.contentDOM.blur()
  view.focus()
  again(view, 'Enter')
  expect(now(view)).toBe('## \n¦')
})
it('a key that was pressed while a word was made goes on behind that word', () => {
  const view = opened('one two¦')
  const composition = (...all: string[]) => { for (const what of all) view.contentDOM.dispatchEvent(new CompositionEvent(what, { bubbles: true, composed: true })) }
  composition('compositionstart', 'compositionupdate')
  pressIn(view, 'Process', { code: 'Backspace', keyCode: 229 })
  composition('compositionend')
  for (let i = 0; i < 3; i += 1) again(view, 'Backspace')
  expect(now(view)).toBe('one ¦')
  composition('compositionstart', 'compositionupdate')
  view.contentDOM.dispatchEvent(new KeyboardEvent('keyup', { code: 'Backspace', key: 'Backspace', bubbles: true }))
  composition('compositionend')
  again(view, 'Backspace')
  expect(now(view)).toBe('one ¦')
})
it('an input method has its keys, held or not', () => {
  const view = opened('¦')
  expect(again(view, 'a', { keyCode: 229 })).toBe(false)
  expect(again(view, 'a', { code: '' })).toBe(false)
})

it('the second of two quick presses of Enter writes no line in a text that took the focus in between', () => {
  const view = opened('- a¦', { follow: () => undefined })
  arrive(view)
  for (const key of ['Enter', 'Shift+Enter', 'Enter']) expect(pressIn(view, key)).toBe(true)
  expect(again(view, 'Enter')).toBe(true) // nor does it when it is held
  expect(now(view)).toBe('- a¦')
  arrive(view)
  vi.spyOn(performance, 'now').mockReturnValue(performance.now() + 501)
  pressIn(view, 'Enter')
  expect(now(view)).toBe('- a\n- ¦')
})
it('but one after something was typed does, and a key that writes nothing works at once', async () => {
  const follow = vi.fn()
  const view = opened('[[a¦]]', { follow })
  arrive(view)
  pressIn(view, 'Ctrl+Enter')
  expect(follow).toHaveBeenCalledWith('a')
  arrive(view)
  await typeIn(view, 'b\n')
  expect(now(view)).toBe('[[ab\n¦]]')
})
