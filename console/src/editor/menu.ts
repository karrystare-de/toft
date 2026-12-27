// The `/` menu: a `/` that is typed at the start of a line, or after a space, offers what can be put
// there, and the letters behind it narrow that. The `/` and its letters are text like any other, until
// something is chosen: nothing opens in a path, a date or code, and Enter chooses only what is marked. Behind
// other words nothing is marked until an arrow key does it: `Run chkdsk /f` is a sentence.
import { isolateHistory } from '@codemirror/commands'
import { type EditorState, Facet, Prec, StateEffect, StateField, type TransactionSpec } from '@codemirror/state'
import { type Command, EditorView, keymap, showTooltip, type Tooltip } from '@codemirror/view'
import { cellAt, columnAfter, columnBefore, type Edit, rowAbove, rowBelow, rowsAndColumns, takeColumn, takeRow } from './cells'
import { asksFiles } from './files'
import { chosen } from './held'
import { isCode, leadOf, lengthOf } from './lists'

interface Item {
  name: string
  /** What it writes, for the reader: its first signs. */
  sign: string
  /** Other words it is found by. */
  words?: string
  /** Shown only once it is looked for. */
  rare?: boolean
  put: (state: EditorState, from: number, to: number) => TransactionSpec
}

/** `text` as a block of its own: in the place of the `/word` on a line that has nothing else, and else
 * under that line. `«` and `»` stand around what is picked then, or `¦` where the cursor is. `apart`: with an
 * empty line before and after it, as it is one with the words there otherwise. */
const block = (text: string, apart = false): Item['put'] => ({ doc }, from, to) => {
  const line = doc.lineAt(from)
  const { quote } = leadOf(line.text)
  const before = line.text.slice(0, from - line.from)
  const isAlone = !before.slice(quote.length).trim() && !doc.sliceString(to, line.to).trim()
  const lead = isAlone ? before : quote
  const isBlank = (no: number) => no < 1 || no > doc.lines || !doc.line(no).text.slice(quote.length).trim()
  const above = !isAlone ? `\n${quote}\n${quote}` : apart && !isBlank(line.number - 1) ? `\n${lead}` : ''
  const under = (apart || !isAlone) && !isBlank(line.number + 1) ? `\n${quote}` : ''
  const marked = above + text.replaceAll('\n', `\n${lead}`)
  const written = marked.replace(/[«»¦]/g, '')
  const at = isAlone ? from : line.to - (to - from)
  const anchor = at + marked.search(/[«¦]/)
  const head = marked.includes('»') ? at + marked.indexOf('»') - 1 : anchor
  return {
    changes: isAlone ? { from, to, insert: written + under } : [{ from, to }, { from: line.to, insert: written + under }],
    selection: { anchor, head },
  }
}
/** A box, in a line of a list that has none yet; else a line of a checklist. */
const checklist: Item['put'] = (state, from, to) => {
  const line = state.doc.lineAt(from)
  const lead = leadOf(line.text)
  if (!lead.mark || lead.box || line.from + lengthOf(lead) !== from) return block('- [ ] ¦')(state, from, to)
  return { changes: { from, to, insert: '[ ] ' }, selection: { anchor: from + 4 } }
}
const link: Item['put'] = (_state, from, to) => ({ changes: { from, to, insert: '[[' }, selection: { anchor: from + 2 } })
const file: Item['put'] = (_state, from, to) => ({ changes: { from, to }, effects: asksFiles.of(from) })
const code = (language: string) => block(`\`\`\`${language}\n¦\n\`\`\``)
const callout = (kind: string) => block(`> [!${kind}]\n> ¦`, true)

/** Every one with what it writes: the README of the console has them letter for letter. */
const BLOCKS: readonly Item[] = [
  { name: 'Heading 1', sign: '#', words: 'title h1', put: block('# ¦') },
  { name: 'Heading 2', sign: '##', words: 'section h2', put: block('## ¦') },
  { name: 'Heading 3', sign: '###', words: 'h3', put: block('### ¦') },
  { name: 'Table', sign: '| |', put: block('| ¦ |  |\n| --- | --- |\n|  |  |', true) },
  { name: 'Checklist', sign: '- [ ]', words: 'task todo', put: checklist },
  { name: 'Code', sign: '```', words: 'block', put: code('') },
  { name: 'SQL', sign: '```sql', words: 'code', rare: true, put: code('sql') },
  { name: 'Python', sign: '```python', words: 'code', rare: true, put: code('python') },
  { name: 'Diagram', sign: '```mermaid', words: 'mermaid flowchart', put: block('```mermaid\nflowchart LR\n  «A[One] --> B[Two]»\n```') },
  { name: 'Callout', sign: '> [!NOTE]', words: 'note', put: callout('NOTE') },
  { name: 'Tip', sign: '> [!TIP]', words: 'callout', rare: true, put: callout('TIP') },
  { name: 'Important', sign: '> [!IMPORTANT]', words: 'callout', rare: true, put: callout('IMPORTANT') },
  { name: 'Warning', sign: '> [!WARNING]', words: 'callout', rare: true, put: callout('WARNING') },
  { name: 'Caution', sign: '> [!CAUTION]', words: 'callout', rare: true, put: callout('CAUTION') },
]
const FILE: Item = { name: 'File', sign: '![[ ]]', words: 'picture image attach', put: file }
const LINK: Item = { name: 'Link', sign: '[[', words: 'document', put: link }

