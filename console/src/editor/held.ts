// A key that is held down writes only where it was pressed. One that opened a document from a list, or
// that chose something in the `/` menu, goes on in the text otherwise: line after line that nobody typed.
import { Prec } from '@codemirror/state'
import { EditorView } from '@codemirror/view'

const pressed = new WeakMap<EditorView, Set<string>>()
const keysIn = (view: EditorView): Set<string> => {
  const keys = pressed.get(view) ?? new Set()
  pressed.set(view, keys)
  return keys
}
/** What is down was pressed for something else: until it is let go, it does nothing in the text. */
export const spend = (view: EditorView): void => { keysIn(view).clear() }

export const held = [
  EditorView.domEventObservers({
    keydown({ code, repeat }, view) { if (!repeat) keysIn(view).add(code) },
    keyup({ code }, view) { keysIn(view).delete(code) },
    blur(_event, view) { spend(view) },
  }),
  // an input method's own keys (229) are its, and a key that has no place on the keyboard is not held
  Prec.highest(EditorView.domEventHandlers({
    keydown: ({ code, keyCode, repeat }, view) => repeat && code !== '' && keyCode !== 229 && !keysIn(view).has(code),
  })),
]
