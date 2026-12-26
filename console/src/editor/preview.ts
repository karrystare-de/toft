// How a text shows formatted while it is written: the signs of its Markdown are left out of sight, but
// for those of the line that the cursor is in (`near.ts`). It is a look, and changes no letter: what is
// copied, found and kept is the text with all its signs. Only the lines in sight are dressed.
import { syntaxTree } from '@codemirror/language'
import { type EditorState, type Extension, Facet, type Range } from '@codemirror/state'
import { Decoration, type DecorationSet, EditorView, ViewPlugin, type ViewUpdate, WidgetType } from '@codemirror/view'
import type { SyntaxNodeRef } from '@lezer/common'
import { visible } from '../text'
import { type Copies, CopyButton, sqlIn } from './code'
import { seenIn } from './links'
import { barePartsOf, isBare, nearChanged, nearness, type Part } from './near'
import { picked } from './picked'
import { Box } from './ticks'
import { cellsOf, type Column, columnsOf, type Table, tableOf } from './tables'

const hidden = Decoration.replace({ hides: true })
const marks = new Map<string, Decoration>()
/** What is no word of a language: the browser's spelling has nothing to say of it. */
const NO_WORDS = { spellcheck: 'false' }
const mark = (name: string, attributes?: Record<string, string>): Decoration => {
  let one = marks.get(name)
  if (!one) marks.set(name, one = Decoration.mark({ class: name, attributes }))
  return one
}
const lines = new Map<string, Decoration>()
const lineAs = (name: string): Decoration => {
  let one = lines.get(name)
  if (!one) lines.set(name, one = Decoration.line({ class: name, attributes: name.startsWith('cm-code') ? NO_WORDS : undefined }))
  return one
}

const cellAs = (side: string, wide: number, least: number): Decoration => {
  const name = `cm-cell${side && ` is-${side}`}`
  const id = `${name} ${wide} ${least}`
  let one = marks.get(id)
  if (!one) marks.set(id, one = Decoration.mark({ class: name, attributes: { style: `width: ${wide}ch; min-width: ${least}ch` } }))
  return one
}

/** A picture that is of another address: the page asks no other computer for it. */
class Elsewhere extends WidgetType {
  readonly said: string
  readonly address: string
  constructor(said: string, address: string) {
    super()
    this.said = said
    this.address = address
  }
  override eq(other: Elsewhere): boolean { return other.said === this.said && other.address === this.address }
  override toDOM(): HTMLElement {
    const element = document.createElement('span')
    element.className = 'cm-elsewhere'
    element.title = visible(this.address)
    element.textContent = `${visible(this.said) || 'A picture'} (a picture at another address: toft does not load it)`
    return element
  }
}

/** The boxes that GitHub's Markdown knows: a quote whose first line is `[!NOTE]`, alone. Any other word there
 * is a quote's, and shows as it was typed. */
const CALLOUTS: Record<string, string> = { note: 'Note', tip: 'Tip', important: 'Important', warning: 'Warning', caution: 'Caution' }
const calloutOf = (line: string): string | null => {
  const [, kind = ''] = /^(?:[ \t]*>)+[ \t]*\[!([a-z]+)\][ \t]*$/i.exec(line) ?? []
  return Object.hasOwn(CALLOUTS, kind.toLowerCase()) ? kind.toLowerCase() : null
}
/** Its name, in place of `[!NOTE]`. */
class Named extends WidgetType {
  readonly name: string
  constructor(name: string) {
    super()
    this.name = name
  }
  override eq({ name }: Named): boolean { return name === this.name }
  override toDOM(): HTMLElement {
    const element = document.createElement('b')
    element.className = 'cm-callout-name'
    element.textContent = this.name
    return element
  }
  override ignoreEvent(): boolean { return false } // a click on it is one in its line
}

/** Who copies a block of code, when the page does. */
const copying = Facet.define<Copies, Copies | undefined>({ combine: ([one]) => one })

interface Dressing {
  state: EditorState
  bare: readonly Part[]
  add: (range: Range<Decoration>) => void
  /** Leaves `from` to `to` out of sight, when its line is not bare. */
  hide: (from: number, to: number) => void
  tables: Map<number, { table: Table; columns: Column[] }>
}

/** The space after a sign goes with it. */
const past = ({ doc }: EditorState, at: number, most = 1): number => {
  const line = doc.lineAt(at)
  let to = at
  while (to < line.to && to - at < most && /[ \t]/.test(line.text[to - line.from] ?? '')) to += 1
  return to
}
/** Each line of `node` that is in sight. */
function* linesOf({ doc }: EditorState, node: Part, seen: Part) {
  for (let at = Math.max(node.from, seen.from); at <= Math.min(node.to, seen.to);) {
    const line = doc.lineAt(at)
    yield line
    at = line.to + 1
  }
}

