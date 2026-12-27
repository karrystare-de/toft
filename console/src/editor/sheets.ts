// What is pasted from a table: a range from Excel, or from another program that copies its cells as a table,
// comes as a Markdown table. What is pasted as text alone (Ctrl+Shift+V) stays text, as does a paste into
// code. Whatever is pasted into a cell stays in that cell.
import { isolateHistory } from '@codemirror/commands'
import type { EditorState } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { cellAt, leadOf as rowsLead, rowOf } from './cells'
import { isCode, leadOf } from './lists'
import { cellsOf, tableAt } from './tables'

const lined = (text: string) => text.replace(/\r\n?/g, '\n')
const BLOCK = /^(?:ADDRESS|ARTICLE|ASIDE|BLOCKQUOTE|D[DLT]|DIV|FIGCAPTION|FIGURE|FOOTER|FORM|H[1-6]|HEADER|HR|LI|MAIN|NAV|OL|P|PRE|SECTION|TABLE|TR|UL)$/
const KEPT = '\ufdd0' // a blank that is more than the space between two words, as the letter that no text has

/** The words of a cell, as a browser shows them: spaces and line breaks of the page are one space, a block
 * has lines of its own, and blanks that do not break stay. What Excel or toft says of the text itself
 * comes first. */
function wordsOf(cell: Element): string {
  const own = cell.getAttribute('x:str')
  if (own) return own.trim()
  let text = ''
  let ends = false // the line, as soon as other words come
  const look = (node: Node, spaced: boolean) => {
    if (node.nodeType === Node.TEXT_NODE) {
      const words = node.nodeValue ?? ''
      if (ends && !words.trim()) return
      if (ends) [text, ends] = [`${text.replace(/\n$/, '')}\n`, false]
      text += spaced ? words.replace(/\s/g, KEPT) : words.replace(/[ \t\r\n]+/g, ' ')
    } else if (node.nodeName === 'BR') text += '\n'
    else if (!/^(?:STYLE|SCRIPT)$/.test(node.nodeName)) {
      const isBlock = BLOCK.test(node.nodeName) && node !== cell
      ends ||= isBlock && !!text.trim()
      for (const one of node.childNodes) look(one, spaced || /mso-spacerun/i.test((node as Element).getAttribute?.('style') ?? ''))
      ends ||= isBlock && !!text.trim()
    }
  }
  look(cell, false)
  // one alone between two words is a space that does not break; more of them are how a page writes blanks
  const blanks = text.replace(/\u00a0(?=[ \u00a0\ufdd0])|(?<=[ \u00a0\ufdd0]|^)\u00a0/gm, KEPT)
  return blanks.split('\n').map((line) => line.replace(/ {2,}/g, ' ').replace(/^ | $/g, '')).join('\n').replaceAll(KEPT, ' ').trim()
}
/** Whether it is there for its looks, or holds code: blanks and lines that a Markdown table can't keep. */
function isLayout(table: Element): boolean {
  if (/^(?:none|presentation)$/i.test(table.getAttribute('role') ?? '') || table.querySelector('blockquote, h1, h2, h3, h4, h5, h6, hr, pre')) return true
  const texts = table.ownerDocument.createTreeWalker(table, NodeFilter.SHOW_TEXT)
  while (texts.nextNode()) {
    const { nodeValue, parentElement } = texts.currentNode
    if (!/\S/.test(nodeValue ?? '') || !/[\t\n]|  /.test(nodeValue ?? '')) continue
    const style = parentElement?.closest('[style*="white-space"]')?.getAttribute('style') ?? ''
    if (/white-space(?:-collapse)?:\s*(?:break-spaces|pre)/i.test(style)) return true
  }
  return false
}
/** The text of one cell alone: as it was copied, without the line end and the quotes that Excel puts
 * around it for a table. The cell itself says whether they are its own. */
function textOf(cell: Element, copied: string): string {
  const text = lined(copied)
  const own = cell.getAttribute('x:str')
  if (!text || own === text) return text || own || wordsOf(cell)
  const line = text.replace(/\n$/, '')
  const bare = /^"[^]*[\t\n][^]*"$/.test(line) ? line.slice(1, -1).replaceAll('""', '"') : line
  const letters = (words: string) => words.replace(/\s/g, '')
  return letters(bare) === letters(cell.textContent ?? '') ? bare : line
}
const isHidden = (row: Element) => /display:\s*none/i.test(row.getAttribute('style') ?? '')

/** The cells of `html`, when it is one table and nothing besides; else null. One cell alone is the text
 * that was copied with it, `copied`. */
