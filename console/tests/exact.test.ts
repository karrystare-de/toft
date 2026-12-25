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

it.each(Object.entries(TEXTS))('%s: its parts, each to the letter, add up to it', (_name, text) => {
  const state = opened(text)
  const end = state.doc.length
  for (let from = 0; from <= end; from++) for (let to = from; to <= end; to++) {
    expect([0, from, to].map((at, no) => textOf(state, at, [from, to, end][no])).join('')).toBe(text)
  }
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

it('one that differs in several places leaves what is typed between them to be taken back', () => {
  const typed = new Typed('one\ntwo\n\nlast\n').do({ changes: { from: 7, insert: 'A' }, annotations: step })
  typed.do({ changes: { from: 8, insert: 'B' }, annotations: step }).do({ selection: { anchor: 9 } })
  typed.do(showing(typed.state, 'ONE\ntwoAB\n\nfour\nlast one\n'))
  expect([typed.text, typed.state.selection.main.anchor]).toEqual(['ONE\ntwoAB\n\nfour\nlast one\n', 9])
  expect(typed.undo().text).toBe('ONE\ntwoA\n\nfour\nlast one\n')
  expect(typed.undo().text).toBe('ONE\ntwo\n\nfour\nlast one\n')
  expect(typed.redo().redo().text).toBe('ONE\ntwoAB\n\nfour\nlast one\n')
})

it('any text shows in place of any other, letter for letter', () => {
  const lines = ['a\n', 'b\r\n', 'c c\n', '\n', '\r', '🙂\n', 'same\n', 'end']
  for (let seed = 1; seed <= 400; seed += 1) {
    const next = numbers(seed)
    const some = () => Array.from({ length: next(14) }, () => lines[next(lines.length)]).join('')
    const [first, other] = [some(), some()]
    const typed = new Typed(first).do(showing(opened(first), other))
    expect(typed.text, `seed ${seed}`).toBe(other)
    for (const { from, to } of changed(first, other)) expect([half(first, from), half(first, to)], `seed ${seed}`).toEqual([false, false])
  }
})
const half = (text: string, at: number) => /[\ud800-\udbff]/.test(opening(text).doc.toString()[at - 1] ?? '')
const changed = (first: string, other: string) => {
  const found: { from: number; to: number }[] = []
  const state = opened(first)
  state.update(showing(state, other)).changes.iterChanges((from, to) => { found.push({ from, to }) })
  return found
}

it('a long text takes the place of another at once', () => {
  const text = Array.from({ length: 200_000 }, (_, i) => `line ${i % 5000} of it\n`)
  const state = opened(text.join(''))
  const other = ['first\n', ...text.slice(0, 90_000), 'between\n', ...text.slice(90_100)].join('')
  const began = performance.now()
  expect(textOf(state.update(showing(state, other)).state) === other).toBe(true)
  expect(performance.now() - began).toBeLessThan(3000)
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
