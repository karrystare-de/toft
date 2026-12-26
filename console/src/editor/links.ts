// The `[[links]]` of a text: they look like links, and one is followed with Ctrl+Enter, the cursor
// in it, or with Ctrl and a click. What each names is the server's to say (`toft.core.mentions`
// has the whole grammar): this only knows where one is. `![[name]]`, which shows a file in the text
// (`embeds.ts`), is one too: it may mean another thing than `[[name]]`, so the `!` goes with it.
import { syntaxTree } from '@codemirror/language'
import type { EditorState, Extension } from '@codemirror/state'
import { Decoration, type DecorationSet, type EditorView, EditorView as Views, keymap, ViewPlugin, type ViewUpdate } from '@codemirror/view'

const LONGEST = 1000 // characters between the brackets, as on the server
// an escaped sign, which is no link's start, or a link: its brackets, what is between them, and
// whether a `!` is before it
const LINK = /\\[!-/:-@[-`{-~]|(!?)\[\[(?!\[)((?:[^[\]\\]|\\.|\[(?!\[)|\](?!\])){1,1000})\]\]/g
const CODE = new Set(['InlineCode', 'FencedCode', 'CodeBlock'])

interface Link {
  from: number
  to: number
  /** As the server is asked about it: what is between its brackets, or all of one that `shows`. */
  link: string
  shows: boolean
  sure: boolean // or it may be code
}

/** Whether the text is code at `at`; null when that is not known yet: the editor reads a long text
 * bit by bit, after it shows it. To wait for it could take minutes, as one line can. */
function isCode(state: EditorState, at: number): boolean | null {
  const tree = syntaxTree(state)
  if (at >= tree.length) return null
  for (let node: { name: string; parent: unknown } | null = tree.resolveInner(at, 1); node; node = node.parent as typeof node) {
    if (CODE.has(node.name)) return true
  }
  return false
}
/** The links that touch what is from `from` to `to`, which are in one line. */
export function* linksIn(state: EditorState, from: number, to: number): Generator<Link> {
  const line = state.doc.lineAt(from)
  const start = Math.max(line.from, from - LONGEST - 5) // of a very long line no more than this
  const text = state.doc.sliceString(start, Math.min(line.to, to + LONGEST + 4))
  if (!text.includes('[[')) return
  for (const { 0: whole, 1: mark, 2: target, index } of text.matchAll(LINK)) {
    const at = { from: start + index, to: start + index + whole.length }
    if (target === undefined || at.to < from || at.from > to) continue
    const code = isCode(state, at.to - target.length - 4) // at its brackets
    if (!code) yield { ...at, link: mark ? whole : target, shows: !!mark, sure: code === false }
  }
}
/** The link at `at` (`Link.link`); null when none is there. Whoever asks for what is not read yet
 * says that it is one. */
export function linkAt(state: EditorState, at: number): string | null {
  for (const { link } of linksIn(state, at, at)) return link
  return null
}
/** The links in sight, in order: none that may be code. */
export function seenIn({ state, visibleRanges }: EditorView): Link[] {
  const found = new Map<number, Link>()
  for (const { from, to } of visibleRanges) {
    for (let at = from; at <= to;) {
      const line = state.doc.lineAt(at)
      for (const link of linksIn(state, at, Math.min(line.to, to))) if (link.sure) found.set(link.from, link)
      at = line.to + 1
    }
  }
  return [...found.values()].sort((a, b) => a.from - b.from)
}

const mark = Decoration.mark({ class: 'cm-mention', attributes: { title: 'Ctrl+Enter or Ctrl+click opens it', spellcheck: 'false' } })
const marksIn = (view: EditorView): DecorationSet => Decoration.set(seenIn(view).map(({ from, to }) => mark.range(from, to)), true)
const shown = ViewPlugin.fromClass(class {
  marks: DecorationSet
  constructor(view: EditorView) { this.marks = marksIn(view) }
  update({ view, state, startState, docChanged, viewportChanged }: ViewUpdate) {
    if (docChanged || viewportChanged || syntaxTree(state) !== syntaxTree(startState)) this.marks = marksIn(view)
  }
}, { decorations: ({ marks }) => marks })

/** Shows the links. `follow` gets the one that is followed (`Link.link`), or null for Ctrl+Enter
 * outside of all. */
export function links(follow: (target: string | null) => void): Extension {
  const pressed = (event: MouseEvent, view: EditorView) => {
    if (event.button !== 0 || !(event.ctrlKey || event.metaKey) || !(event.target instanceof Element)) return null
    const link = event.target.closest('.cm-mention')
    return link && linkAt(view.state, view.posAtDOM(link) + 1)
  }
  return [
    shown,
    keymap.of([{ key: 'Mod-Enter', run: ({ state }) => { follow(linkAt(state, state.selection.main.head)); return true } }]),
    Views.domEventHandlers({
      mousedown: (event, view) => pressed(event, view) !== null, // the cursor stays where it is
      click(event, view) {
        const target = pressed(event, view)
        if (target !== null) follow(target)
        return target !== null
      },
    }),
  ]
}
