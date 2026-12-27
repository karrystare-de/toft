// What a text shows with `![[name]]`: drawn under the line that says so, for the lines in sight.
// What that is, its page says (`Drawn`): this only knows where. It changes no letter of the text.
import { syntaxTree } from '@codemirror/language'
import { type Extension, StateEffect, StateField } from '@codemirror/state'
import { Decoration, type DecorationSet, type EditorView, ViewPlugin, type ViewUpdate, WidgetType } from '@codemirror/view'
import { seenIn } from './links'

export interface Drawn {
  /** Two with the same one look the same: the one that is there stays. */
  same: string
  make: () => HTMLElement
  /** What it is where other words stand on its line, for one that is another thing alone on a line. */
  between?: () => HTMLElement
}
/** What may stand before a link that is alone on its line: the signs of a list and a quote. */
const SIGNS = /^[\s>]*(?:(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?)*$/
/** What is known of the links of a text, each as it is written. */
export type Known = ReadonlyMap<string, Drawn>

export const draws = StateEffect.define<Known>()
const known = StateField.define<Known>({
  create: () => new Map(),
  update: (was, { effects }) => effects.reduce((now, effect) => (effect.is(draws) ? effect.value : now), was),
})

class Widget extends WidgetType {
  readonly drawn: Drawn
  readonly alone: boolean
  constructor(drawn: Drawn, alone: boolean) {
    super()
    this.drawn = drawn
    this.alone = alone || !drawn.between
  }
  override eq({ drawn, alone }: Widget): boolean { return drawn.same === this.drawn.same && alone === this.alone }
  override toDOM(view: EditorView): HTMLElement {
    // the space around it is in it: the editor doesn't see a margin, and its line numbers would be off
    const element = document.createElement('span')
    element.className = 'cm-shows'
    element.append(!this.alone && this.drawn.between ? this.drawn.between() : this.drawn.make())
    // a picture has its height once it is there
    for (const what of ['load', 'error']) element.addEventListener(what, () => view.requestMeasure(), true)
    return element
  }
}

/** Draws what the text shows; `sees` hears which links are in sight, whenever they change. */
export function embeds(sees: (links: string[]) => void): Extension {
  const plugin = ViewPlugin.fromClass(class {
    shown: DecorationSet = Decoration.none
    links = ''
    constructor(view: EditorView) { this.look(view) }
    update({ view, state, startState, docChanged, viewportChanged }: ViewUpdate) {
      if (docChanged || viewportChanged || syntaxTree(state) !== syntaxTree(startState) || state.field(known) !== startState.field(known)) this.look(view)
    }
    look(view: EditorView): void {
      const { doc } = view.state
      const now = view.state.field(known)
      const links = new Set<string>()
      const widgets = seenIn(view).flatMap(({ from, to, link, shows }) => {
        if (!shows) return []
        links.add(link)
        const drawn = now.get(link)
        if (!drawn) return []
        const line = doc.lineAt(from)
        const alone = SIGNS.test(line.text.slice(0, from - line.from)) && !line.text.slice(to - line.from).trim()
        return [Decoration.widget({ widget: new Widget(drawn, alone), side: 1 }).range(line.to)]
      })
      this.shown = Decoration.set(widgets, true)
      const said = [...links]
      if (said.join('\n') === this.links) return
      this.links = said.join('\n')
      sees(said)
    }
  }, { decorations: ({ shown }) => shown })
  return [known, plugin]
}