function dress(node: SyntaxNodeRef, seen: Part, on: Dressing): boolean | undefined {
  const { state, bare, add, hide } = on
  const { doc } = state
  const { name, from, to } = node
  switch (name) {
    case 'HeaderMark': {
      const parent = node.node.parent
      if (!parent?.name.startsWith('ATX')) return
      if (from === parent.from) return hide(from, past(state, to, Infinity)), undefined
      let start = from
      while (/[ \t]/.test(doc.sliceString(start - 1, start))) start -= 1
      return hide(start, to), undefined
    }
    case 'EmphasisMark': case 'StrikethroughMark':
      return hide(from, to), undefined
    case 'InlineCode': {
      add(mark('cm-code-word', NO_WORDS).range(from, to))
      return
    }
    case 'CodeMark':
      return hide(from, to), undefined
    case 'Escape':
      return hide(from, from + 1), undefined
    case 'Link': {
      const url = node.node.getChild('URL')
      const [open, close] = node.node.getChildren('LinkMark')
      if (!url || !open || !close) return // it may be words in brackets
      hide(open.from, open.to)
      hide(close.from, to)
      if (open.to < close.from) add(Decoration.mark({ class: 'cm-address', attributes: { title: visible(doc.sliceString(url.from, url.to)) } }).range(open.to, close.from))
      return
    }
    case 'URL':
      add(mark('cm-url', NO_WORDS).range(from, to))
      return
    case 'Autolink':
      for (const sign of node.node.getChildren('LinkMark')) hide(sign.from, sign.to)
      return
    case 'Image': {
      const url = node.node.getChild('URL')
      const [open, close] = node.node.getChildren('LinkMark')
      if (!url || !open || !close || isBare(bare, from, to) || doc.lineAt(from).to < to) return
      add(Decoration.replace({ hides: true, widget: new Elsewhere(doc.sliceString(open.to, close.from), doc.sliceString(url.from, url.to)) }).range(from, to))
      return false
    }
    case 'Blockquote': {
      const begins = doc.lineAt(from)
      const kind = calloutOf(begins.text)
      const sign = begins.text.indexOf('[') + begins.from
      if (kind && !isBare(bare, from)) add(Decoration.replace({ hides: true, widget: new Named(CALLOUTS[kind] ?? '') }).range(sign, begins.from + begins.text.trimEnd().length))
      for (const line of linesOf(state, node, seen)) add(lineAs(kind ? `cm-quote cm-callout is-${kind}` : 'cm-quote').range(line.from))
      return
    }
    case 'QuoteMark':
      return hide(from, past(state, to)), undefined
    case 'ListMark': {
      const item = node.node.parent
      if (item?.parent?.name !== 'BulletList') return
      if (item.getChild('Task')) hide(from, past(state, to))
      else add(mark(isBare(bare, from) ? 'cm-sign' : 'cm-bullet').range(from, to))
      return
    }
    case 'Task': {
      const isDone = doc.sliceString(from + 1, from + 2) !== ' '
      const words = Math.min(from + 4, to)
      if (!isBare(bare, from)) add(Decoration.replace({ hides: true, widget: new Box(isDone, visible(doc.sliceString(words, to)).trim() || 'A line', state.readOnly) }).range(from, from + 3))
      if (isDone && words < to) add(mark('cm-done').range(words, to))
      return
    }
    case 'HorizontalRule':
      add(lineAs(isBare(bare, from) ? 'cm-rule is-bare' : 'cm-rule').range(doc.lineAt(from).from))
      return
    case 'FencedCode': case 'CodeBlock': {
      const [first, last] = [doc.lineAt(from).from, doc.lineAt(to).from]
      for (const line of linesOf(state, node, seen)) {
        add(lineAs(`cm-code${line.from === first ? ' is-first' : ''}${line.from === last ? ' is-last' : ''}`).range(line.from))
      }
      if (name === 'CodeBlock') return false
      for (const sign of node.node.getChildren('CodeMark')) hide(sign.from, sign.to)
      for (const sign of node.node.getChildren('QuoteMark')) hide(sign.from, past(state, sign.to))
      for (const piece of sqlIn(state, node.node)) add(mark(`sql-${piece.kind}`).range(piece.from, piece.to))
      const copies = state.facet(copying)
      if (copies) add(Decoration.widget({ widget: new CopyButton(copies), side: 1, class: 'cm-copy' }).range(doc.lineAt(from).to))
      return false // what is in it is code, and nothing of Markdown
    }
    case 'Table': {
      dressTable(node, seen, on)
      return
    }
  }
}
function dressTable(node: SyntaxNodeRef, seen: Part, { state, bare, add, tables }: Dressing): void {
  let known = tables.get(node.from)
  if (!known) {
    const table = tableOf(state, node.node)
    tables.set(node.from, known = { table, columns: columnsOf(state, table) })
  }
  const { table: { first, last, starts, sides }, columns } = known
  for (const line of linesOf(state, node, seen)) {
    const here = isBare(bare, line.from, line.to)
    const row = line.number === first ? ' is-head' : line.number === first + 1 ? ' is-rule' : line.number === last ? ' is-last' : ''
    add(lineAs(`cm-row${row}${here ? ' is-bare' : ''}`).range(line.from))
    const cells = cellsOf(line.text, starts[line.number - first])
    cells.forEach(({ start, from, to }, at) => {
      const begin = at ? start : 0
      const end = at === cells.length - 1 ? line.text.length : to
      if (from > start) add(mark('cm-bar').range(line.from + from - 1, line.from + from))
      if (end > to) add(mark('cm-bar').range(line.from + to, line.from + end))
      const { wide, word } = columns[at] ?? { wide: 3, word: 3 }
      if (end > begin) add(cellAs(sides[at] ?? '', wide + 3, word + 3).range(line.from + begin, line.from + end))
    })
  }
}

