// Whether the editor holds all that it shows. A letter is typed into the page, and the editor reads
// it back from there: an exception on the way leaves it on the page alone, and nobody would keep it.
import type { Extension, Text } from '@codemirror/state'
import { EditorView, ViewPlugin, type ViewUpdate } from '@codemirror/view'
import { changesOf } from './differ'
import { hiddenTo } from './preview'

const JUST = 1000 // ms after the browser changed the page: an exception later than that is about something else
const SETTLED = 300 // ms after an exception, or after more was typed: all that is on its way is read by then

/** What a line of the page says. A hidden character stands there as a sign, the signs of Markdown are left
 * out, and of a very long line only a part is drawn: for these it is what the text has there. */
function saidIn(view: EditorView, line: Node): string {
  if (line.nodeType === Node.TEXT_NODE) return line.nodeValue ?? ''
  if (!(line instanceof HTMLElement) || line.contentEditable !== 'false') return [...line.childNodes].map((node) => saidIn(view, node)).join('')
  if (line.classList.contains('cm-diagram')) return ''
  const { state, visibleRanges } = view
  const at = view.posAtDOM(line)
  if (line.classList.contains('cm-specialChar')) return state.sliceDoc(at, at + 1)
  const end = hiddenTo(view, at)
  if (end !== null) return state.sliceDoc(at, end)
  return state.sliceDoc(at, Math.min(state.doc.lineAt(at).to, visibleRanges.find(({ from }) => from > at)?.from ?? Infinity))
}

/** The text as the page shows it, when that is not what is held; else null. */
function shownBy(view: EditorView): string | null {
  const { contentDOM, state: { doc }, viewport } = view
  const lines = [...contentDOM.childNodes].filter((node) => !(node instanceof HTMLElement && node.classList.contains('cm-gap')))
  const shown = lines.map((line) => saidIn(view, line)).join('\n')
  return shown === doc.sliceString(viewport.from, viewport.to) ? null : doc.sliceString(0, viewport.from) + shown + doc.sliceString(viewport.to)
}

const between = (one: string, other: string): number =>
  changesOf(one, other).reduce((sum, { from, to, start, end }) => sum + to - from + end - start, 0)

/** Calls `say` when an exception kept something that was typed out of the text, and again when it is
 * in it after all. The page may be drawn anew at any moment, without it: so what it shows is read
 * as the exception comes, and compared with what the text is a moment later. */
export function untaken(say: (is: boolean) => void): Extension {
  let look = () => {}
  const watcher = ViewPlugin.define((view) => {
    let changedAt = -Infinity
    let missed: { shown: string; held: Text } | null = null
    let said = false
    let timer: number | undefined
    const settle = () => {
      if (!missed) return
      const now = view.state.doc.toString()
      const isTaken = between(missed.shown, now) < between(missed.held.toString(), now)
      if (isTaken) missed = null
      if (said === isTaken) say(said = !isTaken)
    }
    const soon = () => {
      clearTimeout(timer)
      timer = window.setTimeout(settle, SETTLED)
    }
    look = () => {
      const shown = performance.now() - changedAt > JUST ? null : shownBy(view)
      if (shown === null) return
      missed = { shown, held: view.state.doc }
      soon()
    }
    const changed = () => { changedAt = performance.now() }
    view.contentDOM.addEventListener('input', changed)
    window.addEventListener('error', look)
    return {
      update({ docChanged }: ViewUpdate) { if (docChanged && missed) soon() },
      destroy() {
        clearTimeout(timer)
        view.contentDOM.removeEventListener('input', changed)
        window.removeEventListener('error', look)
      },
    }
  })
  // those the editor catches itself come here, and still go where it says them
  return [watcher, EditorView.exceptionSink.of((error) => { console.error(error); look() })]
}
