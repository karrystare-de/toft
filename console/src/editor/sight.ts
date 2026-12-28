// Going to a place in a text, so that its reader sees it. Every way there is by this one function, the
// place that a hit showed as well as a heading. What stays over the page as it scrolls is said in one place,
// `--over` in `style.css`: the `scroll-margin` of `.editor` goes by it, and the text's own (`underHeader`).
import { EditorView } from '@codemirror/view'

/** Put the cursor at `at`, with its line in the middle of the text, or at its top: `heading`. */
export function goAnd(view: EditorView, at: number, heading = false): void {
  view.dispatch({ selection: { anchor: at }, effects: EditorView.scrollIntoView(at, heading ? { y: 'start', yMargin: 0 } : { y: 'center' }) })
  inSight(view)
}
/** What stands around the text comes or goes, and gives it another size: the line of the cursor stays where it
 * was on the text's own box, or as near as there is room; out of sight, the first line that shows stays. */
export async function stayPut(view: EditorView, change: () => Promise<void>): Promise<void> {
  const { head } = view.state.selection.main
  const [box, at] = [view.scrollDOM.getBoundingClientRect(), view.coordsAtPos(head)]
  const isShown = !!at && at.top >= box.top && at.bottom <= box.bottom
  const top = view.lineBlockAtHeight(box.top - view.documentTop).from
  await change()
  const room = view.scrollDOM.clientHeight - 2 * view.defaultLineHeight
  view.dispatch({ effects: isShown ? EditorView.scrollIntoView(head, { y: 'start', yMargin: Math.max(0, Math.min(at.top - box.top, room)) }) : EditorView.scrollIntoView(top, { y: 'start', yMargin: 0 }) })
  inSight(view)
}
/** Scroll the page to the text, when its reader had scrolled past it. */
export function inSight({ root }: EditorView): void {
  if (root instanceof ShadowRoot) root.host.scrollIntoView?.({ block: 'nearest' })
}
