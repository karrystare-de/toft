// The `[[links]]` of a text: they look like links, and one is followed with Ctrl+Enter, the cursor
// in it, or with Ctrl and a click. What each names is the server's to say (`toft.core.mentions`
// has the whole grammar): this only knows where one is.
import { ensureSyntaxTree, syntaxTree } from '@codemirror/language'
import type { EditorState, Extension } from '@codemirror/state'
import { Decoration, type DecorationSet, type EditorView, EditorView as Views, keymap, ViewPlugin, type ViewUpdate } from '@codemirror/view'

const LONGEST = 1000 // characters between the brackets, as on the server
// an escaped sign, which is no link's start, or a link: its brackets, and what is between them
const LINK = /\\[!-/:-@[-`{-~]|\[\[(?!\[)((?:[^[\]\\]|\\.|\[(?!\[)|\](?!\])){1,1000})\]\]/g
const CODE = new Set(['InlineCode', 'FencedCode', 'CodeBlock'])
const WAIT_MS = 1000 // for a text of megabytes to be read as far as where a link is followed
type Tree = ReturnType<typeof syntaxTree>

interface Link { from: number; to: number; target: string }

/** Whether the text is code at `at`, or not known to be none: the editor reads a long text bit by
 * bit, after it shows it, and `tree` is what it has read. */
function isCode(tree: Tree, at: number): boolean {
  if (at >= tree.length) return true
  for (let node: { name: string; parent: unknown } | null = tree.resolveInner(at, 1); node; node = node.parent as typeof node) {
    if (CODE.has(node.name)) return true
  }
  return false
}
/** The links that touch what is from `from` to `to`, which are in one line. */
function* linksIn(state: EditorState, from: number, to: number, tree = syntaxTree(state)): Generator<Link> {
  const line = state.doc.lineAt(from)
  const start = Math.max(line.from, from - LONGEST - 4) // of a very long line no more than this
  const text = state.doc.sliceString(start, Math.min(line.to, to + LONGEST + 4))
  if (!text.includes('[[')) return
  for (const { 0: whole, 1: target, index } of text.matchAll(LINK)) {
    const at = { from: start + index, to: start + index + whole.length }
    if (target !== undefined && at.to >= from && at.from <= to && !isCode(tree, at.from)) yield { ...at, target }
  }
}
/** What the link at `at` has between its brackets; null when none is there. */
export function linkAt(state: EditorState, at: number): string | null {
  const read = ensureSyntaxTree(state, state.doc.lineAt(at).to, WAIT_MS)
  for (const { target } of linksIn(state, at, at, read ?? undefined)) return target
  return null
}

const mark = Decoration.mark({ class: 'cm-mention', attributes: { title: 'Ctrl+Enter or Ctrl+click opens it' } })
function marksIn({ state, visibleRanges }: EditorView): DecorationSet {
  const found = new Map<number, Link>()
  for (const { from, to } of visibleRanges) {
    for (let at = from; at <= to;) {
      const line = state.doc.lineAt(at)
      for (const link of linksIn(state, at, Math.min(line.to, to))) found.set(link.from, link)
      at = line.to + 1
    }
  }
  return Decoration.set([...found.values()].map(({ from, to }) => mark.range(from, to)), true)
}
const shown = ViewPlugin.fromClass(class {
  marks: DecorationSet
  constructor(view: EditorView) { this.marks = marksIn(view) }
  update({ view, state, startState, docChanged, viewportChanged }: ViewUpdate) {
    if (docChanged || viewportChanged || syntaxTree(state) !== syntaxTree(startState)) this.marks = marksIn(view)
  }
}, { decorations: ({ marks }) => marks })

/** Shows the links. `follow` gets what one that is followed has between its brackets, or null
 * for Ctrl+Enter outside of all. */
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
