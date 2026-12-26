// Ctrl+B and Ctrl+I: the picked words are bold, or in italics, and again they are not. What is written
// is Markdown's own sign around the words of each line, so nothing shows that is not in the text.
import { isolateHistory } from '@codemirror/commands'
import { ensureSyntaxTree } from '@codemirror/language'
import type { ChangeSpec, EditorState, Line } from '@codemirror/state'
import type { Command } from '@codemirror/view'
import type { SyntaxNode, Tree } from '@lezer/common'
import { linksIn } from './links'
import { leadOf, lengthOf } from './lists'
import { cellsOf, tableAt } from './tables'

const SOON = 100 // ms to wait for what a long text is
interface Kind { node: string; sign: string; other: string }
const BOLD: Kind = { node: 'StrongEmphasis', sign: '**', other: 'Emphasis' }
const ITALIC: Kind = { node: 'Emphasis', sign: '*', other: 'StrongEmphasis' }
interface Span { from: number; to: number }

/** What is one thing: a sign in it would be a letter of it, or break it. */
const WHOLE = new Set(['InlineCode', 'Image', 'Autolink', 'URL', 'HTMLTag', 'Escape', 'Entity'])
const PARTED = new Set([...WHOLE, 'Link', 'Strikethrough'])
const NO_WORDS = new Set(['FencedCode', 'CodeBlock', 'HTMLBlock', 'CommentBlock', 'HorizontalRule', 'LinkReference'])
const ONLY_SIGNS = new Set(['TableDelimiter', 'HeaderMark'])

function isNoWords(tree: Tree, at: number, side: -1 | 1): boolean {
  let node: SyntaxNode | null = tree.resolveInner(at, side)
  if (ONLY_SIGNS.has(node.name)) return true
  for (; node; node = node.parent) if (NO_WORDS.has(node.name)) return true
  return false
}
/** `span` without the space at its ends; null when there is nothing else in it. */
function trimmed({ doc }: EditorState, { from, to }: Span): Span | null {
  const text = doc.sliceString(from, to)
  const words = text.trim()
  if (!words) return null
  const start = from + text.length - text.trimStart().length
  return { from: start, to: start + words.length }
}
/** The words of a line that are in `span`: behind the signs it begins with, and those of each cell. */
function wordsIn(state: EditorState, tree: Tree, line: Line, span: Span): Span[] {
  const lead = lengthOf(leadOf(line.text))
  const heading = /^ {0,3}#{1,6}[ \t]+/.exec(line.text.slice(lead))?.[0].length ?? 0
  const table = tableAt(state, line.from)
  const parts = table ? cellsOf(line.text, table.starts[line.number - table.first]).map(({ from, to, text }, at, all) => (
    { from: line.from + from, to: line.from + (at === all.length - 1 && line.text.endsWith('|') ? from + text.length + 1 : to) }
  )) : [{ from: line.from + lead + heading, to: line.to }]
  return parts.flatMap(({ from, to }) => {
    const [start, end] = [Math.max(from, span.from), Math.min(to, span.to)]
    const words = start < end ? trimmed(state, { from: start, to: end }) : null
    return words && !isNoWords(tree, words.from, 1) ? [words] : []
  })
}
/** The nodes of the kind `name` that `span` meets, also those that it only touches. */
function met(tree: Tree, { from, to }: Span, names: (name: string) => boolean): SyntaxNode[] {
  const found: SyntaxNode[] = []
  tree.iterate({ from, to, enter: (node) => { if (names(node.name)) found.push(node.node) } })
  return found
}
/** Its two signs. */
const signsOf = (node: SyntaxNode): [Span, Span] | null => {
  const [open, close] = [node.firstChild, node.lastChild]
  return open?.name === 'EmphasisMark' && close?.name === 'EmphasisMark' ? [open, close] : null
}

/** Whether every word of `span` is of the kind already. */
function isAll(state: EditorState, tree: Tree, kind: Kind, span: Span): boolean {
  const letters = state.sliceDoc(span.from, span.to).split('').map((letter) => /\s/.test(letter))
  const done = (part: Span) => { for (let at = Math.max(part.from, span.from); at < Math.min(part.to, span.to); at += 1) letters[at - span.from] = true }
  for (const node of met(tree, span, (name) => name === kind.node || name === 'EmphasisMark')) done(node)
  return letters.every(Boolean)
}