/** How much of a `[[name|words]]` is before its words. */
const said = (link: string): number => {
  const [before] = /^(?:[^\\|]|\\[^|])*\\?\|(?=\s*\S)/.exec(link) ?? ['']
  return before.length
}

const shown = ViewPlugin.fromClass(class {
  marks: DecorationSet = Decoration.none
  outer: DecorationSet = Decoration.none
  /** Whether an input method makes a word: the browser counts where it is in the lines as they are, so none
   * changes its look before it is done. With the row under a table's head taken out, no line is a row. */
  composes = false
  late = false
  timer: number | undefined
  constructor(view: EditorView) { this.look(view) }
  update({ view, state, startState, changes, docChanged, viewportChanged }: ViewUpdate) {
    if (this.composes) {
      this.late = true
      this.marks = this.marks.map(changes)
      this.outer = this.outer.map(changes)
    } else if (this.late || docChanged || viewportChanged || syntaxTree(state) !== syntaxTree(startState) || state.readOnly !== startState.readOnly || nearChanged(startState, state)) this.look(view)
  }
  /** The word is in the text a moment after its end. */
  done(view: EditorView): void {
    this.composes = false
    clearTimeout(this.timer)
    this.timer = window.setTimeout(() => { if (this.late && !this.composes) view.dispatch({}) })
  }
  destroy(): void { clearTimeout(this.timer) }
  look(view: EditorView): void {
    this.late = false
    const { state, visibleRanges } = view
    const bare = barePartsOf(state)
    const found: Range<Decoration>[] = []
    const cells: Range<Decoration>[] = []
    const done = new Set<string>()
    const add = (range: Range<Decoration>) => {
      const its = range.value.spec as { class?: string }
      const id = `${range.from} ${range.to} ${its.class ?? ''}`
      if (done.has(id)) return
      done.add(id)
      ;(its.class?.startsWith('cm-cell') ? cells : found).push(range)
    }
    const hide = (from: number, to: number) => {
      if (from < to && !isBare(bare, from, to) && state.doc.lineAt(from).to >= to) add(hidden.range(from, to))
    }
    const on: Dressing = { state, bare, add, hide, tables: new Map() }
    for (const seen of visibleRanges) syntaxTree(state).iterate({ ...seen, enter: (node) => dress(node, seen, on) })
    for (const { from, to, link, shows } of seenIn(view)) {
      const words = shows ? 0 : said(link) // a file's name stays whole
      hide(from, from + (shows ? 3 : 2) + words)
      hide(to - 2, to)
    }
    this.marks = Decoration.set(found, true)
    this.outer = Decoration.set(cells, true)
  }
}, {
  decorations: ({ marks }) => marks,
  eventObservers: { compositionstart() { this.composes = true }, compositionend(_event, view) { this.done(view) } },
  provide: (plugin) => EditorView.outerDecorations.of((view) => view.plugin(plugin)?.outer ?? Decoration.none),
})

/** Where the signs end that are left out of sight from `at` on; null when none are. */
export function hiddenTo(view: EditorView, at: number): number | null {
  let end: number | null = null
  view.plugin(shown)?.marks.between(at, at, (from, to, { spec }) => { if (from === at && 'hides' in spec) end = to })
  return end
}

export const preview = (copies?: Copies): Extension => [nearness(), copies ? copying.of(copies) : [], picked, shown]
