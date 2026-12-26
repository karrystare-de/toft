// Hands that write in the editor as a person does in a browser: a key is an event first, and a letter
// that no part of the editor took is put into the page, where the editor reads it back.
import type { EditorView } from '@codemirror/view'
import { vi } from 'vitest'
import './selection'

const CODES: Record<string, number> = { Enter: 13, Tab: 9, Escape: 27, Backspace: 8, Delete: 46, ArrowUp: 38, ArrowDown: 40, ArrowLeft: 37, ArrowRight: 39, Home: 36, End: 35, ' ': 32, '.': 190, '/': 191, '[': 219, ']': 221 }
const turn = () => (vi.isFakeTimers() ? vi.advanceTimersByTimeAsync(0) : new Promise((ok) => { setTimeout(ok) }))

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
  if (node instanceof Text) node.insertData(offset, letters)
  else {
    const before = node.childNodes[offset - 1]
    if (before instanceof Text) before.appendData(letters)
    else node.insertBefore(document.createTextNode(letters), node.childNodes[offset] ?? null)
  }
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
