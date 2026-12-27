// What a `[[` may go on with: the names of what there is, asked for as they are typed, and the document
// that would be made when nothing is called so. The brackets and the letters behind them are text like
// any other until one is chosen. Behind `![[` it is the library's files.
//
// Enter takes what is marked, and only what was found for the letters that are there now: while the
// answer to the last of them is on its way it does nothing, for a moment, as a line end in the middle of
// a link is never meant.
import { isolateHistory } from '@codemirror/commands'
import { type EditorState, Facet, Prec, StateEffect, StateField } from '@codemirror/state'
import { type Command, EditorView, keymap, showTooltip, type Tooltip, ViewPlugin, type ViewUpdate } from '@codemirror/view'
import { folded } from '../marks'
import type { Put } from './files'
import { chosen } from './held'
import { drawing, type Listed, type Row, saysOf, turned } from './listbox'
import { isCode } from './lists'
import { isOpenCode } from './menu'
import { standsAt } from './stands'

/** What a link may lead to: `link` is between the brackets of the one that does. */
export interface Offer extends Row { link: string }
export interface Offered {
  names: readonly Offer[]
  /** The document that would be made; null when what is typed leads somewhere, or is no title. */
  new: { title: string; link: string } | null
}
/** The link to a document that is made: whether it stands there still, as it was put. */
export interface Made extends Put { stands: () => boolean }
/** What the page does for it. */
export interface Naming {
  /** What may be named by `typed`; `shown` behind `![[`. */
  find: (typed: string, shown: boolean, signal: AbortSignal) => Promise<Offered>
  /** Make that document: the text links to it already. */
  make: (title: string, link: Made) => void
}

/** `makes`: the title of the document that is made as it is taken. */
interface Taken extends Offer { makes?: string }
interface Answer {
  /** What was typed when it was asked for. */
  of: string
  rows: readonly Taken[]
  foot: string
}
interface Open extends Listed {
  /** Behind its brackets. */
  from: number
  typed: string
  shown: boolean
  rows: readonly Taken[]
  of: string | null
  /** Until when Enter waits for the answer. */
  until: number
}
const ID = 'cm-links'
const LONGEST = 200 // an artifact's name is no longer
const PATIENCE = 1000 // ms
const PAUSE = 60 // ms between two letters: whoever types on asks once
const MORE = '# link a heading, | show other text'
const turns = StateEffect.define<number>()
const closes = StateEffect.define<null>()
const came = StateEffect.define<Answer>()

