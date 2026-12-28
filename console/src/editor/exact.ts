// A text in the editor, and back, letter for letter. The editor holds lines, and tells no line
// end from another: here is how each line ends. Most end alike, and so does each new one; the
// others are marked, and a mark goes and comes back (undo) with the line end it is on.
import { history, invertedEffects } from '@codemirror/commands'
import {
  type ChangeDesc, ChangeSet, type EditorState, type Extension, RangeSet, RangeSetBuilder, RangeValue, StateEffect, StateField, Text, Transaction,
  type TransactionSpec,
} from '@codemirror/state'
import { EditorView, type ViewUpdate } from '@codemirror/view'
import { changesOf } from './differ'

type End = '\n' | '\r\n' | '\r'
/** The mark of a line end that is not as most are. It goes when what it is on is deleted. */
class Odd extends RangeValue {
  override startSide = 1
  override endSide = -1
  readonly end: End
  constructor(end: End) {
    super()
    this.end = end
  }
  override eq(other: Odd): boolean { return other.end === this.end }
}
const ODD: Record<End, Odd> = { '\n': new Odd('\n'), '\r\n': new Odd('\r\n'), '\r': new Odd('\r') }
interface Ends {
  own: End
  odd: RangeSet<Odd>
}
interface Place { at: number; end: End }
/** The marks that went with what was deleted, where they stand once it is taken back, and `back`, the change that
 * does that. */
interface Gone { places: Place[]; back: ChangeDesc }

/** CodeMirror's history maps this in two ways, and has one word for both: by a change that comes after it, as an
 * effect is mapped everywhere (one step joins another, `ChangeSet`), and by one that was made to the text as it is
 * now, before anything is taken back (somebody else's, a `ChangeDesc`). A place is of the text after `back`, so for
 * the second it is moved by what that change is there. */
const again = StateEffect.define<Gone>({
  map({ places, back }, changes) {
    const isAfter = changes instanceof ChangeSet
    if (changes.length !== (isAfter ? back.newLength : back.length)) return undefined // the marks alone are lost
    const by = isAfter ? changes : changes.mapDesc(back, true)
    return {
      places: places.map(({ at, end }) => ({ at: by.mapPos(at, 1), end })),
      back: isAfter ? back.composeDesc(changes.desc) : back.mapDesc(changes),
    }
  },
})
const others = StateEffect.define<Ends>()

const field = StateField.define<Ends>({
  create: () => ({ own: '\n', odd: RangeSet.empty }),
  update(ends, { changes, effects, docChanged, newDoc }) {
    let { own, odd } = docChanged ? { ...ends, odd: ends.odd.map(changes) } : ends
    for (const effect of effects) {
      if (effect.is(others)) ({ own, odd } = effect.value)
      if (!effect.is(again)) continue
      const isEnd = (at: number) => at < newDoc.length && newDoc.lineAt(at).to === at
      const add = effect.value.places.filter(({ at, end }) => end !== own && isEnd(at)).map(({ at, end }) => ODD[end].range(at, at + 1))
      odd = odd.update({ add, sort: true, filter: (from) => !add.some((one) => one.from === from) })
    }
    return own === ends.own && odd === ends.odd ? ends : { own, odd }
  },
})

/** The marks that go with the changes of `tr`. */
function goneWith({ changes, startState }: Transaction): Place[] {
  const gone: Place[] = []
  changes.iterChangedRanges((start, end) => {
    startState.field(field).odd.between(start, end, (from, to, { end: how }) => {
      if (from >= start && to <= end) gone.push({ at: from, end: how })
    })
  })
  return gone
}
/** A change that is taken back brings the marks back that went with it. */
const marksToo = invertedEffects.of((tr) => {
  const places = goneWith(tr)
  return places.length ? [again.of({ places, back: tr.changes.invertedDesc })] : []
})
/** Whether marks went with the last change of its reader's own. Such a one is a step of its own: joined with
 * another, `back` would not be what takes the two of them back. */
const wentLast = StateField.define<boolean>({
  create: () => false,
  update: (was, tr) => (tr.docChanged && tr.annotation(Transaction.addToHistory) !== false ? goneWith(tr).length > 0 : was),
})
const steps = history({
  joinToEvent: (tr, isBeside) => isBeside && !tr.startState.field(wentLast) && !goneWith(tr).length,
})

