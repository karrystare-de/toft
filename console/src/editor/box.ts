// What makes the editor a box for SQL: the keys of one, which statement a run would send, and the
// word that is wrong in the one that was sent.
import { indentLess, indentMore, toggleLineComment } from '@codemirror/commands'
import {
  EditorSelection, EditorState, type Extension, Prec, RangeSet, RangeValue, StateEffect, StateField, type StateCommand, type Text,
} from '@codemirror/state'
import { Decoration, type DecorationSet, EditorView, GutterMarker, gutterLineClass, keymap } from '@codemirror/view'
import { textOf } from './exact'
import { COLOURED_MAX, read } from './sql'
import { type Statement, statementAt, statementsOf } from './statements'
import { type Token, tokensOf } from './tokens'

// -- its keys ---------------------------------------------------------------------------------

/** A new line that begins as this one does, up to the cursor. */
const newLine: StateCommand = ({ state, dispatch }) => {
  if (state.readOnly) return false
  dispatch(state.update(state.changeByRange(({ from, to }) => {
    const { from: start, text } = state.doc.lineAt(from)
    const indent = /^[^\S\n]*/.exec(text.slice(0, from - start))?.[0] ?? ''
    return { changes: { from, to, insert: `\n${indent}` }, range: EditorSelection.cursor(from + 1 + indent.length) }
  }), { scrollIntoView: true, userEvent: 'input' }))
  return true
}

const PAIRS: Record<string, string> = { '(': ')', '[': ']', "'": "'", '"': '"' }
/** Where a bracket or a quote stands that this box closed: only such a one is typed over, or goes
 * with the one it closes. Every other letter that is typed is in the text. */
const closes = StateEffect.define<number>({ map: (at, changes) => changes.mapPos(at, 1) })
class Closed extends RangeValue {
  override startSide = 1 // what is typed before it is before it
  override endSide = -1
}
const CLOSED = new Closed()
const closed = StateField.define<RangeSet<Closed>>({
  create: () => RangeSet.empty,
  update(was, { changes, effects, newSelection, newDoc }) {
    const line = newDoc.lineAt(newSelection.main.head) // whoever leaves the line is done with it
    const add = effects.filter((effect) => effect.is(closes)).map(({ value }) => CLOSED.range(value as number, (value as number) + 1))
    return was.map(changes).update({ add, filter: (from) => from >= line.from && from < line.to })
  },
})
function isClosed(state: EditorState, at: number): boolean {
  let found = false
  state.field(closed).between(at, at + 1, (from) => { found ||= from === at })
  return found
}
/** Whether the cursor stands in a text, a name in quotes or a comment, where a sign is a letter. */
function isInside(state: EditorState, at: number): boolean {
  const { engine } = state.field(read)
  return tokensOf(state.doc.toString(), engine).some(({ kind, from, to }) => {
    if (kind === 'word' || kind === 'other' || at <= from || at > to) return false
    return at < to || goesOn(state.sliceDoc(from, to), engine)
  })
}
/** Whether one more letter after the text, name or comment `part` would be in it too. */
const goesOn = (part: string, engine: string): boolean => (tokensOf(`${part}.`, engine)[0]?.to ?? 0) > part.length

