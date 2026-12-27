// A text as it is read, on paper: its Markdown as headings, lists, tables and code, all of it and not
// only what is in sight. It is made anew from the tree that the editor reads the text by, so a printed
// document says what the page shows. Every word goes in as text. A link leads to the web or to mail, or
// it is words; a picture at another address is said, and not asked for.
import { forceParsing, syntaxTree } from '@codemirror/language'
import type { EditorState } from '@codemirror/state'
import type { EditorView } from '@codemirror/view'
import type { SyntaxNode } from '@lezer/common'
import { visible } from '../text'
import { linksIn } from './links'
import { CALLOUTS, calloutOf, wordsFrom } from './preview'
import { cellsOf, tableOf } from './tables'

/** What the page draws in place of a part of the text; null leaves its words. */
export interface Pictures {
  /** What `![[a link]]` shows. */
  shows: (link: string) => HTMLElement | null
  /** A diagram, by its text. */
  draws: (text: string) => HTMLElement | null
}
/** A text for paper, and what the paper says of itself: what is left out, and what is not laid out. */
export interface Read { text: DocumentFragment; notes: string[] }
const PATIENCE = 5000 // ms to read all of the text as Markdown
const DEEPEST = 500 // blocks and signs in each other: each is a call in a call here
const BEGINS = 40 // letters of a comment, to find it by
const DIAGRAM = 'mermaid'

/** A part of the text that is one thing, whatever Markdown makes of the signs in it. */
interface Apart { from: number; to: number; make: () => Node | null }
/** `apart`: in the order of the text, as each block looks for its own among thousands. `comments`: how many
 * were left out; `open`: how the one begins that nobody closed. */
interface Reading { state: EditorState; by: Pictures; apart: Apart[]; comments: number; open: string | null }

/** All that `view` has, as it is read; as it was typed when it is not to be read as Markdown (`isLong`), or
 * can't be. */
export function readingOf(view: EditorView, by: Pictures, isLong: boolean): Read {
  const text = document.createDocumentFragment()
  const { doc: { length } } = view.state
  const why = isLong ? 'one of its paragraphs or tables is very long'
    : !forceParsing(view, length, PATIENCE) ? 'reading it as Markdown takes too long'
      : isDeep(view.state) ? 'its lists, quotes or signs are nested too deep to be laid out' : null
  const { state } = view
  if (why) {
    if (length) text.append(typed(state.doc.toString()))
    return { text, notes: [`The text is as it was typed: ${why}.`] }
  }
  const on: Reading = { state, by, apart: [...apartIn(state, by)], comments: 0, open: null }
  for (const node of childrenOf(syntaxTree(state).topNode)) block(on, node, text)
  return {
    text,
    notes: [
      ...(on.comments ? [`${on.comments} ${on.comments === 1 ? 'comment (<!-- … -->) is' : 'comments (<!-- … -->) are'} left out.`] : []),
      ...(on.open === null ? [] : [`Nothing closes the comment that begins with “${visible(on.open)}”: what follows is as it was typed.`]),
    ],
  }
}
/** Whether it has more in each other than can be laid out. This goes through the tree with no call in a call. */
function isDeep(state: EditorState): boolean {
  let [deep, deepest] = [0, 0]
  syntaxTree(state).iterate({ enter: () => { deepest = Math.max(deepest, deep += 1) }, leave: () => { deep -= 1 } })
  return deepest > DEEPEST
}