/** What changes the table, once the `/word` is out of its cell: one step to take back. */
const inTable = (edit: Edit): Item['put'] => (state, from, to) => {
  const first = state.update({ changes: { from, to }, selection: { anchor: from } })
  const then = edit(first.state)
  if (!then) return { changes: first.changes, selection: { anchor: from } }
  const changes = first.state.changes(then.changes)
  return { changes: first.changes.compose(changes), selection: { anchor: then.cursor ?? changes.mapPos(from) } }
}
const [BELOW, ABOVE, AFTER, BEFORE, NO_ROW, NO_COLUMN] = ([
  ['Row below', 'under add', rowBelow], ['Row above', 'over add', rowAbove], ['Column after', 'right add', columnAfter], ['Column before', 'left add', columnBefore],
  ['Take out the row', 'row delete remove', takeRow], ['Take out the column', 'column delete remove', takeColumn],
] as const).map(([name, words, edit]): Item => ({ name, sign: '', words, put: inTable(edit) })) as [Item, Item, Item, Item, Item, Item]

const takesFiles = Facet.define<boolean, boolean>({ combine: (all) => all.some(Boolean) })
function itemsAt(state: EditorState): Item[] {
  const inline = [...(state.facet(takesFiles) ? [FILE] : []), LINK]
  const table = rowsAndColumns(state)
  if (!table) return [...BLOCKS, ...inline]
  return [BELOW, ABOVE, AFTER, BEFORE, ...(table.row ? [NO_ROW] : []), ...(table.column ? [NO_COLUMN] : []), ...inline]
}
const fits = ({ name, words = '', rare = false }: Item, typed: string): boolean => {
  if (!typed) return !rare
  const all = `${name} ${words}`.toLowerCase()
  return all.startsWith(typed) || all.split(' ').some((word) => word.startsWith(typed))
}

// -- which is open ------------------------------------------------------------------------------

interface Menu {
  /** Where its `/` is. */
  from: number
  /** What is typed behind it. */
  typed: string
  items: readonly Item[]
  /** The one that Enter chooses; -1 for none: Enter is a line end then. */
  at: number
}
const LONGEST = 24
const turns = StateEffect.define<number>()
const closes = StateEffect.define<null>()

