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
}
/** What is known of the links of a text, each as it is written. */
export type Known = ReadonlyMap<string, Drawn>

export const draws = StateEffect.define<Known>()
const known = StateField.define<Known>({
  create: () => new Map(),
  update: (was, { effects }) => effects.reduce((now, effect) => (effect.is(draws) ? effect.value : now), was),
})

class Widget extends WidgetType {
  readonly drawn: Drawn
  constructor(drawn: Drawn) {
    super()
    this.drawn = drawn
  }
  override eq({ drawn }: Widget): boolean { return drawn.same === this.drawn.same }
  override toDOM(view: EditorView): HTMLElement {
    // the space around it is in it: the editor doesn't see a margin, and its line numbers would be off
    const element = document.createElement('span')
    element.className = 'cm-shows'
    element.append(this.drawn.make())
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
      const widgets = seenIn(view).flatMap(({ from, link, shows }) => {
        if (!shows) return []
        links.add(link)
        const drawn = now.get(link)
        return drawn ? [Decoration.widget({ widget: new Widget(drawn), side: 1 }).range(doc.lineAt(from).to)] : []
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