/** What is of the kind in `span` is not any more; what is before and after it in the same words is still. */
function off(state: EditorState, tree: Tree, kind: Kind, span: Span): ChangeSpec[] {
  return met(tree, span, (name) => name === kind.node).flatMap((node) => {
    const signs = signsOf(node)
    if (!signs || node.from >= span.to || node.to <= span.from) return []
    const [open, close] = signs
    const sign = state.sliceDoc(open.from, open.to)
    let { from, to } = span
    for (let was = -1; was !== to - from;) { // no link, code or words of the other kind are cut in two
      was = to - from
      for (const one of met(tree, { from, to }, (name) => name === kind.other || PARTED.has(name))) {
        if (one.from >= open.to && one.to <= close.from && one.from < to && one.to > from) [from, to] = [Math.min(from, one.from), Math.max(to, one.to)]
      }
    }
    const before = trimmed(state, { from: open.to, to: Math.max(from, open.to) })
    const after = trimmed(state, { from: Math.min(to, close.from), to: close.from })
    return [before ? { from: before.to, insert: sign } : { from: open.from, to: open.to }, after ? { from: after.from, insert: sign } : { from: close.from, to: close.to }]
  })
}
/** All of `span` is of the kind, with what it breaks into: a link, code, words of the other kind. */
function on(state: EditorState, tree: Tree, kind: Kind, span: Span): ChangeSpec[] {
  let { from, to } = span
  const line = state.doc.lineAt(from)
  const links = [...linksIn(state, line.from, line.to)]
  const same = new Map<number, SyntaxNode>()
  for (let was = -1; was !== to - from;) {
    was = to - from
    const take = (node: Span) => { [from, to] = [Math.min(from, node.from), Math.max(to, node.to)] }
    for (const link of links) if (link.from < to && link.to > from) take(link)
    for (const node of met(tree, { from, to }, () => true)) {
      const inIt = node.from < to && node.to > from
      if (node.name === kind.node) { // also one that it only touches: a word may be of the kind in part
        same.set(node.from, node)
        take(node)
      } else if (inIt && WHOLE.has(node.name)) take(node)
      else if (inIt && node.name === 'Link') {
        const [open, close] = node.getChildren('LinkMark')
        if (!open || !close || from < open.to || to > close.from) take(node)
      } else if (inIt && (node.name === kind.other || node.name === 'Strikethrough')) {
        const [open, close] = [node.firstChild, node.lastChild]
        if (!open || !close || from < open.to || to > close.from) take(node)
      }
    }
  }
  const signs = [...same.values()].flatMap((node) => signsOf(node) ?? [])
  const keep = (at: Span) => state.sliceDoc(at.from, at.to) === kind.sign
  const first = signs.find((sign) => sign.from === from && keep(sign))
  const last = signs.find((sign) => sign.to === to && keep(sign))
  return [
    ...signs.filter((sign) => sign !== first && sign !== last).map(({ from, to }) => ({ from, to })),
    ...(first ? [] : [{ from, insert: kind.sign }]), ...(last ? [] : [{ from: to, insert: kind.sign }]),
  ]
}

/** With nothing picked, and the cursor in no word: signs for what is typed next, or the end of them. */
function atCursor(state: EditorState, tree: Tree, kind: Kind, at: number): { changes: ChangeSpec[]; cursor: number } | null {
  const { from, text } = state.doc.lineAt(at)
  const before = /\**$/.exec(text.slice(0, at - from))?.[0].length ?? 0
  const after = /^\**/.exec(text.slice(at - from))?.[0].length ?? 0
  const many = kind.sign.length
  if (before === after && before <= 3 && (before === 3 || before === many)) {
    return { changes: [{ from: at - many, to: at + many }], cursor: at - many }
  }
  for (let node: SyntaxNode | null = tree.resolveInner(at, 1), end = at; node; node = node.parent) {
    const close = signsOf(node)?.[1]
    if (close?.from !== end) continue
    end = close.to
    if (node.name === kind.node) return { changes: [], cursor: end }
  }
  if (isNoWords(tree, at, -1) || isNoWords(tree, at, 1) || met(tree, { from: at, to: at }, (name) => WHOLE.has(name)).some((node) => node.from < at && node.to > at)) return null
  return { changes: [{ from: at, insert: kind.sign + kind.sign }], cursor: at + many }
}

const turn = (kind: Kind): Command => (view) => {
  const { state } = view
  if (state.readOnly) return false
  const { main } = state.selection
  const tree = ensureSyntaxTree(state, state.doc.lineAt(main.to).to, SOON)
  if (!tree) return true
  const annotations = isolateHistory.of('full')
  const word = main.empty ? state.wordAt(main.head) : null
  const isIn = word && word.from < main.head && word.to > main.head
  if (main.empty && !isIn) {
    const now = atCursor(state, tree, kind, main.head)
    if (now) view.dispatch({ changes: now.changes, selection: { anchor: now.cursor }, scrollIntoView: true, annotations, userEvent: now.changes.length ? 'input.format' : 'select' })
    return true
  }
  const picked: Span = isIn ? word : main
  const words: Span[] = []
  for (let at = picked.from; at <= picked.to;) {
    const line = state.doc.lineAt(at)
    words.push(...wordsIn(state, tree, line, picked))
    at = line.to + 1
  }
  const [first, last] = [words[0], words.at(-1)]
  if (!first || !last) return true
  const isDone = words.every((span) => isAll(state, tree, kind, span))
  const changes = state.changes(isDone ? words.flatMap((span) => off(state, tree, kind, span)) : words.filter((span) => !isAll(state, tree, kind, span)).flatMap((span) => on(state, tree, kind, span)))
  const [start, end] = [changes.mapPos(first.from, 1), changes.mapPos(last.to, -1)]
  const [anchor, head] = main.empty ? [changes.mapPos(main.head), changes.mapPos(main.head)] : main.anchor > main.head ? [end, start] : [start, end]
  view.dispatch({ changes, selection: { anchor, head }, scrollIntoView: true, annotations, userEvent: 'input.format' })
  return true
}
export const bold = turn(BOLD)
export const italic = turn(ITALIC)
