// The list of names in a SQL box: what may stand at the cursor (`names.ts`), as it is typed or with
// Ctrl+Space. That comes before all: what is typed comes out as it was typed. So a list that opens by itself
// has nothing marked, and Enter is a line end and Tab leaves the box, until an arrow or Ctrl+Space marks a
// name. While an input method makes a word there is no list; it opens as the word is put in. It asks nobody
// for names: the page says what it knows (`knows`). At the dot of a table whose columns nobody has read it
// says so to the page (`wanting`), and shows them as they come.
import { isolateHistory } from '@codemirror/commands'
import { type EditorState, type Extension, Prec, StateEffect, StateField, type Transaction } from '@codemirror/state'
import { type Command, EditorView, keymap, showTooltip, type Tooltip } from '@codemirror/view'
import { sending } from './box'
import { spend } from './held'
import { drawing, type Listed, saysOf, turned } from './listbox'
import { folded } from '../marks'
import { number } from '../text'
import { type Known, namesAt, type Offer, type ProfileTable } from './names'
import { read, writtenFor } from './sql'
import { COLOURED_MAX } from './tokens'

const MOST = 50 // rows: who has more to choose from types on
const NOTHING = 'Nothing to offer here'
const TOO_LONG = `The text is over ${number(COLOURED_MAX)} letters long: no names are offered`
const ID = 'cm-names'

interface List extends Listed {
  /** The letters whose place a name takes. */
  from: number
  to: number
  offers: readonly Offer[]
  /** What is typed of it, as names are found by it. */
  typed: string
  /** Whether its reader asked for it: its first name is marked then, whatever is typed on. */
  asked: boolean
  /** The table whose columns it is to have, which nobody has read: it has no rows until then. */
  wants?: ProfileTable
  /** It has no rows as there are no names yet: what is said in their place. */
  says?: string
}
interface Now {
  list: List | null
  /** Where the word begins that Esc closed the list for; -1 for none. */
  shut: number
  /** Where the letters end that an input method just put in, or still makes; -1 for none. */
  made: number
}
const NONE: Now = { list: null, shut: -1, made: -1 }

const asks = StateEffect.define<null>()
const turns = StateEffect.define<number>()
/** Close it; `shut`: and leave it closed for the rest of the word. */
const closes = StateEffect.define<{ shut: boolean }>()
/** An input method is done with its word. */
const puts = StateEffect.define<null>()
/** What there is to offer now. */
export const knows = StateEffect.define<Known>()
const known = StateField.define<Known>({
  create: () => ({ tables: [], binds: [], last: [] }),
  update: (was, { effects }) => effects.reduce((now, effect) => (effect.is(knows) ? effect.value : now), was),
})

