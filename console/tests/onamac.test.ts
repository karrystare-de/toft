// On a Mac the keys of the page are the same: Ctrl, the control key, as the page and its sheet of keys
// (F1) say. CodeMirror has Cmd there, which a Mac has in every text: both take back what was typed.
import { expect, it, vi } from 'vitest'
import { now, opened, pressIn, putIn, useEditors } from './hands'

vi.hoisted(() => { Object.defineProperty(navigator, 'platform', { value: 'MacIntel', configurable: true }) }) // read as CodeMirror is loaded

useEditors()
it.each([['markdown', '- a¦'], ['sql', 'SELECT 1¦']] as const)('what was typed in %s is taken back and typed again by the keys that F1 names, and by the Mac’s own', async (language, text) => {
  const view = opened(text, { language, engine: 'oracle' })
  await putIn(view, 'x')
  const typed = now(view)
  expect(typed).not.toBe(text)
  expect([pressIn(view, 'Ctrl+z'), now(view).replace('¦', '')]).toEqual([true, text.replace('¦', '')])
  expect([pressIn(view, 'Ctrl+y'), now(view)]).toEqual([true, typed])
  expect([pressIn(view, 'z', { metaKey: true }), now(view).replace('¦', '')]).toEqual([true, text.replace('¦', '')])
  expect([pressIn(view, 'Shift+z', { metaKey: true }), now(view)]).toEqual([true, typed])
})
