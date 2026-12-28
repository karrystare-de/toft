// Going to a place in a text, so that its reader sees it. Every way there is by this one function, the
// place that a hit showed as well as a heading. What stays over the page as it scrolls is said in one place,
// `--over` in `style.css`: the `scroll-margin` of `.editor` goes by it, and the text's own (`clearOfPage`).
import type { Extension } from '@codemirror/state'
import { EditorView } from '@codemirror/view'

const NEAR = 10 // px between a line and what it has to be clear of
/** What the page around the text in `box` does as the text scrolls. In a low window, or a narrow one, the page
 * scrolls too, and the upper lines of the text go under what stays over it: the line of the cursor stops clear of
 * that. And a jump leaves the page where it is. CodeMirror brings the line to the top of the text, and what the
 * text can't go of that, near its end, the page has to: the line came to the top of the window, under the
 * header, with the text gone above it. So the page goes back, and only as far as the line needs to show. */
export function clearOfPage(box: HTMLElement): Extension {
  const clearOf = () => {
    const over = Number.parseFloat(getComputedStyle(box).getPropertyValue('--over')) || 0
    return (box.closest('.beside-page')?.getBoundingClientRect().top ?? 0) + over + NEAR
  }
  return [
    EditorView.coveredMargins.of(() => ({ elt: box, top: clearOf() })),
    EditorView.scrollHandler.of((view, { head }, { y }) => {
      if (y === 'nearest') return false // that is no further than it must
      const around = [...scrollersOf(box)].map((one) => ({ one, top: one.scrollTop }))
      view.requestMeasure({
        read() {
          for (const { one, top } of around) one.scrollTop = top
          const at = view.coordsAtPos(head)
          if (!at) return
          let by = Math.min(0, at.top - clearOf()) || Math.max(0, at.bottom + NEAR - window.innerHeight)
          for (const { one } of around) {
            const was = one.scrollTop
            one.scrollTop += by
            by -= one.scrollTop - was
          }
        },
      })
      return false
    }),
  ]
}
/** What can scroll around `box`, from the nearest on. */
function* scrollersOf(box: HTMLElement): Iterable<Element> {
  for (let one = box.parentElement; one; one = one.parentElement) {
    if (one === document.documentElement || /auto|scroll/.test(getComputedStyle(one).overflowY)) yield one
  }
}

/** Put the cursor at `at`, with its line in the middle of the text. Or, `at` a `heading`, with that at the top and
 * the cursor behind its words: before its `##` the first letter that is typed would make it none. */
export function goAnd(view: EditorView, at: number, heading = false): void {
  view.dispatch({ selection: { anchor: heading ? view.state.doc.lineAt(at).to : at }, effects: EditorView.scrollIntoView(at, heading ? { y: 'start', yMargin: 0 } : { y: 'center' }) })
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
