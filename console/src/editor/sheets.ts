// A range that is pasted from Excel, or from another program that copies its cells as a table, comes as
// a Markdown table. What is pasted as text alone (Ctrl+Shift+V) stays text, as does a paste into code.
import { isolateHistory } from '@codemirror/commands'
import { syntaxTree } from '@codemirror/language'
import type { EditorState } from '@codemirror/state'
import { EditorView } from '@codemirror/view'
import { leadOf as rowsLead, rowOf } from './cells'
import { leadOf } from './lists'
import { cellsOf, tableAt } from './tables'

/** The words of a cell. Spaces and line breaks of the page it is written in are one space, as a browser
 * shows them; what Excel or toft says of the text itself comes first. */
function wordsOf(cell: Element): string {
  const own = cell.getAttribute('x:str')
  if (own) return own.trim()
  let text = ''
  const look = (node: Node) => {
    if (node.nodeType === Node.TEXT_NODE) text += (node.nodeValue ?? '').replace(/[ \t\r\n]+/g, ' ')
    else if (node.nodeName === 'BR') text += '\n'
    else if (!/^(?:STYLE|SCRIPT)$/.test(node.nodeName)) {
      if (/^(?:P|DIV|LI)$/.test(node.nodeName) && text.trim()) text += '\n' // Word puts each line of a cell in a paragraph
      for (const one of node.childNodes) look(one)
    }
  }
  look(cell)
  // it writes several spaces as ones that do not break
  return text.replace(/\u00a0(?=[ \u00a0])|(?<=[ \u00a0])\u00a0/g, ' ').split('\n').map((line) => line.replace(/ {2,}/g, ' ').trim()).join('\n').trim()
}
const isHidden = (row: Element) => /display:\s*none/i.test(row.getAttribute('style') ?? '')

/** The cells of `html`, when it is one table and nothing besides; else null. */
export function rowsOf(html: string): string[][] | null {
  if (!/<table\b/i.test(html)) return null
  const { body } = new DOMParser().parseFromString(html, 'text/html') // where nothing runs or is asked for
  const [table, ...others] = body.querySelectorAll('table')
  if (!table || others.length) return null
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
const written = (words: string): string => words.replace(/\\(?=\|)/g, '\\\\').replace(/\|/g, '\\|').replace(/\t/g, ' ').replace(/\n/g, '<br>')

function isCode(state: EditorState, at: number): boolean {
  for (let node: { name: string; parent: unknown } | null = syntaxTree(state).resolveInner(at, -1); node; node = node.parent as typeof node) {
    if (['FencedCode', 'CodeBlock', 'InlineCode'].includes(node.name)) return true
  }
  return false
}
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

export const sheets = EditorView.domEventHandlers({
  paste(event, view) {
    const { state } = view
    const html = event.clipboardData?.getData('text/html')
    if (!html || state.readOnly || state.selection.ranges.length > 1 || isCode(state, state.selection.main.from)) return false
    const rows = rowsOf(html)
    if (!rows) return false
    event.preventDefault()
    const [first = [], ...others] = rows
    if (others.length || first.length > 1) put(view, rows)
    else view.dispatch(state.replaceSelection(state.toText(first[0] ?? '')), step) // one cell alone is its words
    return true
  },
})