function make<Tag extends keyof HTMLElementTagNameMap>(tag: Tag, name = '', ...inside: (Node | string)[]): HTMLElementTagNameMap[Tag] {
  const element = document.createElement(tag)
  if (name) element.className = name
  element.append(...inside)
  return element
}
const typed = (text: string) => make('p', 'as-typed', visible(text))
function* childrenOf(node: SyntaxNode): Generator<SyntaxNode> {
  for (let one = node.firstChild; one; one = one.nextSibling) yield one
}
/** A name or words as they are, without the backslashes that a link needs. */
const plain = (written: string) => written.replace(/\\([!-/:-@[-`{-~])/g, '$1').trim()

/** The `[[links]]` of the text, in order. */
function* apartIn(state: EditorState, { shows }: Pictures): Generator<Apart> {
  let at = 0
  for (const text of state.doc.iterLines()) {
    if (text.includes('[[')) {
      for (const { from, to, link, shows: isShown, sure } of linksIn(state, at, at + text.length)) {
        const words = isShown ? link.slice(3, -2) : link.slice(wordsFrom(link))
        if (sure) yield { from, to, make: () => (isShown && shows(link)) || make('span', 'names', visible(plain(words))) }
      }
    }
    at += text.length + 1
  }
}

// -- its blocks ---------------------------------------------------------------------------------

function block(on: Reading, node: SyntaxNode, into: Node, tight = false): void {
  const { state } = on
  const { name, from, to } = node
  const heading = /^(?:ATX|Setext)Heading([1-6])$/.exec(name)?.[1]
  if (heading) return words(on, node, into, make(`h${heading}` as 'h1'))
  switch (name) {
    case 'Paragraph': return tight ? inline(on, node, from, to, into) : words(on, node, into, make('p'))
    case 'BulletList': case 'OrderedList': return void into.appendChild(list(on, node))
    case 'Blockquote': return void into.appendChild(quote(on, node))
    case 'FencedCode': case 'CodeBlock': {
      const info = node.getChild('CodeInfo')
      const text = node.getChildren('CodeText').map((part) => state.sliceDoc(part.from, part.to)).join('').replace(/\n$/, '')
      const isDiagram = info && /^\S*/.exec(state.sliceDoc(info.from, info.to))?.[0].toLowerCase() === DIAGRAM
      return void into.appendChild((isDiagram && on.by.draws(text)) || make('pre', '', make('code', '', visible(text))))
    }
    case 'Table': return void into.appendChild(table(on, node))
    case 'HorizontalRule': return void into.appendChild(make('hr'))
    case 'CommentBlock': return beside(on, state.sliceDoc(from, to), into)
    case 'QuoteMark': case 'ListMark': return
    default: into.appendChild(typed(state.sliceDoc(from, to))) // HTML, or the address of a link
  }
}
/** A block that begins with a comment, which is said to nobody: the words behind that on its last line, as
 * they were typed. All of it when nobody closed the comment, as the editor shows it. */
function beside(on: Reading, text: string, into: Node): void {
  if (!text.includes('-->')) {
    on.open ??= text.trimStart().split('\n', 1)[0]?.slice(0, BEGINS).trimEnd() ?? ''
    return void into.appendChild(typed(text))
  }
  let said = ''
  let at = 0
  for (let open = text.indexOf('<!--'); open >= 0; open = text.indexOf('<!--', at)) {
    const close = text.indexOf('-->', open)
    if (close < 0) break
    on.comments += 1
    said += text.slice(at, open)
    at = close + 3
  }
  said = (said + text.slice(at)).trim()
  if (said) into.appendChild(typed(said))
}
/** A heading or a paragraph, when there is a word in it. */
function words(on: Reading, node: SyntaxNode, into: Node, element: HTMLElement): void {
  inline(on, node, node.from, node.to, element)
  if (element.hasChildNodes()) into.appendChild(element)
}
function list(on: Reading, node: SyntaxNode): HTMLElement {
  const { state } = on
  const items = node.getChildren('ListItem')
  const blank = (one: SyntaxNode, other: SyntaxNode | undefined) => !!other && /\n[ \t>]*\n/.test(state.sliceDoc(one.to - 1, other.from))
  const isLoose = items.some((item, at) => {
    const parts = [...childrenOf(item)].filter(({ name }) => name !== 'QuoteMark')
    return blank(item, items[at + 1]) || parts.some((part, no) => blank(part, parts[no + 1]))
  })
  return make(node.name === 'OrderedList' ? 'ol' : 'ul', '', ...items.map((item) => {
    const element = make('li')
    const mark = item.getChild('ListMark')
    if (node.name === 'OrderedList' && mark) element.value = parseInt(state.sliceDoc(mark.from, mark.to), 10)
    for (const part of childrenOf(item)) {
      if (part.name !== 'Task') { block(on, part, element, !isLoose); continue }
      element.className = 'is-task'
      element.append(make('span', 'todo-box', /^\[ \]/.test(state.sliceDoc(part.from, part.from + 3)) ? '☐' : '☑'))
      inline(on, part, part.from + 3, part.to, element)
    }
    return element
  }))
}
function quote(on: Reading, node: SyntaxNode): HTMLElement {
  const element = make('blockquote')
  const first = on.state.doc.lineAt(node.from)
  const kind = calloutOf(first.text)
  if (kind) {
    element.className = 'callout'
    element.append(make('b', '', CALLOUTS[kind] ?? ''))
    // its name is said, and is no word of what stands under it
    const from = first.from + first.text.indexOf('[')
    on.apart.splice(firstFrom(on.apart, from), 0, { from, to: first.to, make: () => null })
  }
  for (const part of childrenOf(node)) block(on, part, element)
  return element
}
function table(on: Reading, node: SyntaxNode): HTMLElement {
  const { doc } = on.state
  const { first, last, starts, sides } = tableOf(on.state, node)
  const rows = Array.from({ length: last - first + 1 }, (_, at) => at).filter((at) => at !== 1).map((at) => {
    const line = doc.line(first + at)
    return { line, cells: cellsOf(line.text, starts[at]) }
  })
  const width = rows.reduce((most, { cells }) => Math.max(most, cells.length), 0)
  const its = new Map([...childrenOf(node)].map((part) => [doc.lineAt(part.from).number, part]))
  const row = (cell: 'th' | 'td') => ({ line, cells }: (typeof rows)[number]) => make('tr', '', ...Array.from({ length: width }, (_, at) => {
    const side = sides[at]
    const element = make(cell, side === 'right' || side === 'center' ? `is-${side}` : '')
    const words = cells[at]
    if (words) inline(on, its.get(line.number) ?? node, line.from + words.from, line.from + words.to, element)
    return element
  }))
  return make('table', '', make('thead', '', ...rows.slice(0, 1).map(row('th'))), make('tbody', '', ...rows.slice(1).map(row('td'))))
}

// -- the words of one ---------------------------------------------------------------------------

/** The signs that say how words look, or where a block begins. */
const SIGNS = new Set(['HeaderMark', 'EmphasisMark', 'StrikethroughMark', 'CodeMark', 'QuoteMark', 'TaskMarker', 'TableDelimiter', 'Comment'])
const LOOKS: Record<string, 'em' | 'strong' | 'del'> = { Emphasis: 'em', StrongEmphasis: 'strong', Strikethrough: 'del' }

/** The place of the first that begins at `from` or behind it. */
function firstFrom(all: readonly Apart[], from: number): number {
  let [low, high] = [0, all.length]
  while (low < high) {
    const middle = (low + high) >> 1
    if ((all[middle]?.from ?? from) < from) low = middle + 1
    else high = middle
  }
  return low
}
/** The words from `from` to `to`, which `node` has or a part of it does. */
function inline(on: Reading, node: SyntaxNode, from: number, to: number, into: Node): void {
  const { state } = on
  const apart: Apart[] = []
  for (let at = firstFrom(on.apart, from); (on.apart[at]?.from ?? to) < to; at += 1) {
    const one = on.apart[at]
    if (one && one.to <= to) apart.push(one)
  }
  const nodes: SyntaxNode[] = []
  const gather = (of: SyntaxNode) => {
    for (const one of childrenOf(of)) {
      if (one.to <= from || one.from >= to) continue
      // a row and a cell of a table are no words, and may begin before the cell that is asked for
      if (/^Table(Header|Row|Cell)$/.test(one.name)) gather(one)
      else if (one.from >= from && one.to <= to && !apart.some((other) => other.from < one.to && one.from < other.to && !(one.from <= other.from && other.to <= one.to && !isSame(one, other)))) nodes.push(one)
    }
  }
  gather(node)
  const here = apart.filter((one) => !nodes.some((other) => other.from <= one.from && one.to <= other.to))
  const say = (start: number, end: number) => { if (start < end) lines(state.sliceDoc(start, end), into) }
  let at = from
  for (const part of [...here, ...nodes].sort((a, b) => a.from - b.from)) {
    say(at, part.from)
    if ('make' in part) { const made = part.make(); if (made) into.appendChild(made) } else word(on, part, into)
    at = part.to
    if ('name' in part && part.name === 'QuoteMark') at += /^[ \t]*/.exec(state.sliceDoc(at, to))?.[0].length ?? 0
  }
  say(at, to)
  tidy(into)
}
const isSame = (one: { from: number; to: number }, other: { from: number; to: number }) => one.from === other.from && one.to === other.to

/** Words with the lines as they were typed. */
function lines(text: string, into: Node): void {
  text.split('\n').forEach((line, at) => {
    if (at) into.appendChild(make('br'))
    const said = at ? line.replace(/^[ \t]+/, '') : line
    if (said) into.appendChild(document.createTextNode(visible(said)))
  })
}
/** No space or empty line at the start and the end of a block. */
function tidy(into: Node): void {
  for (const [end, blank] of [['firstChild', /^\s+/], ['lastChild', /\s+$/]] as const) {
    for (let one = into[end]; one; one = into[end]) {
      if (one instanceof Text) one.data = one.data.replace(blank, '')
      if (!(one instanceof Text && !one.data) && !(one instanceof HTMLBRElement)) break
      into.removeChild(one)
    }
  }
}

function word(on: Reading, node: SyntaxNode, into: Node): void {
  const { state } = on
  const { name, from, to } = node
  const text = state.sliceDoc(from, to)
  if (name === 'Comment') on.comments += 1
  if (SIGNS.has(name)) return
  const look = LOOKS[name]
  if (look) {
    const element = make(look)
    inside(on, node, from, to, element)
    return void into.appendChild(element)
  }
  switch (name) {
    case 'InlineCode': {
      const [open, close] = [node.firstChild, node.lastChild]
      return void into.appendChild(make('code', '', visible(state.sliceDoc(open?.to ?? from, close?.from ?? to).replace(/^ (.*[^ ].*) $/s, '$1'))))
    }
    case 'Escape': return void into.appendChild(document.createTextNode(text.slice(1)))
    case 'HardBreak': return void into.appendChild(make('br'))
    case 'HTMLTag': return void into.appendChild(/^<br\s*\/?>$/i.test(text) ? make('br') : document.createTextNode(visible(text)))
    case 'URL': return void into.appendChild(outward(text, text) ?? document.createTextNode(visible(text)))
    case 'Autolink': return void into.appendChild(outward(text.slice(1, -1), text.slice(1, -1)) ?? document.createTextNode(visible(text)))
    case 'Image': case 'Link': {
      const url = node.getChild('URL')
      const [open, close] = node.getChildren('LinkMark')
      if (!url || !open || !close) break // it may be words in brackets
      const address = state.sliceDoc(url.from, url.to)
      if (name === 'Image') return lines(`${state.sliceDoc(open.to, close.from) || 'A picture'} (a picture at ${address})`, into)
      const link = outward(address)
      inside(on, node, open.to, close.from, link ?? into)
      if (link) into.appendChild(link)
      into.appendChild(document.createTextNode(' '))
      return void into.appendChild(make('span', 'address', `(${visible(address)})`))
    }
  }
  if (node.firstChild) inside(on, node, from, to, into)
  else lines(text, into)
}
/** As `inline`, of what stands between other words: the space at its ends stays. */
function inside(on: Reading, node: SyntaxNode, from: number, to: number, into: Node): void {
  const part = document.createDocumentFragment()
  inline(on, node, from, to, part)
  into.appendChild(part)
}
/** A link that a printed page and a PDF may have: to the web or to mail, and to nothing else. */
function outward(address: string, says = ''): HTMLAnchorElement | null {
  let to: URL
  try {
    to = new URL(address)
  } catch {
    return null // an address of nowhere, or of the console itself
  }
  if (!['http:', 'https:', 'mailto:'].includes(to.protocol)) return null
  const link = make('a', '', visible(says))
  link.href = to.href
  return link
}
