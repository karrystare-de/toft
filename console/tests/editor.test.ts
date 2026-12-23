// The editor itself (`editor.ts`): what it leaves out for a text that would make each letter wait.
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'

let editor: Editor | undefined
function opened(text: string): EditorView {
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', readOnly: false, typed: () => {} })
  return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
afterEach(() => { editor?.close(); document.body.replaceChildren() })

const LINE = 'A line of text, as long as most are.\n'
const TITLED = '# Runbook\n\n'
const coloured = (view: EditorView) => view.contentDOM.querySelectorAll('.cm-line span').length > 0

it('colours the signs of a text of any size, with paragraphs as people write them', () => {
  const view = opened(TITLED + `${LINE.repeat(5)}\n`.repeat(6000)) // over 1 MB
  expect([editor?.leftOut(), coloured(view)]).toEqual([null, true])
})

it.each([['line', 'word '.repeat(30_000)], ['paragraph', LINE.repeat(3000)], ['table', '| a | b |\n|---|---|\n' + '| 1 | 2 |\n'.repeat(12_000)]])('and none of a text with a very long %s, and says so', (_what, long) => {
  const view = opened(TITLED + long)
  expect([editor?.leftOut(), coloured(view)]).toEqual([expect.stringMatching(/very long.*not coloured/), false])
  expect(editor?.text()).toBe(TITLED + long)
})

it('looks again when much is pasted, cut, or written elsewhere', () => {
  const view = opened(TITLED)
  view.dispatch({ changes: { from: TITLED.length, insert: LINE.repeat(3000) } })
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([false, false])
  view.dispatch({ changes: { from: TITLED.length, to: view.state.doc.length } })
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([true, true])
  editor?.show(TITLED + LINE.repeat(3000))
  expect([editor?.leftOut() === null, coloured(view)]).toEqual([false, false])
})