/** Of a long text only a part is drawn, with a gap above it. When the browser adds several lines at
 * once (an IME, dictation, a program that types for you), CodeMirror 6.44.5 reads all of the page
 * back, and forgets the line break behind that gap: here it is put back. No browser can take that
 * one away, as the gap is no text to it; only what is typed over a selection from above it does. */
const breakOfTheGap = EditorView.inputHandler.of((view, from, to, text, insert) => {
  const { state, viewport } = view
  const { main } = state.selection
  const its = viewport.from - 1
  if (its < 0 || from < its || to === from || /[^\n]/.test(state.sliceDoc(its, from + 1)) || (!main.empty && main.from <= from)) return false
  const now = `\n${text.replaceAll(/\r\n?/g, '\n')}`
  const changes = state.changes(changesOf(state.sliceDoc(from, to), now).map((one) => ({ from: from + one.from, to: from + one.to, insert: state.toText(now.slice(one.start, one.end)) })))
  const head = Math.min(insert().newSelection.main.head + 1, changes.newLength)
  view.dispatch({ changes, selection: { anchor: head }, scrollIntoView: true, userEvent: 'input.type' })
  return true
})

/** Keeps how each line ends, from what `opening` found, and what can be taken back. */
export const exact = (own: Ends): Extension => [field.init(() => own), marksToo, wentLast, steps, breakOfTheGap]

/** The lines of `text`, and how they end. */
export function opening(text: string): { doc: Text; own: Ends } {
  if (!text.includes('\r')) return { doc: Text.of(text.split('\n')), own: { own: '\n', odd: RangeSet.empty } }
  const ends = (text.match(/\r\n|\r|\n/g) ?? []) as End[]
  const counted = new Map<End, number>()
  for (const end of ends) counted.set(end, (counted.get(end) ?? 0) + 1)
  const own = [...counted].reduce((most, one) => (one[1] > most[1] ? one : most))[0]
  const lines = text.split(/\r\n|\r|\n/)
  const marks = new RangeSetBuilder<Odd>()
  let at = 0
  ends.forEach((end, line) => {
    at += lines[line]?.length ?? 0
    if (end !== own) marks.add(at, at + 1, ODD[end])
    at += 1
  })
  return { doc: Text.of(lines), own: { own, odd: marks.finish() } }
}

/** The text the editor holds, exactly; or a part of it. */
export function textOf(state: EditorState, from = 0, to = state.doc.length): string {
  const { own, odd } = state.field(field)
  if (odd.size === 0) return state.doc.sliceString(from, to, own)
  const parts: string[] = []
  const marks = odd.iter(from)
  while (marks.value && marks.from < from) marks.next()
  let at = from
  let last: End | undefined
  for (const line of state.doc.slice(from, to).iterLines()) {
    parts.push(line)
    at += line.length
    if (at === to) break // the last line has no end
    let end = own
    if (marks.value && marks.from === at) {
      end = marks.value.end
      marks.next()
    }
    // a \n right after a \r would make one line end of the two
    if (end === '\n' && last === '\r' && !line) end = '\r'
    parts.push(last = end)
    at += 1
  }
  return parts.join('')
}

/** What was typed in one of two editors that hold the same text, for the other one. */
export interface Typed { changes: ChangeSet; ends: Ends }
export const typedIn = ({ changes, state }: ViewUpdate): Typed => ({ changes, ends: state.field(field) })
/** What does it there: no step of its reader's own, as in `showing`. */
export const echoing = ({ changes, ends }: Typed): TransactionSpec => ({
  changes, effects: others.of(ends), annotations: Transaction.addToHistory.of(false), filter: false,
})

/** What shows `text` in place of what `state` holds, changing only where they differ, so the
 * cursor and what can be undone stay with their words. It is no step of the reader's own, and goes
 * into a text that is read-only too. */
export function showing(state: EditorState, text: string): TransactionSpec {
  const { doc, own } = opening(text)
  return {
    changes: changesOf(state.doc.toString(), doc.toString()).map(({ from, to, start, end }) => ({ from, to, insert: doc.slice(start, end) })),
    effects: others.of(own),
    annotations: Transaction.addToHistory.of(false),
    filter: false,
  }
}
