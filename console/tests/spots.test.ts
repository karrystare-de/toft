// The spot in a text that a pasted or dropped file came to (src/editor/files.ts): it moves along
// while the text is written, and what is put there is one step to take back.
import { history, undo } from '@codemirror/commands'
import { Compartment, EditorState } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it } from 'vitest'
import { files, type Spot } from '../src/editor/files'
import { carrying, hand } from './page'

let view: EditorView | undefined
afterEach(() => { view?.destroy(); view = undefined })

/** An editor with `text` and the cursor at `at`, and the spot of a file that is pasted there. */
function pastedInto(text: string, at: number) {
  const spots: Spot[] = []
  const fixed = new Compartment()
  const editor = view = new EditorView({
    parent: document.body,
    state: EditorState.create({ doc: text, selection: { anchor: at }, extensions: [history(), files((_, spot) => { spots.push(spot) }), fixed.of([])] }),
  })
  hand('paste', editor.contentDOM, carrying([new File(['a'], 'a.png')]))
  const [spot] = spots
  if (!spot) throw new Error('the paste was not heard')
  return {
    spot,
    type: (words: string, from: number) => editor.dispatch({ changes: { from, insert: words }, selection: { anchor: from + words.length }, userEvent: 'input.type' }),
    freeze: () => editor.dispatch({ effects: fixed.reconfigure(EditorState.readOnly.of(true)) }),
    back: () => undo(editor),
    get text() { return editor.state.doc.toString() },
  }
}

it('is one step to take back, apart from what is typed right after it', () => {
  const at = pastedInto('Notes: ', 7)
  at.spot.put('![[a.png]]')
  at.type(' now', at.text.length)
  at.back()
  expect(at.text).toBe('Notes: ![[a.png]]')
  at.back()
  expect(at.text).toBe('Notes: ')
})
it('is before what was typed there while the file was on its way, and moves with the text around it', () => {
  const at = pastedInto('Notes: .', 7)
  at.type('see it', 7)
  at.type('My ', 0)
  const out = at.spot.put('![[a.png]]')
  expect(at.text).toBe('My Notes: ![[a.png]]see it.')
  at.type('as here ', 10) // right before it
  expect(at.text).toBe('My Notes: as here ![[a.png]]see it.')
  expect([out?.out(), at.text]).toEqual([true, 'My Notes: as here see it.'])
})
it('takes nothing once the text is read-only, and gives nothing back then', () => {
  const at = pastedInto('Notes', 5)
  const other = pastedInto('Other', 5)
  const out = other.spot.put('![[a.png]]')
  for (const one of [at, other]) one.freeze()
  expect([at.spot.put('![[b.png]]'), at.text]).toEqual([null, 'Notes'])
  expect([out?.out(), other.text]).toEqual([false, 'Other![[a.png]]'])
})
