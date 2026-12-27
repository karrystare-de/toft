// A key that is held down writes only where it was pressed. One that opened a document from a list, or
// that chose something in the `/` menu, goes on in the text otherwise: line after line that nobody typed.
// So does the second of two quick presses of Enter, when the text took the focus in between, or the first
// one chose something.
import { Prec } from '@codemirror/state'
import { EditorView, ViewPlugin } from '@codemirror/view'
import { MOMENT } from '../moment'

const pressed = new WeakMap<EditorView, Set<string>>()
const keysIn = (view: EditorView): Set<string> => {
  const keys = pressed.get(view) ?? new Set()
  pressed.set(view, keys)
  return keys
}
/** What is down was pressed for something else: until it is let go, it does nothing in the text. */
export const spend = (view: EditorView): void => { keysIn(view).clear() }

const until = new WeakMap<EditorView, number>()
/** Something was chosen: for a moment, or until something is typed, Enter is meant for that. */
export function chosen(view: EditorView): void {
  spend(view)
  until.set(view, performance.now() + MOMENT)
}
/** The text takes the focus by itself: for a moment, or until something is typed, Enter is meant for
 * what was there before. */
export function arrive(view: EditorView): void {
  until.set(view, performance.now() + MOMENT)
  view.focus()
}
const isEarly = (view: EditorView, { altKey, ctrlKey, key, metaKey }: KeyboardEvent): boolean => {
  const early = key === 'Enter' && !(altKey || ctrlKey || metaKey) && performance.now() < (until.get(view) ?? 0)
  if (!early) until.delete(view)
  return early
}

/** Heard before CodeMirror hears it, and by itself: that tells nobody of a key while a word is composed. */
const hears = ViewPlugin.define((view) => {
  const { contentDOM } = view
  const down = (event: KeyboardEvent) => { if (!event.repeat && !isEarly(view, event)) keysIn(view).add(event.code) }
  const up = ({ code }: KeyboardEvent) => { keysIn(view).delete(code) }
  contentDOM.addEventListener('keydown', down, true)
  contentDOM.addEventListener('keyup', up, true)
  return {
    destroy() {
      contentDOM.removeEventListener('keydown', down, true)
      contentDOM.removeEventListener('keyup', up, true)
    },
  }
})

export const held = [
  hears,
  EditorView.domEventObservers({ blur(_event, view) { spend(view) } }),
  // an input method's own keys (229) are its, and a key that has no place on the keyboard is not held
  Prec.highest(EditorView.domEventHandlers({
    keydown: (event, view) =>
      event.code !== '' && event.keyCode !== 229 && (event.repeat ? !keysIn(view).has(event.code) : isEarly(view, event)),
  })),
]
