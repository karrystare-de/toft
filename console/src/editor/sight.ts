// Going to a place in a text, so that its reader sees it. Every way there is by this one function, the
// place that a hit showed as well as a heading: what stays at the top of the page as it scrolls, over the
// text, is said in one place, the `scroll-margin` of `.editor` in `style.css`.
import { EditorView } from '@codemirror/view'

/** Put the cursor at `at`, with its line in the middle of the text, or at its top: `heading`. */
export function goAnd(view: EditorView, at: number, heading = false): void {
  view.dispatch({ selection: { anchor: at }, effects: EditorView.scrollIntoView(at, heading ? { y: 'start', yMargin: 0 } : { y: 'center' }) })
  inSight(view)
}
/** Scroll the page to the text, when its reader had scrolled past it. */
export function inSight({ root }: EditorView): void {
  if (root instanceof ShadowRoot) root.host.scrollIntoView?.({ block: 'nearest' })
}
