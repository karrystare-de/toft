// A key that is held writes nothing in a text it was not pressed in (`held.ts`). `¦` is the cursor.
import type { EditorView } from '@codemirror/view'
import { expect, it } from 'vitest'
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
  pressIn(view, 'Enter')
  view.contentDOM.blur()
  view.focus()
  again(view, 'Enter')
  expect(now(view)).toBe('## \n¦')
})
it('an input method has its keys, held or not', () => {
  const view = opened('¦')
  expect(again(view, 'a', { keyCode: 229 })).toBe(false)
  expect(again(view, 'a', { code: '' })).toBe(false)
})
