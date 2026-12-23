// A text in the editor, and back: letter for letter, whatever was done to it meanwhile.
import { history, redo, undo } from '@codemirror/commands'
import { EditorState, Transaction, type TransactionSpec } from '@codemirror/state'
import { expect, it } from 'vitest'
import { exact, opening, showing, textOf } from '../src/editor/exact'

const opened = (text: string) => {
  const { doc, own } = opening(text)
  return EditorState.create({ doc, extensions: [exact(own), history()] })
}
/** An editor without its view: what a command does to its state. */
class Typed {
  state: EditorState
  constructor(text: string) { this.state = opened(text) }
  get text() { return textOf(this.state) }
  dispatch = (tr: Transaction) => { this.state = tr.state }
  do(spec: TransactionSpec) { this.state = this.state.update(spec).state; return this }
  undo() { undo({ state: this.state, dispatch: this.dispatch }); return this }
  redo() { redo({ state: this.state, dispatch: this.dispatch }); return this }
}
/** Each typed key its own step back. */
const step = Transaction.userEvent.of('input.paste')

const TEXTS = {
  blank: '', 'one line': 'a', 'no end': 'a\nb', LF: 'a\nb\n', CRLF: 'a\r\nb\r\n', CR: 'a\rb\r', mixed: 'a\r\nb\nc\rd\r\n\n\r\r\n',
  'only ends': '\n\r\n\r\r\n\n', 'spaces and tabs': '\t a \t\n   \n\n',
  odd: '\ufeffa\0b\x01\x0b\x0c\u0085\u2028\u2029\x1b\n\u200b\u202e', letters: '🙂👩‍👩‍👧 e\u0301 שלום مرحبا\r\n',
}
it.each(Object.entries(TEXTS))('%s comes back as it was', (_name, text) => {
  expect(textOf(opened(text))).toBe(text)
})

it('a long text comes back as it was, and at once', () => {
  const text = 'a line of it\r\n'.repeat(300_000) + 'an odd one\n'.repeat(1000)
  const began = performance.now()
  expect(textOf(opened(text)) === text).toBe(true)
  expect(performance.now() - began).toBeLessThan(5000)
})

it('a new line ends as most of the text does', () => {
  expect(new Typed('a\r\nb\nc\r\n').do({ changes: { from: 1, insert: '\n' } }).text).toBe('a\r\n\r\nb\nc\r\n')
  expect(new Typed('a\nb').do({ changes: { from: 0, insert: 'x\r\ny\rz\n' } }).text).toBe('x\ny\nz\na\nb')
  expect(new Typed('').do({ changes: { from: 0, insert: 'x\n' } }).text).toBe('x\n')
})

it('what is not touched keeps its line ends, and what is taken back gets its own', () => {
  const mixed = 'one\r\ntwo\nthree\r\nfour\rfive\r\n'
  const typed = new Typed(mixed).do({ changes: { from: 5, to: 5, insert: '!' }, annotations: step })
  expect(typed.text).toBe('one\r\nt!wo\nthree\r\nfour\rfive\r\n')
  typed.do({ changes: { from: 0, to: typed.state.doc.length }, annotations: step })
  expect(typed.text).toBe('')
  typed.do({ changes: { from: 0, insert: 'other\nwords' }, annotations: step })
  expect(typed.text).toBe('other\r\nwords')
  expect(typed.undo().undo().text).toBe('one\r\nt!wo\nthree\r\nfour\rfive\r\n')
  expect(typed.redo().text).toBe('')
  expect(typed.undo().undo().text).toBe(mixed)
})

it('two lone line ends that come together stay two', () => {
  const typed = new Typed('a\rx\nb').do({ changes: { from: 2, to: 3 } })
  expect(typed.state.doc.lines).toBe(3)
  expect(typed.text.split(/\r\n|\r|\n/)).toEqual(['a', '', 'b'])
  expect(textOf(opened(typed.text))).toBe(typed.text)
})

it('a text that came from elsewhere takes the place of this one, and undo leaves it there', () => {
  const typed = new Typed('one\ntwo\nthree\n').do({ changes: { from: 0, insert: 'my ' }, annotations: step })
  typed.do({ selection: { anchor: 5 } })
  const other = 'my one\r\ntwo and more\r\nthree\r\n'
  const now = showing(typed.state, other)
  typed.do(now)
  expect(typed.text).toBe(other)
  expect(typed.state.selection.main.anchor).toBe(5)
  typed.do({ changes: { from: 0, insert: '\n' } })
  expect(typed.text).toBe(`\r\n${other}`)
  typed.undo().undo()
  expect(typed.text).toBe('one\r\ntwo and more\r\nthree\r\n')
  expect(new Typed('a\nb').do(showing(opened('a\nb'), 'a\nb')).text).toBe('a\nb')
})

/** A generator that gives the same numbers each time. */
function numbers(seed: number) {
  let at = seed
  return (below: number) => { at = (at * 1103515245 + 12345) % 2147483648; return Math.floor((at / 2147483648) * below) }
}
it('any changes, taken back, leave the very text there was', () => {
  const pieces = ['a', '\n', '\r\n', '\r', 'word ', '\t', '🙂', '\0', '']
  for (let seed = 1; seed <= 150; seed += 1) {
    const next = numbers(seed)
    const some = () => Array.from({ length: next(12) }, () => pieces[next(pieces.length)]).join('')
    const first = some()
    const typed = new Typed(first)
    const seen = [first]
    for (let i = 0; i < 8; i += 1) {
      const { length } = typed.state.doc
      const [a, b] = [next(length + 1), next(length + 1)]
      const before = typed.state
      typed.do({ changes: { from: Math.min(a, b), to: Math.max(a, b), insert: before.toText(some()) }, annotations: step })
      if (typed.state.doc.eq(before.doc) && typed.text === seen.at(-1)) { typed.state = before; continue }
      seen.push(typed.text)
      expect(textOf(opened(typed.text)), `seed ${seed}`).toBe(typed.text)
      expect(opening(typed.text).doc.eq(typed.state.doc), `seed ${seed}`).toBe(true)
    }
    for (const text of seen.slice(0, -1).reverse()) expect(typed.undo().text, `seed ${seed}`).toBe(text)
    for (const text of seen.slice(1)) expect(typed.redo().text, `seed ${seed}`).toBe(text)
  }
})