export function rowsOf(html: string, copied = ''): string[][] | null {
  if (!/<table\b/i.test(html)) return null
  const { body } = new DOMParser().parseFromString(html, 'text/html') // where nothing runs or is asked for
  const [table, ...others] = body.querySelectorAll('table')
  if (!table || others.length) return null
  const [cell, ...more] = [...table.querySelectorAll('td, th')].filter(({ parentElement: row }) => !row || !isHidden(row))
  if (cell && !more.length && !body.textContent?.replace(table.textContent ?? '', '').trim()) return [[textOf(cell, copied)]]
  if (isLayout(table)) return null
  const rows: string[][] = []
  const below: number[] = [] // how many more rows a cell of one above goes on in, by column
  for (const row of table.querySelectorAll('tr')) {
    const cells: string[] = []
    const over = () => { while (below[cells.length]) { below[cells.length] = (below[cells.length] ?? 0) - 1; cells.push('') } }
    for (const cell of row.querySelectorAll('td, th')) {
      over()
      const [wide, high] = ['colspan', 'rowspan'].map((name) => Math.min(Math.max(Number(cell.getAttribute(name)) || 1, 1), 1000)) as [number, number]
      const words = wordsOf(cell)
      for (let at = 0; at < wide; at += 1) { // one that is made of several has its words in the first
        if (high > 1) below[cells.length] = high - 1
        cells.push(at ? '' : words)
      }
    }
    over()
    if (cells.some(Boolean) || !isHidden(row)) rows.push(cells) // Excel ends with a row that only says how wide its columns are
  }
  table.remove()
  return body.textContent?.trim() || !rows.some((cells) => cells.some(Boolean)) ? null : rows
}
/** A cell in Markdown: a `|` and a line break would end it. */
const written = (words: string): string => words.replace(/\\(?=\|)/g, '\\\\').replace(/\|/g, '\\|').replace(/\n/g, '<br>')

const step = { scrollIntoView: true, annotations: isolateHistory.of('full'), userEvent: 'input.paste' } as const

/** Put `rows` in the text as a table of their own, or in the one that the cursor is in, as rows of it. */
function put(view: EditorView, rows: readonly string[][]): void {
  const { state } = view
  const { doc, selection: { main } } = state
  const table = tableAt(state, main.head)
  if (table) {
    const line = doc.lineAt(main.head)
    const head = doc.line(table.first)
    const width = cellsOf(head.text, table.starts[0]).length
    const quote = rowsLead(state, table)
    const text = rows.map((cells) => `\n${quote}${rowOf(cells.map(written), width)}`).join('')
    const isEmpty = line.number > table.first + 1 && cellsOf(line.text, table.starts[line.number - table.first]).every((cell) => !cell.text)
    const from = isEmpty ? line.from - 1 : Math.max(line.to, doc.line(table.first + 1).to) // into an empty row, or under the cursor's
    const insert = state.toText(text)
    view.dispatch({ changes: { from, to: isEmpty ? line.to : from, insert }, selection: { anchor: from + insert.length }, ...step })
    return
  }
  const { from, to } = main
  const line = doc.lineAt(from)
  const { quote } = leadOf(line.text)
  const lead = from - line.from >= quote.length ? quote : ''
  const width = Math.max(...rows.map((cells) => cells.length))
  const [head = [], ...others] = rows
  const lines = [rowOf(head.map(written), width), rowOf(Array<string>(width).fill('---')), ...others.map((cells) => rowOf(cells.map(written), width))]
  const isBlank = (no: number) => no < 1 || no > doc.lines || !doc.line(no).text.slice(lead.length).trim()
  // a table stands between empty lines, or it is one with the words before or after it
  const before = line.text.slice(lead.length, from - line.from).trim() ? `\n${lead}\n${lead}` : isBlank(line.number - 1) ? '' : `\n${lead}`
  const last = doc.lineAt(to)
  const after = last.text.slice(to - last.from).trim() ? `\n${lead}\n${lead}` : isBlank(last.number + 1) ? '' : `\n${lead}`
  const text = state.toText(before + lines.join(`\n${lead}`))
  view.dispatch({ changes: [{ from, to, insert: text.append(state.toText(after)) }], selection: { anchor: from + text.length }, ...step })
}

/** What was copied, cut or dragged out of a table in this page last: it is Markdown already. */
let ours: string | null = null
const remembers = (_event: Event, { state }: EditorView) => {
  const { from, to, empty } = state.selection.main
  const line = state.doc.lineAt(from)
  ours = tableAt(state, from) || tableAt(state, to) ? lined(empty ? line.text : state.sliceDoc(from, to)) : null // with nothing picked, it is the line
}
/** `text` as it goes in at `at`. */
const inCell = (text: string, state: EditorState, at: number): string =>
  (lined(text) !== ours && cellAt(state, at) ? written(lined(text).replace(/\n$/, '')) : text)
/** Where the pointer drops something; null for a paste, which goes to the cursor. */
let dropped: number | null = null

export const sheets = [EditorView.domEventObservers({
  copy: remembers,
  cut: remembers,
  dragstart: remembers,
  paste() { dropped = null },
  drop({ clientX, clientY }, view) { dropped = view.posAtCoords({ x: clientX, y: clientY }, false) },
}), EditorView.clipboardInputFilter.of((text, state) => inCell(text, state, dropped ?? state.selection.main.from)), EditorView.domEventHandlers({
  paste(event, view) {
    const { state } = view
    const html = event.clipboardData?.getData('text/html')
    if (!html || state.readOnly || state.selection.ranges.length > 1 || isCode(state, state.selection.main.from)) return false
    const rows = rowsOf(html, event.clipboardData?.getData('text/plain'))
    if (!rows) return false
    event.preventDefault()
    const [first = [], ...others] = rows
    if (others.length || first.length > 1) put(view, rows)
    else view.dispatch(state.replaceSelection(state.toText(inCell(first[0] ?? '', state, state.selection.main.from))), step)
    return true
  },
})]