/** Whether nothing stands before `at` in its line, or its cell, but the signs of a quote, a list and a box. */
function isFirst(state: EditorState, at: number): boolean {
  const { from, text } = state.doc.lineAt(at)
  return !text.slice(cellAt(state, at)?.from ?? lengthOf(leadOf(text)), at - from).trim()
}
/** Whether a word of code begins in `before` that has no end yet: what is typed there is a letter of it. */
function isOpenCode(before: string): boolean {
  let open = ''
  for (const [sign] of before.replace(/\\[\\`]/g, '').matchAll(/`+/g)) open = !open ? sign : sign === open ? '' : open
  return !!open
}
/** The menu of a `/` at `from`, with the cursor behind what is typed after it; null when that is no word. */
function menuAt(state: EditorState, from: number, was?: Menu): Menu | null {
  const { main, ranges } = state.selection
  if (state.readOnly || ranges.length > 1 || !main.empty || main.head <= from || main.head > state.doc.lineAt(from).to) return null
  const typed = state.sliceDoc(from + 1, main.head).toLowerCase()
  if (state.sliceDoc(from, from + 1) !== '/' || typed.length > LONGEST || !/^[\p{L}\d ]*$/u.test(typed) || /^ | {2}/.test(typed)) return null
  const items = itemsAt(state).filter((item) => fits(item, typed))
  if (!items.length && typed.includes(' ')) return null // a sentence that goes on
  const same = was && was.typed === typed ? was.at : -1
  return { from, typed, items, at: same >= 0 ? Math.min(same, items.length - 1) : typed && items.length && isFirst(state, from) ? 0 : -1 }
}
const menu = StateField.define<Menu | null>({
  create: () => null,
  update(was, tr) {
    const { changes, docChanged, effects, selection, state } = tr
    for (const effect of effects) {
      if (effect.is(closes)) return null
      if (effect.is(turns) && was) return { ...was, at: effect.value }
    }
    if (!docChanged && !selection) return was
    if (docChanged && tr.isUserEvent('input.type')) {
      const { head } = state.selection.main
      const line = state.doc.lineAt(head)
      const typed = state.sliceDoc(Math.max(head - 2, line.from), head)
      let slash = false // typed now, and not one that the cursor came to
      changes.iterChangedRanges((_from, _to, start, end) => { slash ||= start < head && end >= head })
      if (slash && /^\s?\/$/.test(typed) && (typed.length === 2 || line.from === head - 1) && !isCode(state, head) && !isOpenCode(line.text.slice(0, head - line.from))) return menuAt(state, head - 1)
    }
    return was && menuAt(state, changes.mapPos(was.from), was)
  },
  provide: (field) => [
    showTooltip.from(field, (now) => (now?.items.length ? tooltip(now) : null)),
    EditorView.contentAttributes.from(field, (now): Record<string, string> => (now?.items.length ? {
      'aria-haspopup': 'listbox', 'aria-controls': 'cm-menu', ...(now.at >= 0 && { 'aria-activedescendant': `cm-menu-${now.at}` }),
    } : {})),
  ],
})

function choose(view: EditorView, item: Item | undefined): boolean {
  const now = view.state.field(menu)
  if (!now || !item) return false
  const { head } = view.state.selection.main
  const { effects, ...spec } = item.put(view.state, now.from, head)
  chosen(view)
  view.focus()
  view.dispatch({ ...spec, effects: [closes.of(null), ...(effects ? [effects].flat() : [])], annotations: isolateHistory.of('full'), scrollIntoView: true, userEvent: 'input.menu' })
  return true
}
const turn = (by: number): Command => (view) => {
  const now = view.state.field(menu)
  if (!now?.items.length) return false
  const { at, items: { length } } = now
  view.dispatch({ effects: turns.of(at < 0 ? (by > 0 ? 0 : length - 1) : (at + by + length) % length) })
  return true
}
const keys = Prec.highest(keymap.of([
  { key: 'ArrowDown', run: turn(1) }, { key: 'ArrowUp', run: turn(-1) },
  { key: 'Enter', run: (view) => { const now = view.state.field(menu); return choose(view, now?.items[now.at]) } },
  { key: 'Escape', run(view) {
    if (!view.state.field(menu)?.items.length) return false
    view.dispatch({ effects: closes.of(null) }) // the `/` stays, as it was typed
    return true
  } },
]))
const left = EditorView.domEventObservers({ blur(_event, view) { if (view.state.field(menu)) view.dispatch({ effects: closes.of(null) }) } })

// One place in the text has one tooltip, whatever is typed behind it: `list` is drawn anew, it stays.
const tooltip = ({ from }: Menu): Tooltip => ({ pos: from, create, above: false, arrow: false })
function create(view: EditorView): ReturnType<Tooltip['create']> {
  const box = document.createElement('div')
  box.className = 'cm-menu'
  const list = box.appendChild(document.createElement('div'))
  list.id = 'cm-menu'
  list.setAttribute('role', 'listbox')
  list.setAttribute('aria-label', 'What to put here')
  const foot = box.appendChild(document.createElement('div'))
  foot.className = 'cm-menu-foot'
  foot.textContent = '↓ to choose'
  let drawn: Menu | null = null
  const draw = (now: Menu | null) => {
    if (!now || now === drawn) return
    if (now.items.map(({ name }) => name).join() !== drawn?.items.map(({ name }) => name).join()) {
      list.replaceChildren(...now.items.map((item, at) => {
        const row = document.createElement('div')
        row.id = `cm-menu-${at}`
        row.setAttribute('role', 'option')
        const sign = document.createElement('code')
        sign.textContent = item.sign
        row.append(item.name, ...(item.sign ? [sign] : []))
        row.addEventListener('mousedown', (event) => { event.preventDefault() }) // the text keeps the focus
        row.addEventListener('click', () => { choose(view, item) })
        return row
      }))
    }
    drawn = now
    foot.hidden = now.at >= 0
    ;[...list.children].forEach((row, at) => { row.setAttribute('aria-selected', String(at === now.at)) })
    list.children[now.at]?.scrollIntoView?.({ block: 'nearest' })
  }
  draw(view.state.field(menu))
  return { dom: box, update: ({ state }) => { draw(state.field(menu)) } }
}

/** `files`: whether the page takes files, so that one can be asked for. */
export const slash = (files: boolean) => [takesFiles.of(files), menu, keys, left]
