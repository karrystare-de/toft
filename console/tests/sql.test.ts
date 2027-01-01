// SQL in the editor: in colours by what each piece is, and kept to the letter.
import { EditorView } from '@codemirror/view'
import { afterEach, expect, it } from 'vitest'
import { type Editor, openEditor } from '../src/editor/editor'
import { piecesOf } from '../src/editor/sql'
import { COLOURED_MAX } from '../src/editor/tokens'

const kinds = (sql: string, engine = 'oracle') => piecesOf(sql, engine).map(({ from, to, kind }) => [sql.slice(from, to), kind])

let editor: Editor | undefined
let typed = 0
function opened(text: string, readOnly = false): EditorView {
  typed = 0
  const box = document.body.appendChild(document.createElement('div'))
  editor = openEditor({ box, text, name: 'The SQL of orders', language: 'sql', readOnly, typed: () => { typed += 1 }, untaken: () => undefined })
  return EditorView.findFromDOM(box.shadowRoot?.querySelector('.cm-content') as HTMLElement) as EditorView
}
afterEach(() => { editor?.close(); document.body.replaceChildren() })
const coloured = (view: EditorView) => [...view.contentDOM.querySelectorAll('[class^=sql-]')].map((piece) => [piece.textContent, piece.className])

it('SQL is coloured by what each piece is', () => {
  expect(kinds("SELECT a, 'it''s :no' -- :no\nFROM \"from :x\" /* two\nlines */ WHERE b = :day AND c::text = %(who)s LIMIT 1.5e3")).toEqual([
    ['SELECT', 'word'], ["'it''s :no'", 'text'], ['-- :no', 'comment'], ['FROM', 'word'], ['/* two\nlines */', 'comment'],
    ['WHERE', 'word'], [':day', 'bind'], ['AND', 'word'], ['%(who)s', 'bind'], ['LIMIT', 'word'], ['1.5e3', 'number'],
  ])
  expect(kinds("SELECT 'open\nFROM x")).toEqual([['SELECT', 'word'], ["'open\nFROM x", 'text']])
  expect(kinds('/* open')).toEqual([['/* open', 'comment']])
  expect(kinds('1and 20.5 x2')).toEqual([['1', 'number'], ['and', 'word'], ['20.5', 'number']])
})
it('and by its engine: what is a text on one is none on another', () => {
  expect(kinds("SELECT q'[it's]' FROM t")).toEqual([['SELECT', 'word'], ["q'[it's]'", 'text'], ['FROM', 'word']])
  expect(kinds('SELECT $$ FROM $$ /* a /* b */ */', 'postgres')).toEqual([['SELECT', 'word'], ['$$ FROM $$', 'text'], ['/* a /* b */ */', 'comment']])
  expect(kinds('SELECT [from], `from`', 'sqlite')).toEqual([['SELECT', 'word']])
  expect(kinds('SELECT {a:b}, c[d:e] FROM t WHERE f = $day', 'duckdb')).toEqual([['SELECT', 'word'], ['FROM', 'word'], ['WHERE', 'word'], ['$day', 'bind']])
})
it('the editor shows the colours, also of what is typed', () => {
  const view = opened('SELECT 1')
  expect(coloured(view)).toEqual([['SELECT', 'sql-word'], ['1', 'sql-number']])
  view.dispatch({ changes: { from: 8, insert: ' FROM t' }, userEvent: 'input.type' })
  expect(coloured(view)).toEqual([['SELECT', 'sql-word'], ['1', 'sql-number'], ['FROM', 'sql-word']])
  expect(typed).toBe(1)
})
it('a very long text is shown whole and in one colour, so that no key is a wait', () => {
  const long = `SELECT ${'x, '.repeat(COLOURED_MAX)}`
  const view = opened(long)
  expect([coloured(view), editor?.text()]).toEqual([[], long])
})
it('an edit keeps how each line ends', () => {
  const view = opened('SELECT 1\r\nFROM a\nWHERE b\r\n')
  view.dispatch({ changes: { from: 0, to: 6, insert: 'select' }, userEvent: 'input.type' })
  expect(editor?.text()).toBe('select 1\r\nFROM a\nWHERE b\r\n')
})
it('and one that is read-only is not changed by a key', () => {
  const view = opened('SELECT 1', true)
  view.dispatch({ changes: { from: 0, insert: 'x' }, userEvent: 'input.type' })
  expect([editor?.text(), typed]).toEqual(['SELECT 1', 0])
})
