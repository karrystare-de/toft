// The blocks of code in a text: their colours, and the button that copies one. A language is loaded when
// a block of it comes in sight, and the text is only looked at: nothing of it runs.
import { ParseContext, StreamLanguage, syntaxTree } from '@codemirror/language'
import type { EditorState } from '@codemirror/state'
import { type Command, type EditorView, WidgetType } from '@codemirror/view'
import type { Parser, SyntaxNode } from '@lezer/common'
import { tags } from '@lezer/highlight'
import { parseCode } from '@lezer/markdown'
import { fromConsole } from '../recognise'
import { textOf } from './exact'
import { piecesOf } from './sql'

type Mode = Parameters<typeof StreamLanguage.define>[0]
const python = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/python'))).python as Mode
const json = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/javascript'))).json as Mode
const javascript = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/javascript'))).javascript as Mode
const typescript = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/javascript'))).typescript as Mode
const yaml = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/yaml'))).yaml as Mode
const toml = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/toml'))).toml as Mode
const shell = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/shell'))).shell as Mode
const powershell = async () => (await fromConsole(() => import('@codemirror/legacy-modes/mode/powershell'))).powerShell as Mode
/** By the word behind the fence. SQL is read as in a query (`sql.ts`). */
const MODES = new Map(Object.entries<() => Promise<Mode>>({
  python, py: python, json, javascript, js: javascript, typescript, ts: typescript, yaml, yml: yaml, toml,
  shell, sh: shell, bash: shell, zsh: shell, powershell, ps1: powershell, pwsh: powershell,
}))
const ENGINES = new Map([
  ['sql', ''], ['oracle', 'oracle'], ['plsql', 'oracle'], ['postgres', 'postgres'], ['postgresql', 'postgres'], ['pgsql', 'postgres'], ['sqlite', 'sqlite'], ['duckdb', 'duckdb'],
])

/** What a mode calls a colour that CodeMirror has under another name: it says so in the browser's console. */
const NAMES = { property: tags.propertyName }
const loaded = new Map<string, Parser | null>()
const nameIn = (info: string) => /^\S*/.exec(info.trim())?.[0].toLowerCase() ?? ''
function parserOf(info: string): Parser | null {
  const name = nameIn(info)
  const mode = MODES.get(name)
  const known = loaded.get(name)
  if (!mode || known !== undefined) return known ?? null
  // one that could not be loaded stays without colours, until the page is opened again
  return ParseContext.getSkippingParser((async () => {
    loaded.set(name, await mode().then((spec) => StreamLanguage.define({ ...spec, tokenTable: NAMES }).parser, () => null))
  })())
}
export const codeInText = parseCode({ codeParser: parserOf })

/** The colours of a block of SQL, by where they are in the text; none when it is of another language. */
export function* sqlIn(state: EditorState, node: SyntaxNode): Generator<{ from: number; to: number; kind: string }> {
  const info = node.getChild('CodeInfo')
  const engine = info ? ENGINES.get(nameIn(state.sliceDoc(info.from, info.to))) : undefined
  const parts = node.getChildren('CodeText')
  const [first, last] = [parts[0], parts.at(-1)]
  if (engine === undefined || !first || !last || last.to - first.from > SQL_MOST) return
  // in a quote each line is a part of its own, and a piece may go on over several
  let past = 0
  const starts = parts.map(({ from, to }) => { const start = past; past += to - from; return { start, from, to } })
  for (const { from, to, kind } of piecesOf(parts.map((part) => state.sliceDoc(part.from, part.to)).join(''), engine)) {
    for (const part of starts) {
      const [begin, end] = [Math.max(from, part.start), Math.min(to, part.start + part.to - part.from)]
      if (begin < end) yield { from: part.from + begin - part.start, to: part.from + end - part.start, kind }
    }
  }
}
const SQL_MOST = 20_000 // letters of one block, that are read again at each letter typed

// -- the copy of one ----------------------------------------------------------------------------

/** What is between the fences around `at`, letter for letter; null when that is in no block. */
export function codeAt(state: EditorState, at: number): string | null {
  for (let node: SyntaxNode | null = syntaxTree(state).resolveInner(at, -1); node; node = node.parent) {
    if (node.name === 'FencedCode') return node.getChildren('CodeText').map(({ from, to }) => textOf(state, from, to)).join('')
  }
  return null
}
export type Copies = (code: string | null) => void
/** Copy the block that the cursor is in; `copies` hears null when it is in none. */
export const copyBlock = (copies: Copies): Command => ({ state }) => {
  copies(codeAt(state, state.selection.main.head))
  return true
}

/** The button at the end of a fence. It takes no focus, and the cursor stays: a key does the same. */
export class CopyButton extends WidgetType {
  readonly copies: Copies
  constructor(copies: Copies) {
    super()
    this.copies = copies
  }
  override eq(): boolean { return true }
  override toDOM(view: EditorView): HTMLElement {
    const button = document.createElement('button')
    button.type = 'button'
    button.className = 'cm-copy'
    button.tabIndex = -1
    button.textContent = 'Copy'
    button.setAttribute('aria-label', 'Copy the code')
    button.title = 'Ctrl+Shift+H copies the code the cursor is in'
    button.addEventListener('mousedown', (event) => { event.preventDefault() })
    button.addEventListener('click', () => { this.copies(codeAt(view.state, view.posAtDOM(button))) })
    return button
  }
}
