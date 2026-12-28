// Going to a place in a text, so that its reader sees it. Every way there is by this one function, the
// place that a hit showed as well as a heading: what stays at the top of the page as it scrolls, over the
// text, is said in one place, the `scroll-margin` of `.editor` in `style.css`.
import { EditorView } from '@codemirror/view'

/** Put the cursor at `at`, with its line in the middle of the text, or at its top: `heading`. */
export function goAnd(view: EditorView, at: number, heading = false): void {
  view.dispatch({ selection: { anchor: at }, effects: EditorView.scrollIntoView(at, heading ? { y: 'start', yMargin: 0 } : { y: 'center' }) })
  inSight(view)
  holdPage(view)
}
/** To be called as `view` was told to scroll to a place: it does so a frame later, and where its own box goes no
 * further it scrolls the page by the rest, so that a heading near the end, or one that is at its top already,
 * would stand at the top of the window under the header. The page stays where it is now, unless the cursor is
 * below the window then. */
export function holdPage(view: EditorView): void {
  const { root } = view
  if (!(root instanceof ShadowRoot)) return
  const around: [box: Element, top: number][] = []
  for (let box = root.host.parentElement; box; box = box.parentElement) around.push([box, box.scrollTop])
  requestAnimationFrame(() => {
    if (!root.host.isConnected) return
    for (const [box, top] of around) if (box.scrollTop !== top) box.scrollTop = top
    if ((view.coordsAtPos(view.state.selection.main.head)?.bottom ?? 0) > window.innerHeight) inSight(view)
  })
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
  holdPage(view)
}
/** Scroll the page to the text, when its reader had scrolled past it. */
export function inSight({ root }: EditorView): void {
  if (root instanceof ShadowRoot) root.host.scrollIntoView?.({ block: 'nearest' })
}
