// The places of a text that hold the words it was found by, lit until Esc: `found.ts` says which they are,
// by the rule of the search that found it. The text's own find (Ctrl+F) is another thing: it finds what is
// typed there letter by letter, and replaces it; so it puts these out as it opens.
//
// They are of the text as it was when it opened: a place whose letters are changed is lit no more, and what
// is typed since is not looked through. A step that is taken back or done again, and a text that came from
// elsewhere, are looked through anew: what stood there may be back.
import { closeSearchPanel, searchPanelOpen } from '@codemirror/search'
import { type EditorState, Facet, Prec, type Range, RangeSet, StateEffect, StateField, Transaction } from '@codemirror/state'
import { type Command, Decoration, type DecorationSet, EditorView, keymap } from '@codemirror/view'
import { type Match, matchesOf, placeOf } from '../found'
import { textOf } from './exact'
import { goAnd } from './sight'

/** What shows of them. */
export interface Lit {
  /** How many are lit now. */
  count: number
  /** Which of them the cursor is at, from 1; null for none. */
  at: number | null
}
/** Hears what is lit, as that changes; null when nothing is any more. */
export type Hears = (now: Lit | null) => void

const page = Facet.define<Hears>()
/** The words that were typed, and the places that hold them. */
interface Found { typed: string; places: DecorationSet }
const lights = StateEffect.define<Found | null>()
const one = Decoration.mark({ class: 'cm-lit' })
const now = Decoration.mark({ class: 'cm-lit-now' })

/** One that has no letter can't be lit: the editor would stop at it, and the text with it. */
const places = (matches: readonly Match[]): DecorationSet => Decoration.set(matches.filter(({ from, to }) => to > from).map(({ from, to }) => one.range(from, to)))
/** Whether what stood in the text before may stand there again. */
const isAnew = (change: Transaction) => change.isUserEvent('undo') || change.isUserEvent('redo') || change.annotation(Transaction.addToHistory) === false

/** Null while no words were looked for, or once they are put out. */
const field = StateField.define<Found | null>({
  create: () => null,
  update(lit, change) {
    const { changes, docChanged, effects, newDoc } = change
    if (lit && docChanged && isAnew(change)) lit = { typed: lit.typed, places: places(matchesOf(newDoc.toString(), lit.typed)) }
    else if (lit?.places.size && docChanged) {
      let left = lit.places
      changes.iterChangedRanges((from, to) => {
        left = left.update({ filterFrom: from, filterTo: to, filter: (start, end) => start >= to || end <= from })
      }, true)
      lit = { typed: lit.typed, places: left.map(changes) }
    }
    for (const effect of effects) if (effect.is(lights)) lit = effect.value
    return lit
  },
  provide: (its) => EditorView.decorations.from(its, (lit) => lit?.places ?? Decoration.none),
})
function placesOf(state: EditorState): { from: number; to: number }[] {
  const all: { from: number; to: number }[] = []
  for (const each = state.field(field)?.places.iter(); each?.value; each.next()) all.push({ from: each.from, to: each.to })
  return all
}
function litIn(state: EditorState): Lit | null {
  if (!state.field(field)) return null
  const all = placesOf(state)
  const at = all.findIndex(({ from }) => from === state.selection.main.head)
  return { count: all.length, at: at < 0 ? null : at + 1 }
}
const atCursor = EditorView.decorations.compute([field, 'selection'], (state) => {
  const { head } = state.selection.main
  const its: Range<Decoration>[] = []
  state.field(field)?.places.between(head, head, (from, to) => { if (from === head) its.push(now.range(from, to)) })
  return RangeSet.of(its)
})

/** To the next one after the cursor, or the one before it: after the last comes the first. */
export const stepLit = (by: 1 | -1): Command => (view) => {
  const [all, { head }] = [placesOf(view.state), view.state.selection.main]
  if (!all.length) return false
  const to = by > 0 ? all.find(({ from }) => from > head) ?? all[0] : all.findLast(({ from }) => from < head) ?? all.at(-1)
  goAnd(view, to?.from ?? head)
  return true
}
export const putOut: Command = (view) => {
  if (!view.state.field(field)) return false
  view.dispatch({ effects: lights.of(null) })
  return true
}
/** The places of `text`, whose lines may end with two letters, in what the editor holds, where each end is one. */
function inDoc(text: string, matches: readonly Match[]): Match[] {
  let [gone, next] = [0, text.indexOf('\r\n')]
  const at = (place: number) => {
    for (; next >= 0 && next < place; next = text.indexOf('\r\n', next + 2)) gone += 1
    return place - gone
  }
  return matches.map(({ from, to, word }) => ({ from: at(from), to: at(to), word }))
}
/** Light the places that hold what was `typed`. `snippet`: go to the one that a hit showed so; false when it
 * is not there any more, and then the cursor goes to the start. Null: it stays where it is. */
export function light(view: EditorView, typed: string, snippet: string | null): boolean {
  const text = textOf(view.state)
  const found = matchesOf(text, typed)
  const matches = inDoc(text, found)
  closeSearchPanel(view)
  view.dispatch({ effects: lights.of({ typed, places: places(matches) }) })
  if (snippet === null) return true
  const at = placeOf(text, found, snippet)
  goAnd(view, at === null ? 0 : matches[at]?.from ?? 0)
  return at !== null
}

export const lit = (hears: Hears) => [
  page.of(hears), field, atCursor,
  // before what the text itself does with Esc, and after a menu or a preview that is open
  Prec.high(keymap.of([{ key: 'F3', run: stepLit(1), shift: stepLit(-1) }, { key: 'Escape', run: putOut }])),
  EditorView.updateListener.of(({ state, startState, view }) => {
    if (state.field(field) && searchPanelOpen(state) && !searchPanelOpen(startState)) return void putOut(view)
    if (state.field(field) === startState.field(field) && (!state.field(field) || state.selection.eq(startState.selection))) return
    for (const hear of state.facet(page)) hear(litIn(state))
  }),
]
