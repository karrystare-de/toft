// A text in the editor, and back, letter for letter. The editor holds lines, and tells no line
// end from another: here is how each line ends. Most end alike, and so does each new one; the
// others are marked, and a mark goes and comes back (undo) with the line end it is on.
import { invertedEffects } from '@codemirror/commands'
import {
  type EditorState, type Extension, RangeSet, RangeSetBuilder, RangeValue, StateEffect, StateField, Text, Transaction,
  type TransactionSpec,
} from '@codemirror/state'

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

const again = StateEffect.define<Place[]>({
  map: (places, changes) => places.map(({ at, end }) => ({ at: changes.mapPos(at, 1), end })),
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
      const add = effect.value.filter(({ at, end }) => end !== own && isEnd(at)).map(({ at, end }) => ODD[end].range(at, at + 1))
      odd = odd.update({ add, sort: true, filter: (from) => !add.some((one) => one.from === from) })
    }
    return own === ends.own && odd === ends.odd ? ends : { own, odd }
  },
})

/** A change that is taken back brings the marks back that went with it. */
const marksToo = invertedEffects.of(({ changes, startState }) => {
  const gone: Place[] = []
  changes.iterChangedRanges((start, end) => {
    startState.field(field).odd.between(start, end, (from, to, { end: how }) => {
      if (from >= start && to <= end) gone.push({ at: from, end: how })
    })
  })
  return gone.length ? [again.of(gone)] : []
})

/** Keeps how each line ends, from what `opening` found. */
export const exact = (own: Ends): Extension => [field.init(() => own), marksToo]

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

/** The text the editor holds, exactly. */
export function textOf(state: EditorState): string {
  const { doc } = state
  const { own, odd } = state.field(field)
  if (odd.size === 0) return doc.sliceString(0, doc.length, own)
  const parts: string[] = []
  const marks = odd.iter()
  let at = 0
  let last: End | undefined
  for (const line of doc.iterLines()) {
    parts.push(line)
    at += line.length
    if (at === doc.length) break // the last line has no end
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

/** What shows `text` in place of what `state` holds, changing only where they differ, so the
 * cursor and what can be undone stay with their words. It is no step of the reader's own. */
export function showing(state: EditorState, text: string): TransactionSpec {
  const { doc, own } = opening(text)
  const [now, next] = [state.doc.toString(), doc.toString()]
  let start = 0
  const shortest = Math.min(now.length, next.length)
  while (start < shortest && now.charCodeAt(start) === next.charCodeAt(start)) start += 1
  let end = 0
  while (end < shortest - start && now.charCodeAt(now.length - 1 - end) === next.charCodeAt(next.length - 1 - end)) end += 1
  return {
    changes: { from: start, to: now.length - end, insert: doc.slice(start, next.length - end) },
    effects: others.of(own),
    annotations: Transaction.addToHistory.of(false),
  }
}