/** The list as it shows with the one at `at` marked. */
function listed(offers: readonly Offer[], at: number, more: Pick<List, 'from' | 'to' | 'typed' | 'asked'>, says?: string): List {
  const shown = offers.slice(0, MOST)
  const foot = [
    ...(says ? [`${says}.`] : []), ...(offers.length > MOST ? [`${MOST} of ${number(offers.length)}, type on.`] : []), at < 0 ? '↓ to choose' : 'Enter or Tab takes it, Esc closes',
  ].join(' ')
  return { ...more, offers, at, foot, rows: shown.map(({ name, kind }) => ({ name, sign: kind, ...(more.typed.length > 1 && { hit: more.typed }) })) }
}
/** What is offered at the cursor; null when that is nothing. */
function listAt(state: EditorState, asked: boolean): List | null {
  const { main } = state.selection
  const { engine, statements, tokens } = state.field(read)
  if (!main.empty || !statements) return null
  const all = state.field(known)
  const found = namesAt({ sql: state.doc.toString(), engine, tokens, statements }, main.head, all, asked)
  if (found && !found.offers.length) {
    const { from, to, wants, says = '' } = found
    return { from, to, typed: folded(found.typed), offers: [], rows: [], at: -1, asked, wants, says, foot: wants ? all.unread?.(wants) ?? `Nobody has read the columns of ${wants.name}` : says }
  }
  return found && listed(found.offers, asked ? 0 : -1, { from: found.from, to: found.to, typed: folded(found.typed), asked }, found.says)
}
/** Whether what stands from `from` to the cursor is one word, that is typed on. */
const isWord = (state: EditorState, from: number): boolean => from >= 0 && /^[\p{L}\p{M}\p{N}_$#]+$/u.test(state.sliceDoc(from, Math.max(from, state.selection.main.head)))

/** After something was typed or taken back. */
function after({ list, shut }: Now, { changes, isUserEvent, state }: Pick<Transaction, 'changes' | 'state'> & { isUserEvent: (event: string) => boolean }): Now {
  // a word that an input method is making is its own, with the keys that end it
  const isMade = isUserEvent('input.type.compose')
  const typed = isUserEvent('input.type') && !isMade
  const its = shut < 0 ? shut : changes.mapPos(shut, -1)
  const { head } = state.selection.main
  if (!typed && !(list && isUserEvent('delete'))) return { list: null, shut: its, made: isMade ? head : -1 }
  if (typed && isWord(state, its)) return { list: null, shut: its, made: -1 }
  let last = false // whether what changed is before the cursor, and not somewhere else
  changes.iterChangedRanges((_from, _to, start, end) => { last ||= start <= head && end >= head })
  const asked = !!list?.asked && isWord(state, changes.mapPos(list.from, -1))
  return { list: last ? listAt(state, asked) : null, shut: -1, made: -1 }
}
/** The list with the names that are known now, and the same one marked. */
function again(was: List, state: EditorState): List | null {
  const now = listAt(state, was.asked)
  if (!now || was.wants || was.says) return now
  const marked = was.offers[was.at]?.text
  const at = marked === undefined ? -1 : now.offers.slice(0, MOST).findIndex(({ text }) => text === marked)
  return { ...now, at, foot: at < 0 === now.at < 0 ? now.foot : listed(now.offers, at, now).foot }
}

const names = StateField.define<Now>({
  create: () => NONE,
  update(was, tr) {
    const { docChanged, effects, selection, state } = tr
    let now = was
    if (docChanged) now = after(was, { changes: tr.changes, state, isUserEvent: (event) => tr.isUserEvent(event) })
    else if (selection) now = { ...was, list: null, made: selection.main.head === was.made ? was.made : -1 }
    for (const effect of effects) {
      if (effect.is(closes)) now = { ...now, list: null, shut: effect.value.shut && now.list ? now.list.from : now.shut }
      else if (effect.is(puts)) now = { ...now, made: -1, ...(now.made === state.selection.main.head && !isWord(state, now.shut) && { list: listAt(state, false) }) }
      else if (effect.is(sending) || effect.is(writtenFor)) now = { ...now, list: null }
      else if (effect.is(turns) && now.list) now = { ...now, list: listed(now.list.offers, effect.value, now.list) }
      else if (effect.is(knows) && (now.list?.rows.length || now.list?.wants || now.list?.says)) now = { ...now, list: again(now.list, state) }
      else if (effect.is(asks)) {
        const { head } = state.selection.main
        const foot = state.field(read).statements ? NOTHING : TOO_LONG
        now = { ...now, shut: -1, list: listAt(state, true) ?? { from: head, to: head, typed: '', offers: [], rows: [], at: -1, asked: true, foot } }
      }
    }
    return state.readOnly && now.list ? { ...now, list: null } : now
  },
  provide: (field) => [
    showTooltip.from(field, ({ list }) => (list ? tooltip(list) : null)),
    EditorView.contentAttributes.from(field, ({ list }) => saysOf(ID, list)),
  ],
})
const listOf = (state: EditorState): List | null => state.field(names).list

function take(view: EditorView, at: number): boolean {
  const list = listOf(view.state)
  const offer = list?.offers[at]
  if (!list || !offer) return false
  const { to } = list
  const { from = list.from } = offer
  spend(view) // the Enter that takes it, held down, writes no lines
  view.focus()
  view.dispatch({
    changes: { from, to, insert: offer.text }, selection: { anchor: from + offer.text.length }, effects: closes.of({ shut: false }),
    annotations: isolateHistory.of('full'), scrollIntoView: true, userEvent: 'input.complete',
  })
  return true
}
const takeMarked: Command = (view) => take(view, listOf(view.state)?.at ?? -1)
const turn = (by: number): Command => (view) => {
  const list = listOf(view.state)
  if (!list?.rows.length) return false
  view.dispatch({ effects: turns.of(turned(list.at, by, list.rows.length)) })
  return true
}
export const ask: Command = (view) => {
  if (view.state.readOnly) return false
  view.dispatch({ effects: asks.of(null) })
  return true
}
const shut: Command = (view) => {
  if (!listOf(view.state)) return false
  view.dispatch({ effects: closes.of({ shut: true }) })
  return true
}
/** From its first moment on, the keys are the input method's while it makes a word. */
const free = ([key, run]: [string, Command]) => ({ key, run: (view: EditorView) => !view.compositionStarted && run(view) })
const keys = Prec.highest(keymap.of(([
  ['Ctrl-Space', ask], ['ArrowDown', turn(1)], ['ArrowUp', turn(-1)], ['Enter', takeMarked], ['Tab', takeMarked], ['Escape', shut],
] satisfies [string, Command][]).map(free)))
const left = EditorView.domEventObservers({
  blur(_event, view) { if (listOf(view.state)) view.dispatch({ effects: closes.of({ shut: false }) }) },
  // a word that is put in may be typed on, as any: once its letters are in the text, and what its last key does is done
  compositionend({ data }, view) { if (data) setTimeout(() => { if (view.dom.isConnected && !view.composing) view.dispatch({ effects: puts.of(null) }) }) },
})

const tooltip = ({ from }: List): Tooltip => ({ pos: from, create, above: false, arrow: false })
const create = drawing({ id: ID, label: 'Names', now: listOf, take })

/** Tell the page which table's columns the list is to have: once as it comes to that table, and each time its
 * reader asks for it (`asked`). */
export const wanting = (tell: (table: ProfileTable, asked: boolean) => void): Extension => EditorView.updateListener.of(({ startState, state, transactions }) => {
  const { wants } = listOf(state) ?? {}
  if (!wants) return
  const asked = transactions.some(({ effects }) => effects.some((effect) => effect.is(asks)))
  if (asked || wants.number !== listOf(startState)?.wants?.number) tell(wants, asked)
})
export const offers = [known, names, keys, left]
