// Hands that write in the editor as a person does in a browser: a key is an event first, and a letter
// that no part of the editor took is put into the page, where the editor reads it back.
import { EditorSelection } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { afterEach, beforeEach, vi } from 'vitest'
import { type Editor, openEditor, type Opening } from '../src/editor/editor'
import './selection'

const CODES: Record<string, number> = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Home: 36, End: 35, ' ': 32, '.': 190, '/': 191, '[': 219, ']': 221 }
const turn = () => (vi.isFakeTimers() ? vi.advanceTimersByTimeAsync(0) : new Promise((ok) => { setTimeout(ok) }))

let editor: Editor | undefined
/** The editor that `opened` opened last. */
export const editorNow = (): Editor | undefined => editor
/** For a file of tests that open editors: their page has the focus, and none is left open. */
export function useEditors(): void {
  beforeEach(() => { vi.spyOn(document, 'hasFocus').mockReturnValue(true) })
  afterEach(async () => {
    editor?.close()
    await new Promise((ok) => { setTimeout(ok, 15) }) // the editor looks a moment later whether it has the focus
    document.body.replaceChildren()
  })
}
/** An editor of `marked`, that has the focus: `¦` is its cursor there, and `«` and `»` stand around what is
 * picked. */
export function opened(marked: string, more: Partial<Opening> = {}): EditorView {
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text: marked.replace(/[¦«»]/g, ''), name: 'Text of Plan', readOnly: false, typed: () => undefined, untaken: () => undefined, ...more })
  const view = EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  view.focus()
  const [, before, , picked] = /^([^¦«]*)([¦«]?)([^»]*)/.exec(marked.replace(/\r/g, '')) ?? []
  const anchor = before?.length ?? 0
  if (/[¦«]/.test(marked)) view.dispatch({ selection: EditorSelection.single(anchor, marked.includes('«') ? anchor + (picked?.length ?? 0) : anchor) })
  return view
}
/** Its text, marked in the same way. */
export function now(view: EditorView): string {
  const { from, to } = view.state.selection.main
  const text = view.state.doc.toString()
  return from === to ? `${text.slice(0, from)}¦${text.slice(from)}` : `${text.slice(0, from)}«${text.slice(from, to)}»${text.slice(to)}`
}

/** Press `keys`, such as `Ctrl+B`; false when the editor left it to the browser. */
export function pressIn(view: EditorView, keys: string, more: KeyboardEventInit = {}): boolean {
  const parts = keys.split(/(?<=.)\+/)
  const key = parts.pop() ?? ''
  const event = new KeyboardEvent('keydown', {
    key: key === 'Space' ? ' ' : key, code: /^[a-z]$/i.test(key) ? `Key${key.toUpperCase()}` : key, bubbles: true, cancelable: true, composed: true,
    keyCode: CODES[key] ?? key.toUpperCase().charCodeAt(0),
    ctrlKey: parts.includes('Ctrl'), shiftKey: parts.includes('Shift'), altKey: parts.includes('Alt'), ...more,
  } as KeyboardEventInit)
  view.contentDOM.dispatchEvent(event)
  return event.defaultPrevented
}

/** Put `letters` into the page behind the cursor, as a browser does with a letter, and an input method
 * with a word. */
export async function putIn(view: EditorView, letters: string): Promise<void> {
  const { from, to } = view.state.selection.main
  if (from !== to) throw new Error('only behind a cursor')
  const { node, offset } = view.domAtPos(from)
  let [at, end]: [Node, number] = [node, offset + letters.length]
  const before = node.childNodes[offset - 1]
  if (node instanceof Text) node.insertData(offset, letters)
  else if (before instanceof Text) {
    before.appendData(letters)
    ;[at, end] = [before, before.length]
  } else {
    at = node.insertBefore(document.createTextNode(letters), node.childNodes[offset] ?? null)
    end = letters.length
  }
  document.getSelection()?.collapse(at, end) // the cursor goes with them, in one change
  await turn()
  if (view.state.doc.sliceString(from, from + letters.length) !== letters) throw new Error(`“${letters}” did not come in at ${from} of ${JSON.stringify(view.state.doc.toString().slice(0, 300))}`)
  if (view.state.selection.main.head !== from + letters.length) view.dispatch({ selection: { anchor: from + letters.length } })
}

/** Type `text`, each letter by its key, and a line end with `enter`. */
export async function typeIn(view: EditorView, text: string, enter = 'Enter'): Promise<void> {
  for (const letter of text) {
    if (pressIn(view, letter === '\n' ? enter : letter === ' ' ? 'Space' : letter)) continue
    if (letter === '\n') throw new Error('the editor left Enter to the browser')
    await putIn(view, letter)
  }
}
/** What the lines of the page say, as they show: without the signs that are left out of sight. */
export const linesShown = (view: EditorView): string[] =>
  [...view.contentDOM.querySelectorAll('.cm-line')].map((line) => {
    const copy = line.cloneNode(true) as Element
    for (const other of copy.querySelectorAll('.cm-shows, .cm-diagram, button')) other.remove()
    return copy.textContent ?? ''
  })
