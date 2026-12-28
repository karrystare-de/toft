// The outline of a text while it is read and written (`heads.ts`): it tells the page the headings, and which
// of them the reader is under. It moves nothing by itself: it says, and `goAnd` goes.
import type { Extension } from '@codemirror/state'
import { type EditorView, type PluginValue, ViewPlugin, type ViewUpdate } from '@codemirror/view'
import { type Head, headsOf, type Outlined, partAt } from './heads'

const RESTS = 300 // ms after the last letter: the headings of a long text are not read at each
export interface Outline {
  extension: Extension
  /** Where the heading starts that was said as the one at `nth`, whatever was typed since. */
  placeOf: (nth: number) => number | null
}
/** `hears`: what the outline is, at first and whenever it changes. */
export function outline(hears: (now: Outlined) => void): Outline {
  let places: number[] = []
  const extension = ViewPlugin.fromClass(class implements PluginValue {
    readonly view: EditorView
    heads: readonly Head[] | null = null
    now = -1
    rests: ReturnType<typeof setTimeout> | undefined
    readonly look = (): void => this.view.requestMeasure({ key: this, read: () => this.under(), write: (now) => { this.say(now) } })
    constructor(view: EditorView) {
      this.view = view
      this.read()
      view.scrollDOM.addEventListener('scroll', this.look, { passive: true })
    }
    update({ docChanged, changes, selectionSet, geometryChanged }: ViewUpdate): void {
      if (docChanged) {
        places = places.map((at) => changes.mapPos(at, 1))
        clearTimeout(this.rests)
        this.rests = setTimeout(() => { this.read() }, RESTS)
      }
      if (docChanged || selectionSet || geometryChanged) this.look()
    }
    read(): void {
      const { doc, selection: { main: { head } } } = this.view.state
      const found = headsOf(doc.iterLines())
      places = found.map(({ at }) => at)
      const heads = found.map(({ said, depth }) => ({ said, depth }))
      const was = this.heads
      if (heads.length !== was?.length || heads.some(({ said, depth }, at) => said !== was[at]?.said || depth !== was[at].depth)) {
        this.heads = heads
        this.now = partAt(places, head, { from: 0, to: doc.length })
        hears({ heads, now: this.now })
      }
      this.look()
    }
    under(): number {
      const { view } = this
      const { top, bottom } = view.scrollDOM.getBoundingClientRect()
      const lineAt = (height: number) => view.lineBlockAtHeight(height - view.documentTop)
      const { doc, selection } = view.state
      // one that has no room yet shows none of its lines, and its reader is where the cursor is
      const sight = bottom > top ? { from: lineAt(top).from, to: lineAt(bottom).to } : { from: 0, to: doc.length }
      return partAt(places, selection.main.head, sight)
    }
    say(now: number): void {
      if (now === this.now) return
      this.now = now
      hears({ heads: this.heads ?? [], now })
    }
    destroy(): void {
      clearTimeout(this.rests)
      this.view.scrollDOM.removeEventListener('scroll', this.look)
    }
  })
  return { extension, placeOf: (nth) => places[nth] ?? null }
}
