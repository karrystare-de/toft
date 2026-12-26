// Files that are pasted or dropped into a text. The editor keeps none and changes nothing: its page
// takes them, with the spot they came to, which moves along while the text is written.
import { isolateHistory } from '@codemirror/commands'
import { type Extension, StateEffect } from '@codemirror/state'
import { dropCursor, EditorView, ViewPlugin } from '@codemirror/view'
import { bringsFiles, filesOf } from '../drops'

export interface Spot {
  /** Put `text` there, as one step to take back; null when that can't be: the text is read-only by
   * now, or its editor is closed. */
  put: (text: string) => Put | null
}
/** A text that was put there. */
export interface Put {
  /** Take it out again: true once it is out. */
  out: () => boolean
  /** Put it back where it was taken out. */
  again: () => void
}
export interface Brought { files: File[]; folders: string[] }
export type Takes = (brought: Brought, spot: Spot, how: 'pasted' | 'dropped') => void
/** Asks for files for the place that is said: the `/` menu's way (`menu.ts`). */
export type Asks = (spot: Spot) => void
export const asksFiles = StateEffect.define<number>()

interface Range { from: number; to: number }

export function files(takes: Takes, asks?: Asks): Extension {
  const ranges = new Set<Range>()
  let closed = false
  const spotAt = (view: EditorView, at: number): Spot => {
    const spot = { from: at, to: at }
    ranges.add(spot)
    return {
      put(text) {
        const later = [...ranges].slice([...ranges].indexOf(spot) + 1)
        ranges.delete(spot)
        const { state } = view
        if (closed || state.readOnly) return null
        // what was typed there since is after it
        const from = Math.min(spot.from, spot.to)
        const behind = later.filter((other) => other.to === from && other.from >= from)
        const { empty, head } = state.selection.main
        const here = empty && head === from
        view.dispatch({
          changes: { from, insert: text }, userEvent: 'input.paste', annotations: isolateHistory.of('full'),
          ...(here && { selection: { anchor: from + text.length }, scrollIntoView: true }),
        })
        // what came to the same place after it is shown after it
        for (const other of behind) other.to = from + text.length
        const held = { from, to: from + text.length }
        ranges.add(held)
        const start = () => Math.min(held.from, held.to)
        return {
          out() {
            if (closed || view.state.readOnly) return false
            const end = start() + text.length
            const there = view.state.sliceDoc(start(), end) === text
            if (there) view.dispatch({ changes: { from: start(), to: end }, userEvent: 'delete' })
            return there || held.from >= held.to
          },
          again() {
            if (closed || view.state.readOnly) return
            const from = start()
            view.dispatch({ changes: { from, insert: text }, userEvent: 'input.paste' });
            [held.from, held.to] = [from, from + text.length]
          },
        }
      },
    }
  }
  return [
    dropCursor(),
    EditorView.updateListener.of(({ docChanged, changes, transactions, view }) => {
      if (docChanged) {
        for (const range of ranges) {
          range.from = changes.mapPos(range.from, 1)
          range.to = changes.mapPos(range.to, -1)
        }
      }
      for (const { effects } of transactions) for (const effect of effects) if (effect.is(asksFiles)) asks?.(spotAt(view, effect.value))
    }),
    EditorView.domEventHandlers({
      dragover(event) {
        if (!bringsFiles(event.dataTransfer)) return false
        if (event.dataTransfer) event.dataTransfer.dropEffect = 'copy'
        event.preventDefault()
        return true
      },
      drop(event, view) {
        if (!bringsFiles(event.dataTransfer)) return false
        event.preventDefault()
        const at = view.posAtCoords({ x: event.clientX, y: event.clientY }) ?? view.state.selection.main.head
        takes(filesOf(event.dataTransfer), spotAt(view, at), 'dropped')
        return true
      },
      paste(event, view) {
        // a table that is copied brings a picture of itself besides: its words are what is meant
        if (!bringsFiles(event.clipboardData) || event.clipboardData?.types.includes('text/plain')) return false
        event.preventDefault()
        takes(filesOf(event.clipboardData), spotAt(view, view.state.selection.main.to), 'pasted')
        return true
      },
    }),
    ViewPlugin.define(() => ({ destroy() { closed = true; ranges.clear() } })),
  ]
}
