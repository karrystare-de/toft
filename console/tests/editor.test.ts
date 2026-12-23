// The editor itself (`editor.ts`): what it leaves out for a text that would make each letter wait.
import { gotoLine, openSearchPanel } from '@codemirror/search'
import { EditorView, keymap } from '@codemirror/view'
import { afterEach, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'

let editor: Editor | undefined
let typed = 0
function opened(text: string, readOnly = false): EditorView {
  typed = 0
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'Text of Plan', readOnly, typed: () => { typed += 1 } })
  return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
afterEach(() => { editor?.close(); document.body.replaceChildren() })

it('changes no letter of a text that is read-only, whatever key is pressed', () => {
  const text = 'one two\n  three\ntwo\n'
  const bindings = opened(text).state.facet(keymap).flat()
  expect(bindings.length).toBeGreaterThan(50)
  for (const { key, mac, linux, run, shift } of bindings) {
    for (const wasOpen of [false, true]) {
      for (const command of [run, shift]) {
        editor?.close()
        const view = opened(text, !wasOpen)
        if (wasOpen) { // it was written in, then moved to the trash: there is a change to take back
          view.dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
          editor?.fix(true)
        }
        const before = [view.state.doc.toString(), typed]
        for (const [from, to] of [[0, 0], [4, 7], [8, 18], [18, 18]] as const) {
          view.dispatch({ selection: { anchor: from, head: to } })
          command?.(view)
          expect([view.state.doc.toString(), typed], `${key ?? mac ?? linux} from ${from} to ${to}`).toEqual(before)
        }
      }
    }
  }
}, 20_000) // each of 100 keys has an editor of its own

it.each([['find', openSearchPanel], ['go to a line', gotoLine]])('lets the browser keep nothing that is typed to %s', (_what, open) => {
  const view = opened('one two')
  open(view)
  const fields = [...view.dom.querySelectorAll('input:not([type=checkbox])')]
  expect(fields.length).toBeGreaterThan(0)
  expect(new Set(fields.map((field) => field.getAttribute('autocomplete')))).toEqual(new Set(['one-time-code']))
})

it('shows another text also in one that is read-only', () => {
  const view = opened('one', true)
  editor?.show('two')
  expect([view.state.doc.toString(), typed]).toEqual(['two', 0])
  view.dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.drop' })
  expect(view.state.doc.toString()).toBe('two')
})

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
