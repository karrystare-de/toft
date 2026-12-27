// A part of the text that was put there, wherever it stands by now: so its Undo changes that part and
// nothing else, and only while nobody changed it since.
import { isolateHistory } from '@codemirror/commands'
import { type EditorView, ViewPlugin, type ViewUpdate } from '@codemirror/view'
import type { Put } from './files'

interface Range { from: number; to: number }
export interface Standing {
  /** What is there; null once the text is closed, or read-only. */
  now: () => string | null
  /** The line it is in. */
  line: () => string
  /** Put something else there, one step to take back. */
  put: (insert: string) => void
}

export const standing = ViewPlugin.define((view) => {
  const ranges = new Set<Range>()
  let closed = false
  return {
    keep(from: number, to: number): Standing {
      const held = { from, to }
      ranges.add(held)
      return {
        now: () => (closed || view.state.readOnly ? null : view.state.sliceDoc(held.from, held.to)),
        line: () => view.state.doc.lineAt(held.from).text,
        put(insert) {
          const { from } = held
          view.dispatch({ changes: { ...held, insert }, annotations: isolateHistory.of('full'), userEvent: 'input.unlink' });
          [held.from, held.to] = [from, from + insert.length]
        },
      }
    },
    update({ docChanged, changes }: ViewUpdate) {
      if (docChanged) for (const one of ranges) [one.from, one.to] = [changes.mapPos(one.from, 1), Math.max(changes.mapPos(one.from, 1), changes.mapPos(one.to, -1))]
    },
    destroy() { closed = true },
  }
})
const GONE: Standing = { now: () => null, line: () => '', put: () => undefined }
export const standsAt = (view: EditorView, from: number, to: number): Standing => view.plugin(standing)?.keep(from, to) ?? GONE

/** Put `to` in the place of `was`, which stands at `from`; null when it does not. The page stays where it
 * is, as who fixes one link of a list goes on with the next. */
export function swap(view: EditorView, from: number, was: string, to: string): Put | null {
  const { state } = view
  if (state.readOnly || !was || state.sliceDoc(from, from + was.length) !== was) return null
  view.dispatch({
    changes: { from, to: from + was.length, insert: to }, annotations: isolateHistory.of('full'), userEvent: 'input.link',
  })
  const { now, put } = standsAt(view, from, from + to.length)
  return {
    out() {
      if (now() !== to) return false
      put(was)
      return true
    },
    again() { if (now() === was) put(to) },
  }
}