const pairs = EditorView.inputHandler.of((view, from, to, typed) => {
  const { state } = view
  const { main } = state.selection
  if (view.composing || state.readOnly || from !== main.from || to !== main.to || state.doc.length > COLOURED_MAX) return false
  const next = state.sliceDoc(to, to + 1)
  if (from === to && next === typed && isClosed(state, to)) {
    view.dispatch({ selection: { anchor: to + 1 }, scrollIntoView: true, userEvent: 'select' })
    return true
  }
  const closing = PAIRS[typed]
  if (!closing || isInside(state, from)) return false
  if (from === to && (/[^\s),;\]]/.test(next) || (closing === typed && /[\p{L}\p{N}_'"]/u.test(state.sliceDoc(from - 1, from))))) return false
  view.dispatch({
    changes: [{ from, insert: typed }, { from: to, insert: closing }],
    selection: { anchor: from + 1, head: to + 1 },
    effects: closes.of(to + 1), scrollIntoView: true, userEvent: 'input.type',
  })
  return true
})
/** Backspace in a pair that is empty takes both. */
const deletePair: StateCommand = ({ state, dispatch }) => {
  const { empty, head } = state.selection.main
  const opening = head ? state.sliceDoc(head - 1, head) : ''
  if (state.readOnly || !empty || !PAIRS[opening] || PAIRS[opening] !== state.sliceDoc(head, head + 1) || !isClosed(state, head)) return false
  dispatch(state.update({ changes: { from: head - 1, to: head + 1 }, scrollIntoView: true, userEvent: 'delete.backward' }))
  return true
}

// Ctrl on a Mac too, as the line under the box says, and as the page's own keys are
const keys = Prec.high(keymap.of([
  { key: 'Enter', run: newLine, shift: newLine },
  { key: 'Ctrl-/', run: toggleLineComment },
  { key: 'Ctrl-]', run: indentMore },
  { key: 'Ctrl-[', run: indentLess },
  { key: 'Backspace', run: deletePair },
]))

// -- which statement a run sends --------------------------------------------------------------

export interface Chosen {
  /** Its first word and its last. */
  from: number
  to: number
  /** Whether it is words that are picked, and not the statement at the cursor. */
  picked: boolean
  /** Which statement of the text it is, from 1, and of how many. */
  no: number
  of: number
  /** How many statements the picked words hold: more than one do not run. */
  many: number
  /** The lines it is on, from 1. */
  lines: [first: number, last: number]
}
const statementsIn = (state: EditorState): readonly Statement[] => {
  const { engine, statements } = state.field(read)
  return statements ?? statementsOf(state.doc.toString(), engine)
}
/** The words that are picked, else the statement at the cursor; null when there is neither. */
export function chosenIn(state: EditorState): Chosen | null {
  const { engine } = state.field(read)
  const sql = state.doc.toString()
  const statements = statementsIn(state)
  const { from, to, head, empty } = state.selection.main
  const its = (start: number, end: number, more: Pick<Chosen, 'picked' | 'no' | 'many'>): Chosen =>
    ({ from: start, to: end, of: statements.length, lines: [state.doc.lineAt(start).number, state.doc.lineAt(end).number], ...more })
  const picked = empty ? [] : statementsOf(sql.slice(from, to), engine)
  const [first, last] = [picked[0], picked.at(-1)]
  if (first && last) return its(from + first.from, from + last.to, { picked: true, no: 0, many: picked.length })
  const at = statementAt(sql, statements, head)
  const one = statements[at]
  return one ? its(one.from, one.to, { picked: false, no: at + 1, many: 1 }) : null
}
/** What a run sends: the words that are picked, the statement at the cursor, or all of the text. */
export interface Part extends Chosen {
  /** Exactly, with each line's end. */
  sql: string
  /** Whether it is the one statement there is, and so the text itself, without the `;` that ends
   * it and what comes after that. */
  whole: boolean
}
export function partOf(state: EditorState): Part {
  const { doc } = state
  const now = chosenIn(state)
  if (now && (now.of > 1 || (now.picked && !isAll(state, now)))) return { ...now, sql: textOf(state, now.from, now.to), whole: false }
  const [only] = statementsIn(state)
  const to = only && only.end < doc.length ? only.to : doc.length
  return { from: 0, to, picked: false, no: 1, of: 1, many: 1, lines: [1, doc.lineAt(to).number], sql: textOf(state, 0, to), whole: true }
}
/** Whether nothing but comments and a `;` is left beside it. */
const isAll = (state: EditorState, { from, to }: Chosen): boolean => {
  const { engine } = state.field(read)
  return !statementsOf(state.sliceDoc(0, from), engine).length && !statementsOf(state.sliceDoc(to), engine).length
}
class LineClass extends GutterMarker {
  override elementClass: string
  constructor(name: string) {
    super()
    this.elementClass = name
  }
}
const [RUNS, WRONG] = [new LineClass('is-run'), new LineClass('is-wrong')]
const LINE = Decoration.line({ class: 'is-run' })
const startsOf = (doc: Text, [first, last]: Chosen['lines']): number[] =>
  Array.from({ length: last - first + 1 }, (_, i) => doc.line(first + i).from)
/** The lines that a run would send. */
const runs = StateField.define<{ chosen: Chosen | null; lines: number[] }>({
  create: (state) => runsIn(state),
  update: (was, { docChanged, selection, state, effects }) => (docChanged || selection || effects.length ? runsIn(state) : was),
  provide: (field) => [
    EditorView.decorations.from(field, ({ lines }) => Decoration.set(lines.map((at) => LINE.range(at)))),
    gutterLineClass.from(field, ({ lines }) => RangeSet.of(lines.map((at) => RUNS.range(at)))),
  ],
})
function runsIn(state: EditorState): { chosen: Chosen | null; lines: number[] } {
  const chosen = state.field(read).statements && chosenIn(state)
  return { chosen, lines: chosen ? startsOf(state.doc, chosen.lines) : [] }
}

// -- the word that is wrong -------------------------------------------------------------------

/** Where a word is wrong, as the server says it of what it was sent: both from 1, a column in
 * characters. */
export interface At { line: number; column: number }
interface Sent {
  from: number
  to: number
  /** Whether its reader has moved the cursor since. */
  moved: boolean
}
const sending = StateEffect.define<{ from: number; to: number }>()
const wrongs = StateEffect.define<{ from: number; to: number } | null>()

/** What was sent the last time, wherever it is now; null once it was changed. */
const sent = StateField.define<Sent | null>({
  create: () => null,
  update(was, { changes, docChanged, selection, effects }) {
    let now = was
    if (now && docChanged) {
      const { from, to } = now
      let same = true
      changes.iterChangedRanges((start, end) => { same &&= end <= from || start >= to })
      now = same ? { from: changes.mapPos(from, 1), to: changes.mapPos(to, -1), moved: now.moved } : null
    }
    if (now && selection) now = { ...now, moved: true }
    for (const effect of effects) if (effect.is(sending)) now = { ...effect.value, moved: false }
    return now
  },
})
/** The mark of a wrong word: it stays while the text changes around it, and goes as it is touched. */
const wrong = StateField.define<DecorationSet>({
  create: () => Decoration.none,
  update(was, { changes, docChanged, effects }) {
    let now = was
    if (docChanged) now = now.update({ filter: (from, to) => !changes.touchesRange(from, to) }).map(changes)
    for (const effect of effects) {
      if (!effect.is(wrongs)) continue
      now = effect.value ? Decoration.set(Decoration.mark({ class: 'sql-wrong' }).range(effect.value.from, effect.value.to)) : Decoration.none
    }
    return now
  },
  provide: (field) => [
    EditorView.decorations.from(field),
    gutterLineClass.compute([field, 'doc'], (state) => {
      const { value, from } = state.field(field).iter()
      return value ? RangeSet.of(WRONG.range(state.doc.lineAt(from).from)) : RangeSet.empty
    }),
  ],
})

/** The words to mark for letter `at` of `sql`: the name there with what a dot joins to it, or the one
 * sign; and at the end, where nothing stands, what is last. */
function wordsAt(sql: string, engine: string, at: number): { from: number; to: number } | null {
  const own = tokensOf(sql, engine).filter(({ kind }) => kind !== 'comment')
  let i = own.findIndex(({ to }) => to > at)
  if (i < 0) i = own.length - 1
  const first = own[i]
  if (!first) return null
  const isName = (token: Token | undefined) => token?.kind === 'word' || token?.kind === 'name'
  let last = first
  while (isName(last) && sql.slice(own[i + 1]?.from, own[i + 1]?.to) === '.' && isName(own[i + 2])) last = own[i += 2] as Token
  return { from: first.from, to: last.to }
}
/** Remember what is sent, to find a word of it by its line and column later. */
export function send(view: EditorView, from: number, to: number): void {
  view.dispatch({ effects: [sending.of({ from, to }), wrongs.of(null)] })
}
/** Mark the word at `at` of what was sent, and put the cursor behind it, picking nothing, unless its
 * reader went elsewhere. The line it is on in the box; null when what was sent was changed since. */
export function markWrong(view: EditorView, { line, column }: At): number | null {
  const { state } = view
  const was = state.field(sent)
  if (!was) return null
  const { doc } = state
  const no = doc.lineAt(was.from).number + line - 1
  if (no > doc.lines) return null
  const its = doc.line(no)
  const start = line === 1 ? was.from : its.from
  const before = [...doc.sliceString(start, its.to)].slice(0, column - 1).join('')
  const word = wordsAt(doc.sliceString(was.from, was.to), state.field(read).engine, start + before.length - was.from)
  if (!word) return null
  const [from, to] = [was.from + word.from, was.from + word.to]
  view.dispatch({ effects: wrongs.of({ from, to }), ...(was.moved ? {} : { selection: { anchor: to }, scrollIntoView: true }) })
  return no
}

/** `isRun`: whether the page runs what is chosen here, so that its lines have a bar. */
export const box = (isRun: boolean): Extension => [
  EditorState.languageData.of(() => [{ commentTokens: { line: '--' } }]),
  keys, closed, pairs, sent, wrong, isRun ? runs : [],
]
/** What a run would send, as the box marks it; null too for a text that is too long to mark. */
export const chosenNow = (state: EditorState): Chosen | null => state.field(runs, false)?.chosen ?? null