/** The list of the `[[` that ends at `from`, with the cursor behind what is typed after it. */
function openAt(state: EditorState, from: number, was?: Open): Open | null {
  const { main, ranges } = state.selection
  if (state.readOnly || ranges.length > 1 || !main.empty || main.head < from || main.head > state.doc.lineAt(from).to) return null
  const typed = state.sliceDoc(from, main.head)
  if (state.sliceDoc(from - 2, from) !== '[[' || typed.length > LONGEST || /^[\s[]|\[\[|\]\]/.test(typed)) return null
  if (was?.typed === typed) return { ...was, from }
  return {
    from, typed, shown: state.sliceDoc(from - 3, from - 2) === '!', until: performance.now() + PATIENCE,
    rows: was?.rows ?? [], at: was?.at ?? -1, foot: was?.foot ?? '', of: was?.of ?? null,
  }
}
const list = StateField.define<Open | null>({
  create: () => null,
  update(was, tr) {
    const { changes, docChanged, effects, selection, state } = tr
    let now = was
    for (const effect of effects) {
      if (effect.is(closes)) return null
      if (effect.is(turns) && now) now = { ...now, at: effect.value }
      if (effect.is(came) && now?.typed === effect.value.of) now = { ...now, ...effect.value, at: effect.value.rows.length ? 0 : -1 }
    }
    if (!docChanged && !selection) return now
    if (docChanged && (tr.isUserEvent('input.type') || tr.isUserEvent('input.menu'))) {
      const { head } = state.selection.main
      const line = state.doc.lineAt(head)
      let typed = false // now, and not one that the cursor came to
      changes.iterChangedRanges((_from, _to, start, end) => { typed ||= start < head && end >= head })
      if (typed && /(?:^|[^[\\])\[\[$/.test(state.sliceDoc(Math.max(line.from, head - 3), head)) && !isCode(state, head) && !isOpenCode(line.text.slice(0, head - line.from))) return openAt(state, head)
    }
    return now && openAt(state, changes.mapPos(now.from, -1), now)
  },
  provide: (field) => [
    showTooltip.from(field, (now) => (now && (now.rows.length || now.foot) ? tooltip(now) : null)),
    EditorView.contentAttributes.from(field, (now) => saysOf(ID, now)),
  ],
})

/** The link whose document was made here: the Undo of that takes the brackets away too, and leaves the
 * words that were typed. */
function made(view: EditorView, from: number, link: string, words: string): Made {
  const { now, line, put } = standsAt(view, from, from + link.length)
  return {
    stands: () => now() === link,
    out() {
      if (now() === null) return false
      if (now() === link) put(words)
      return ![']]', '|', '#'].some((end) => line().includes(link.slice(0, -2) + end)) // it leads there still
    },
    again() { if (now() === words) put(link) },
  }
}

const LINKS = /\[\[[^[\]]*\]\]/g
/** What is put between two brackets at `from` to `to`: in a row of a table, whose cells end at a `|`, with
 * a backslash before each. */
function fitting({ doc }: EditorState, link: string, from: number, to: number): string {
  const line = doc.lineAt(from)
  const around = [doc.sliceString(line.from, from), doc.sliceString(to, line.to)]
  if (!around.some((part) => part.replace(LINKS, '').includes('|'))) return link
  return link.replace(/\\[^]|\|/g, (one) => (one === '|' ? '\\|' : one))
}

const page = Facet.define<Naming, Naming | null>({ combine: ([first = null]) => first })

function choose(view: EditorView, at: number): boolean {
  const now = view.state.field(list)
  const one = now?.rows[at]
  if (!now || !one || now.of !== now.typed) return false
  const { head } = view.state.selection.main
  const link = fitting(view.state, one.link, now.from - 2, head)
  chosen(view)
  view.focus()
  view.dispatch({
    changes: { from: now.from, to: head, insert: `${link}]]` }, selection: { anchor: now.from + link.length + 2 },
    effects: closes.of(null), annotations: isolateHistory.of('full'), scrollIntoView: true, userEvent: 'input.link',
  })
  if (one.makes !== undefined) view.state.facet(page)?.make(one.makes, made(view, now.from - 2, `[[${link}]]`, one.makes))
  return true
}
const turn = (by: number): Command => (view) => {
  const now = view.state.field(list)
  if (!now?.rows.length) return false
  if (now.of === now.typed) view.dispatch({ effects: turns.of(turned(now.at, by, now.rows.length)) })
  return true
}
const keys = Prec.highest(keymap.of([
  { key: 'ArrowDown', run: turn(1) }, { key: 'ArrowUp', run: turn(-1) },
  { key: 'Enter', run(view) {
    const now = view.state.field(list)
    return !!now && (choose(view, now.at) || (now.of !== now.typed && performance.now() < now.until))
  } },
  { key: 'Escape', run(view) {
    const now = view.state.field(list)
    if (!now?.rows.length && !now?.foot) return false
    view.dispatch({ effects: closes.of(null) }) // the brackets stay, as they were typed
    return true
  } },
]))

async function answerTo(find: Naming['find'], { typed, shown }: Open, signal: AbortSignal): Promise<Answer> {
  try {
    const { names, new: other } = await find(typed, shown, signal)
    const makes = other === null ? [] : [{ name: `New note “${other.title}”`, sign: 'Inbox', link: other.link, makes: other.title }]
    const hit = folded(typed).trim()
    return { of: typed, rows: [...names.map((one) => (hit.length > 1 ? { ...one, hit } : one)), ...makes], foot: names.length && !shown ? MORE : '' }
  } catch (error) {
    return { of: typed, rows: [], foot: `What there is could not be asked for: ${error instanceof Error ? error.message : 'no answer came'}` }
  }
}
const asks = ViewPlugin.define((view) => {
  let pause: number | undefined
  let going: AbortController | undefined
  const stop = () => {
    clearTimeout(pause)
    going?.abort()
  }
  async function ask(now: Open): Promise<void> {
    const find = view.state.facet(page)?.find
    if (!find) return
    const { signal } = going = new AbortController()
    const answer = await answerTo(find, now, signal)
    if (!signal.aborted) view.dispatch({ effects: came.of(answer) })
  }
  return {
    update({ state, startState }: ViewUpdate) {
      const [now, was] = [state.field(list), startState.field(list)]
      if (now?.typed === was?.typed && now?.shown === was?.shown) return
      stop()
      if (now) pause = window.setTimeout(() => { void ask(now) }, was ? PAUSE : 0)
    },
    destroy: stop,
  }
})
const left = EditorView.domEventObservers({ blur(_event, view) { if (view.state.field(list)) view.dispatch({ effects: closes.of(null) }) } })

const tooltip = ({ from }: Open): Tooltip => ({ pos: from, create, above: false, arrow: false })
const create = drawing({ id: ID, label: 'What to link to', now: (state) => state.field(list), take: choose })

/** `naming`: what the page finds and makes. */
export const linkNames = (naming: Naming) => [page.of(naming), list, keys, asks, left]
