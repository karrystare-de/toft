// The box SQL is written in: its keys, what a run of it sends, and the word that a server refused.
import { undo } from '@codemirror/commands'
import { EditorView, runScopeHandlers } from '@codemirror/view'
import { afterEach, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import { COLOURED_MAX } from '../src/editor/tokens'

let editor: Editor
let chosen: unknown[] = []
/** An editor on `marked`, whose `|` is the cursor, and two of them what is picked. */
function opened(marked: string, more: { engine?: string; readOnly?: boolean; runs?: boolean } = {}): EditorView {
  const [first = '', second, third] = marked.split('|')
  chosen = []
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({
    box, text: [first, second, third].join(''), name: 'SQL', language: 'sql', engine: more.engine ?? 'oracle', readOnly: !!more.readOnly,
    typed: () => undefined, untaken: () => undefined, chooses: more.runs === false ? undefined : (now) => { chosen.push(now) },
  })
  const view = EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
  const at = second === undefined ? 0 : first.replace(/\r\n/g, '\n').length
  view.dispatch({ selection: { anchor: at, head: third === undefined ? at : at + (second ?? '').length } })
  return view
}
afterEach(() => { editor.close(); document.body.replaceChildren() })
/** The text with a `|` at the cursor, or around what is picked. */
function now({ state }: EditorView): string {
  const { from, to, empty } = state.selection.main
  const text = state.doc.toString()
  return `${text.slice(0, from)}|${empty ? '' : `${text.slice(from, to)}|`}${text.slice(to)}`
}
function press(view: EditorView, key: string, more: KeyboardEventInit = {}): boolean {
  return runScopeHandlers(view, new KeyboardEvent('keydown', { key, ...more }), 'editor')
}
/** Type as a keyboard does: each letter is asked about first, and goes in when nobody took it. */
function type(view: EditorView, text: string): void {
  for (const letter of text) {
    const { from, to } = view.state.selection.main
    const insert = () => view.state.update({ changes: { from, to, insert: letter }, selection: { anchor: from + 1 }, userEvent: 'input.type' })
    if (!view.state.facet(EditorView.inputHandler).some((take) => take(view, from, to, letter, insert))) view.dispatch(insert())
  }
}

it.each([
  ['SELECT 1|', '-- SELECT 1|'],
  ['  a,\n    b|', '  a,\n    -- b|'],
  ['|SELECT 1\nFROM t|', '-- |SELECT 1\n-- FROM t|'],
])('Ctrl+/ comments the lines of %j, and comments them in again', (before, after) => {
  const view = opened(before)
  expect(press(view, '/', { ctrlKey: true })).toBe(true)
  expect(now(view)).toBe(after)
  press(view, '/', { ctrlKey: true })
  expect(now(view)).toBe(before)
})
it('lines that stand in from each other are commented as one, and come back as they were', () => {
  const view = opened('|SELECT a,\n\n  b\nFROM t|')
  press(view, '/', { ctrlKey: true })
  expect(view.state.doc.toString()).toBe('-- SELECT a,\n\n--   b\n-- FROM t')
  press(view, '/', { ctrlKey: true })
  expect(view.state.doc.toString()).toBe('SELECT a,\n\n  b\nFROM t')
})
it.each([
  ['  a,|', '  a,\n  |'],
  ['\t  a|, b', '\t  a\n\t  |, b'],
  ['SELECT|', 'SELECT\n|'],
  ['    | a', '    \n    | a'],
  ['  |    a', '  \n  |    a'], // before the first word: what stands before the cursor
  ['  a|b|c', '  a\n  |c'],
  ['  sum(|)', '  sum(\n  |)'],
])('Enter in %j keeps the indent', (before, after) => {
  const view = opened(before)
  press(view, 'Enter')
  expect(now(view)).toBe(after)
})
it('Shift+Enter is Enter here', () => {
  const view = opened('  a,|')
  press(view, 'Enter', { shiftKey: true })
  expect(now(view)).toBe('  a,\n  |')
})
it('what an input method composes gets no second bracket, and neither does a very long text', () => {
  const view = opened('SELECT |')
  view.contentDOM.dispatchEvent(new CompositionEvent('compositionstart', { bubbles: true }))
  type(view, '(')
  expect(editor.text()).toBe('SELECT (')
  editor.close()
  type(opened(`${'x'.repeat(COLOURED_MAX)} |`), '(')
  expect(editor.text().endsWith(' (')).toBe(true)
})
it('Ctrl+] and Ctrl+[ move lines in and out', () => {
  const view = opened('|a\n  b|')
  press(view, ']', { ctrlKey: true })
  expect(view.state.doc.toString()).toBe('  a\n    b')
  press(view, '[', { ctrlKey: true })
  press(view, '[', { ctrlKey: true })
  expect(view.state.doc.toString()).toBe('a\nb')
})
it('Tab is not taken: it leaves the box', () => {
  const view = opened('SELECT |1')
  expect([press(view, 'Tab'), press(view, 'Tab', { shiftKey: true }), press(view, 'Enter', { ctrlKey: true }), press(view, 'F6')]).toEqual([false, false, false, false])
  expect(now(view)).toBe('SELECT |1')
})

it.each([
  ['sum|', '(', 'sum(|)'],
  ['sum|', '(a)', 'sum(a)|'],
  ['sum|', '(a) b', 'sum(a) b|'],
  ['sum| FROM t', '(', 'sum(|) FROM t'],
  ['sum|a', '(', 'sum(|a'], // a word stands there
  ['a[|', '[', 'a[[|]'],
  ['a = |', "'x'", "a = 'x'|"],
  ['a = |;', "'it''s'", "a = 'it''s'|;"],
  ['a = |', "''", "a = ''|"],
  ['a AS |', '"Tên khách"', 'a AS "Tên khách"|'],
  ['|sum(a|', '(', '(|sum(a|)'],
  ['a = |x|', "'", "a = '|x|'"],
  ["'it|s'", '(', "'it(|s'"], // in a text a sign is a letter
  ["'it|", "'s", "'it's|"],
  ['-- why |', "(it's", "-- why (it's|"],
  ['/* why |', '(', '/* why (|'],
  ['"a|"', '(', '"a(|"'],
  ['q|', "'[it's]'", "q'[it's]'|"], // what stands before a quote is part of it: none is closed
  ['E|', "'a'", "E'a'|"],
  ['f(a|)', ')', 'f(a)|)'], // the reader's own bracket is not typed over: each letter typed is there
  ['a|', 'bc', 'abc|'],
])('typing in %j the letters %s', (before, typed, after) => {
  const view = opened(before)
  type(view, typed)
  expect(now(view)).toBe(after)
})
it('Backspace takes both of a pair that was just closed, and one letter of any other', () => {
  const view = opened('sum|')
  type(view, '(')
  expect(press(view, 'Backspace')).toBe(true)
  expect(now(view)).toBe('sum|')
  editor.close()
  const other = opened("a = '|'")
  press(other, 'Backspace')
  expect(now(other)).toBe("a = |'")
})
it('one step back takes both too', () => {
  const view = opened('sum|')
  type(view, '(')
  undo(view)
  expect(now(view)).toBe('sum|')
})
it('a closed bracket is one of the text once the cursor was on another line', () => {
  const view = opened('a\nsum|')
  type(view, '(b')
  view.dispatch({ selection: { anchor: 0 } })
  view.dispatch({ selection: { anchor: 7 } })
  type(view, ')')
  expect(now(view)).toBe('a\nsum(b)|)')
})
it('no key changes a text that is read-only', () => {
  const view = opened('  SELECT |1', { readOnly: true })
  for (const [key, ctrlKey] of [['/', true], [']', true], ['[', true], ['Enter', false], ['Backspace', false]] as const) press(view, key, { ctrlKey })
  type(view, "('")
  expect(editor.text()).toBe('  SELECT 1')
})
it('a new line ends as the others of the text do', () => {
  const view = opened('SELECT 1\r\n  , 2|\r\nFROM t')
  press(view, 'Enter')
  type(view, 'x')
  expect(editor.text()).toBe('SELECT 1\r\n  , 2\r\n  x\r\nFROM t')
})

const TWO = "SELECT 1;\n\nSELECT ';' AS a,\r\n  b\nFROM t; -- done\n"
it('a run sends the statement at the cursor, exactly as it is written', () => {
  const view = opened(TWO)
  expect(editor.part()).toMatchObject({ sql: 'SELECT 1', whole: false, no: 1, of: 2, lines: [1, 1] })
  view.dispatch({ selection: { anchor: 20 } })
  expect(editor.part()).toMatchObject({ sql: "SELECT ';' AS a,\r\n  b\nFROM t", whole: false, no: 2, of: 2, lines: [3, 5] })
})
it('or the words that are picked, wherever they begin', () => {
  opened(`SELECT 1;\n${'|'}SELECT a FROM b${'|'} WHERE c;`)
  expect(editor.part()).toMatchObject({ sql: 'SELECT a FROM b', picked: true, many: 1, whole: false, lines: [2, 2] })
  editor.close()
  opened('| SELECT 1;\n SELECT 2 |;')
  expect(editor.part()).toMatchObject({ picked: true, many: 2, sql: 'SELECT 1;\n SELECT 2' })
  editor.close()
  opened('SELECT 1; SELECT 2|\n-- two; of them\n|') // comments and blanks are nothing to run
  expect(editor.part()).toMatchObject({ sql: 'SELECT 2', picked: false })
})
it('a text of one statement is sent with the comments before it, also when all of it is picked', () => {
  for (const marked of ['-- why\nSELECT 1; -- done\n|', '|-- why\nSELECT 1; -- done\n|', '-- why\n|SELECT 1|; -- done\n']) {
    opened(marked)
    expect(editor.part(), marked).toMatchObject({ sql: '-- why\nSELECT 1', whole: true })
    editor.close()
  }
  opened('SELECT 1 -- done\n') // no `;` ends it, so this is in it
  expect(editor.part()).toMatchObject({ sql: 'SELECT 1 -- done\n', whole: true })
  editor.close()
  opened('')
  expect(editor.part()).toMatchObject({ sql: '', whole: true })
})
it.each([
  ['sqlite', 'select id from orders;\nselect 2|;', 'select id from orders'],
  ['oracle', 'select id\nfrom dual;\nselect 2| from dual\n/', 'select id\nfrom dual'],
])('on %s a second statement that Ctrl+/ comments out leaves the first as it was', (engine, marked, first) => {
  const view = opened(marked, { engine })
  press(view, '/', { ctrlKey: true })
  expect(editor.text()).toContain('-- select 2')
  expect(editor.part()).toMatchObject({ sql: first, whole: true, of: 1 })
})
it('the line of a / on Oracle is not sent, and is on another engine', () => {
  opened('SELECT 1\nFROM dual\n/\n', { engine: 'oracle' })
  expect(editor.part()).toMatchObject({ sql: 'SELECT 1\nFROM dual', whole: true })
  editor.close()
  opened('SELECT 1\nFROM dual\n/\n', { engine: 'postgres' })
  expect(editor.part()).toMatchObject({ sql: 'SELECT 1\nFROM dual\n/\n', whole: true })
})
it('its lines have a bar, and the page hears of each move that changes them', () => {
  const view = opened(TWO)
  const barred = () => [...view.contentDOM.querySelectorAll('.is-run')].map((line) => line.textContent)
  const numbers = () => [...view.dom.querySelectorAll('.cm-lineNumbers .is-run')].map((one) => one.textContent)
  expect([barred(), numbers()]).toEqual([['SELECT 1;'], ['1']])
  view.dispatch({ selection: { anchor: 20 } })
  expect([barred(), numbers()]).toEqual([["SELECT ';' AS a,", '  b', 'FROM t; -- done'], ['3', '4', '5']])
  expect(chosen.at(-1)).toMatchObject({ no: 2, of: 2, lines: [3, 5] })
  view.dispatch({ changes: { from: 0, to: 11 } })
  expect(chosen.at(-1)).toMatchObject({ no: 1, of: 1, lines: [1, 3] })
})
it('a text that nothing here runs has none', () => {
  const view = opened('SELECT 1', { runs: false })
  expect(view.dom.querySelector('.is-run')).toBeNull()
})
it('the same text is cut in another way for another engine', () => {
  opened("SELECT q'[it's; so]' FROM t; SELECT 2")
  expect(editor.part().sql).toBe("SELECT q'[it's; so]' FROM t")
  editor.written('sqlite')
  expect(editor.part().sql).toBe("SELECT q'[it's")
  expect(chosen.at(-1)).toMatchObject({ of: 2 })
})
it('a very long text has no bar, and its statement is found when it runs', () => {
  const view = opened(`${'SELECT 1;\n'.repeat(COLOURED_MAX / 10 + 1)}SELECT 2`)
  expect(chosen.filter((one) => one)).toEqual([])
  view.dispatch({ selection: { anchor: view.state.doc.length } })
  expect(chosen.at(-1)).toBeUndefined() // a step of the cursor: it is asked once that stands still
  expect(editor.part()).toMatchObject({ sql: 'SELECT 2', whole: false })
})

/** Run what the cursor chooses, and hear that `length` letters at `line` and `column` of it are wrong. */
function refused(line: number, column: number, length: number): number | null {
  editor.sends(editor.part())
  return editor.wrong({ line, column, length })
}
const marked = (view: EditorView) => [...view.contentDOM.querySelectorAll('.sql-wrong')].map((one) => one.textContent).join('')
it('the wrong word is marked in the box, and the cursor stands behind it', () => {
  const view = opened("SELECT 1;\n-- Hà Nội\n|SELECT 'Hà \u{1f600}',\tregin\nFROM t;")
  expect(refused(1, 16, 5)).toBe(3) // its column counts characters, as the server does
  expect([marked(view), now(view)]).toEqual(['regin', "SELECT 1;\n-- Hà Nội\nSELECT 'Hà \u{1f600}',\tregin|\nFROM t;"])
  expect([...view.dom.querySelectorAll('.cm-lineNumbers .is-wrong')].map((one) => one.textContent)).toEqual(['3'])
  expect(refused(2, 1, 4)).toBe(4)
  expect(marked(view)).toBe('FROM')
})
it.each([
  ['|SELECT o.regin FROM o', 1, 8, 7, 'o.regin'],
  ['|SELECT %(day)s FROM o', 1, 8, 7, '%(day)s'],
  ['|SELECT o."Regin nào" FROM o', 1, 8, 13, 'o."Regin nào"'],
  ['|SELECT id) FROM o', 1, 10, 1, ')'],
  ["|SELECT '\u{1f600}\u{1f600}\u{1f600}\u{1f600}',a,regin FROM o", 1, 17, 5, 'regin'], // each is one character
  ["|SELECT \u{1f600}\u{1f600}x, a", 1, 8, 3, '\u{1f600}\u{1f600}x'],
  ["SELECT 1;\r\n|SELECT o\r\n.\r\nregin, 1\r\nFROM o", 1, 8, 11, 'o.regin'], // on three lines
  ["SELECT 1;\r\n|SELECT 'it", 1, 8, 99, "'it"], // no more than was sent
  ['a, |b, regin|, c', 1, 4, 5, 'regin'], // of the picked words, on the line where they begin
  ['a,\n |b,\n  regin|, c', 2, 3, 5, 'regin'],
])('in %j line %i, column %i, %i letters are %s', (text, line, column, length, word) => {
  const view = opened(text)
  expect(refused(line, column, length)).not.toBeNull()
  expect(marked(view)).toBe(word)
  expect(view.state.selection.main.empty).toBe(true) // the next run would send the word alone
})
it('a place that holds nothing marks nothing, and has its line', () => {
  const view = opened('\n|')
  expect(refused(1, 1, 0)).toBe(1)
  expect(marked(view)).toBe('')
})
it('the mark goes with the text around it, and goes away when it is touched', () => {
  const view = opened('SELECT 1;\n|SELECT regin FROM t')
  refused(1, 8, 5)
  view.dispatch({ changes: { from: 0, insert: '-- one\n' } })
  expect(marked(view)).toBe('regin')
  view.dispatch({ changes: { from: 29, insert: 'o' } })
  expect(view.state.doc.toString()).toContain('regino')
  expect(marked(view)).toBe('')
})
it('the next run takes the mark away', () => {
  const view = opened('SELECT regin FROM t|')
  refused(1, 8, 5)
  editor.sends(editor.part())
  expect(marked(view)).toBe('')
})
it('what was typed since is not marked, and a cursor that went elsewhere stays there', () => {
  const view = opened('SELECT 1;\n|SELECT regin FROM t')
  editor.sends(editor.part())
  view.dispatch({ changes: { from: 0, insert: '-- one\n' }, selection: { anchor: 3 } })
  expect(editor.wrong({ line: 1, column: 8, length: 5 })).toBe(3)
  expect([marked(view), view.state.selection.main.head]).toEqual(['regin', 3])
})
it('nothing is marked in words that were changed since they were sent, or where there are none', () => {
  const view = opened('SELECT regin FROM t|')
  editor.sends(editor.part())
  expect(editor.wrong({ line: 9, column: 1, length: 1 })).toBeNull()
  view.dispatch({ changes: { from: 0, to: 6, insert: 'select' } })
  expect([editor.wrong({ line: 1, column: 8, length: 5 }), marked(view)]).toEqual([null, ''])
})
