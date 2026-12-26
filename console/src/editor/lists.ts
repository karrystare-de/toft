// What Enter does in Markdown: a line of a list, of a checklist or of a quote goes on in the next one,
// and an empty one ends it, a level at a time. Shift+Enter is a new line and nothing more, as Enter is
// everywhere else. No other line changes: the numbers after a new one stay as they were typed.
import { insertNewline } from '@codemirror/commands'
import { ensureSyntaxTree, syntaxTree } from '@codemirror/language'
import { EditorSelection, type EditorState, type Line, type SelectionRange } from '@codemirror/state'
import type { Command } from '@codemirror/view'
import type { Tree } from '@lezer/common'

const SOON = 100 // ms to wait for what a long text is, before Enter is a new line and nothing more

/** What a line begins with: `> > `, then `  1. [ ] `, each as it was typed. */
export interface Lead {
  quote: string
  indent: string
  mark: string
  /** The space behind the mark. */
  gap: string
  box: string
}
const LEAD = /^((?:[ \t]*>)*(?:(?<=>)[ \t](?=[^ \t]|$))?)([ \t]*)(?:([-+*]|\d{1,9}[.)])([ \t]+)(\[[ xX]\][ \t]+)?)?/
export function leadOf(text: string): Lead {
  const [, quote = '', indent = '', mark = '', gap = '', box = ''] = LEAD.exec(text) ?? []
  return { quote, indent, mark, gap, box }
}
export const lengthOf = ({ quote, indent, mark, gap, box }: Lead) => quote.length + indent.length + mark.length + gap.length + box.length

/** What the next line begins with. */
function nextOf({ indent, mark, gap, box }: Lead): string {
  const number = Number.parseInt(mark)
  const next = Number.isNaN(number) || number >= 999_999_999 ? mark : String(number + 1).padStart(mark.length - 1, '0') + mark.slice(-1)
  return indent + next + gap + box.replace(/[xX]/, ' ')
}
const within = (tree: Tree, at: number, names: readonly string[]): boolean => {
  for (let node: { name: string; parent: unknown } | null = tree.resolveInner(at, -1); node; node = node.parent as typeof node) {
    if (names.includes(node.name)) return true
  }
  return false
}
const CODE = ['FencedCode', 'CodeBlock']
/** Whether what is typed at `at` is code: in a block of it, or between its signs in a line. */
export const isCode = (state: EditorState, at: number): boolean => within(syntaxTree(state), at, [...CODE, 'InlineCode'])
/** Whether the sign that a line begins with makes a list: a year at the start of a line may not. */
function isMark(tree: Tree, at: number): boolean {
  let is = false
  tree.iterate({ from: at, to: at + 1, enter: ({ name, from }) => { is ||= name === 'ListMark' && from === at } })
  return is
}
const widthOf = (indent: string) => [...indent].reduce((wide, one) => (one === '\t' ? wide + 4 - (wide % 4) : wide + 1), 0)
/** The nearest line above that an item of `line`'s list stands in: one whose sign is further left. */
function above(state: EditorState, tree: Tree, line: Line, lead: Lead): Lead | null {
  for (let no = line.number - 1; no > 0; no -= 1) {
    const { from, text } = state.doc.line(no)
    const other = leadOf(text)
    if (other.quote.trim() !== lead.quote.trim()) return null
    if (other.mark && isMark(tree, from + other.quote.length + other.indent.length) && widthOf(other.indent) < widthOf(lead.indent)) return other
    if (!other.mark && text.slice(other.quote.length).trim() && !other.indent) return null // a line of its own: the list is over
  }
  return null
}

/** What becomes of the line that `range` begins in: `from` to `to` goes, and `insert` comes. */
function enter(state: EditorState, tree: Tree, { from, to, empty }: SelectionRange): { from: number; to: number; insert: string } {
  const line = state.doc.lineAt(from)
  const lead = leadOf(line.text)
  const column = from - line.from
  const signs = line.from + lead.quote.length + lead.indent.length
  if (within(tree, from, CODE)) {
    // a fence may begin behind the sign of a list: what is in it stands below the words
    const inside = `${lead.indent}${lead.mark}${lead.gap}`.replace(/\S/g, ' ')
    const kept = column < lead.quote.length + lead.indent.length ? '' : lead.mark && !isMark(tree, signs) ? lead.quote + lead.indent : lead.quote + inside
    return { from, to, insert: `\n${kept}` }
  }
  if (lead.mark && !isMark(tree, signs)) lead.mark = lead.gap = lead.box = ''
  if (!lead.mark) lead.indent = ''
  if (column < lengthOf(lead)) return { from, to, insert: column < lead.quote.length ? '\n' : `\n${lead.quote}` }
  if (!(empty && !line.text.slice(lengthOf(lead)).trim())) return { from, to, insert: `\n${lead.quote}${lead.mark && nextOf(lead)}` }
  // an empty one ends: it is one of the list that this list stands in, then a line of the quote, then a line
  if (lead.mark) {
    const outer = above(state, tree, line, lead)
    return { from: line.from + lead.quote.length, to: line.to, insert: outer ? nextOf(outer) : '' }
  }
  if (!lead.quote) return { from, to, insert: '\n' }
  return { from: line.from, to: line.to, insert: lead.quote.replace(/[ \t]*>[ \t]?$/, (sign) => (sign.length < lead.quote.length && /[ \t]$/.test(sign) ? ' ' : '')) }
}

export const goOn: Command = (view) => {
  const { state } = view
  if (state.readOnly) return false
  const tree = ensureSyntaxTree(state, state.doc.lineAt(state.selection.main.to).to, SOON)
  if (!tree) return insertNewline(view)
  const change = state.changeByRange((range) => {
    const { from, to, insert } = enter(state, tree, range)
    const text = state.toText(insert)
    return { changes: { from, to, insert: text }, range: EditorSelection.cursor(from + text.length) }
  })
  view.dispatch(state.update(change, { scrollIntoView: true, userEvent: 'input' }))
  return true
}
