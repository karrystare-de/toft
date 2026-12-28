// The editor of a text, a document's or a query's: CodeMirror 6, asked for only when one is opened
// (`load.ts`), as it is larger than all the rest of the page.
//
// It is a shadow tree of its own. There its styles are sheets made by script, which the page's
// Content-Security-Policy allows; in the page itself they would be <style> elements, which it
// refuses. What the page listens for finds the editor's own elements by `composedPath`.
import {
  copyLineDown, copyLineUp, deleteLine, history, historyKeymap, indentLess, indentMore, insertNewline, isolateHistory,
  moveLineDown, moveLineUp, redo, simplifySelection, standardKeymap, undo,
} from '@codemirror/commands'
import { highlightSelectionMatches, openSearchPanel, search, searchKeymap } from '@codemirror/search'
import { Compartment, EditorState, type Extension, StateEffect, StateField, type Text, type TransactionSpec } from '@codemirror/state'
import {
  EditorView, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars, type KeyBinding, keymap, lineNumbers,
} from '@codemirror/view'
import { type At, box as sqlBox, type Chosen, chosenNow, markWrong, type Part, partOf, send } from './box'
import { type Copies, copyBlock } from './code'
import { diagrams } from './diagrams'
import { tabs } from './cells'
import { type Known, draws, embeds } from './embeds'
import { echoing, exact, opening, showing, textOf, type Typed, typedIn } from './exact'
import { bold, italic } from './emphasis'
import { type Asks, files, type Put, type Takes } from './files'
import { links } from './links'
import type { Outlined } from './heads'
import { linkNames, type Naming } from './linknames'
import { arrive, held } from './held'
import { goOn } from './lists'
import { type Hears, light, lit, putOut, stepLit } from './lit'
import { look, marked } from './look'
import { slash } from './menu'
import type { Known as Names, ProfileTable } from './names'
import { ask, knows, offers, wanting } from './offers'
import { outline } from './outline'
import { peeking, type Peeks, unpeek } from './peek'
import { picked, words } from './picked'
import { preview } from './preview'
import { type Pictures, type Read, readingOf } from './reading'
import { sectionAt } from './sections'
import { sheets } from './sheets'
import { goAnd, inSight, stayPut } from './sight'
import { sql, writtenFor } from './sql'
import { type Spot, spotAt, type Start, startOf } from './starts'
import { standing, swap } from './stands'
import { type MakesTask, makeTask, tick, type Todo, todoAt } from './ticks'
import { untaken } from './untaken'

/** Where the reader was in a text: the cursor, and the first line in sight. */
export interface Place {
  cursor: number
  top: number
}
export interface Editor {
  /** Its text, exactly as it is to be kept. */
  text: () => string
  /** Show another text, that was written elsewhere: no step of the reader's to take back. */
  show: (text: string) => void
  /** Do what was typed in another editor that has the same text. */
  echo: (made: Typed) => void
  /** Put a text in as its reader would, one step to take back: over what is picked, or at the place that
   * is said, with the cursor where that says. */
  put: (text: string, at?: { from: number; to: number; cursor: number }) => void
  fix: (readOnly: boolean) => void
  focus: () => void
  /** Take the focus as the page opens: the Enter that opened it writes nothing here (`held.ts`). */
  arrive: () => void
  /** Where the cursor is, as the server keeps it. */
  spot: () => Spot
  /** The line of a checklist, still to do, that the cursor is in; null when it is in none. */
  todo: () => Todo | null
  /** All of the text as it is read on paper, with what the page draws in it. */
  reading: (by: Pictures) => Read
  /** What it leaves out for this text, as the page says it; null when nothing. */
  leftOut: () => string | null
  place: () => Place
  /** Go to the section called `heading`; false when there is none. */
  goTo: (heading: string) => boolean
  /** Go to the heading that `outlined` said as the one at `nth`. */
  goToHead: (nth: number) => void
  /** Put `to` where `was` stands, at `spot`, as its reader would: what takes that back, or null when the
   * text says something else there. */
  swap: (spot: Spot, was: string, to: string) => Put | null
  /** Show what stands at `spot`, and go on from there. */
  goToSpot: (spot: Spot) => void
  /** Light the places that hold the words that were `typed` for a search (`lit.ts`), and go to the one that a
   * hit showed as `snippet`: false when it is not there any more. Null: the cursor stays where it is. */
  light: (typed: string, snippet: string | null) => boolean
  /** To the next of them, or the one before. */
  stepLit: (by: 1 | -1) => void
  /** Scroll the page to the text, once something over it came or went. */
  inSight: () => void
  /** Make a `change` around the text that gives it another size: it stays at the line it was at. */
  staysPut: (change: () => Promise<void>) => Promise<void>
  putOut: () => void
  /** Open its own find, or go to its field. */
  find: () => void
  /** Close the look at a link that shows. */
  unpeek: () => void
  /** Draw what is known of the links that show something (`embeds.ts`). */
  draw: (known: Known) => void
  /** Say which engine's SQL it is. */
  written: (engine: string) => void
  /** Say which names there are to offer in SQL, besides its words (`offers.ts`). */
  names: (known: Names) => void
  /** Offer what may stand at the cursor, as Ctrl+Space does. */
  offer: () => void
  /** What a run would send now. */
  part: () => Part
  /** Remember that `part` is sent, for `wrong`; the word that was wrong before is no longer. */
  sends: (part: Part) => void
  /** Mark the word that the server refused in what was sent, and put the cursor behind it. The line
   * it is on here; null when it was changed since. */
  wrong: (at: At) => number | null
  close: () => void
}
export interface Opening {
  /** The element it fills. */
  box: HTMLElement
  text: string
  /** Its name, for a screen reader. */
  name: string
  /** What it is written in: Markdown when nothing is said. */
  language?: 'markdown' | 'sql'
  /** Whose SQL it is: `oracle`, `postgres`, `sqlite`, `duckdb`. */
  engine?: string
  /** Hears what a run of the SQL would send, as the cursor moves; null when that is nothing, or the
   * text is too long to say so at each step: then a step is undefined. Without it nothing here is run. */
  chooses?: (now: Chosen | null | undefined) => void
  /** Hears of which table the list of names is to have the columns, that nobody has read; `asked`: its reader
   * asked for them. */
  wants?: (table: ProfileTable, asked: boolean) => void
  readOnly: boolean
  place?: Place
  /** Where it opens without that (`starts.ts`). */
  start?: Start
  /** Called as the reader moves the cursor, or types. */
  moved?: () => void
  /** Called after each change the reader makes. */
  typed: (made: Typed) => void
  /** Called when something the reader typed is not in the text, as an exception stopped the editor;
   * and with false when it is in it after all. */
  untaken: (is: boolean) => void
  /** Called with a link the reader follows (`links.ts`). Without it, and in SQL, there are none. */
  follow?: (target: string | null) => void
  /** Finds what a link may lead to as it is typed (`linknames.ts`). */
  naming?: Naming
  /** Shows what a link leads to, before it is followed (`peek.ts`). */
  peeks?: Omit<Peeks, 'open'>
  /** Whether the page has Ctrl+F, and opens the find of this text by it (`textfind.ts`); a Mac's own key for
   * that stays the text's. */
  pageFinds?: boolean
  /** Hears which of the places are lit that hold the words it was found by (`lit.ts`). */
  lit?: Hears
  /** Hears the headings of the text, and which of them its reader is under (`outline.ts`). */
  outlined?: (now: Outlined) => void
  /** Hears which `![[links]]` are in sight (`embeds.ts`), to have them drawn. */
  sees?: (links: string[]) => void
  /** Takes the files that are pasted or dropped into it (`files.ts`). */
  takes?: Takes
  /** Asks for files for a place in it, as the `/` menu offers. */
  asks?: Asks
  /** Makes a task of the line of a checklist that the cursor is in, when its key is pressed. */
  tasks?: MakesTask
  /** Asked first as Ctrl+Z is pressed: true when the page takes back what it did last with this text, so that
   * nothing that was typed before that goes. */
  back?: () => boolean
  /** Copies a block of code; hears null when the cursor is in none. Without it none has a button. */
  copies?: Copies
  /** Asked first as Alt with an arrow up (-1) or down is pressed: true when the page moved more than the
   * line, a section say. */
  moves?: (by: -1 | 1) => boolean
}

// Markdown is read a paragraph at a time (a table is one, too): all of it, again at each letter
// typed in it. Past this many letters with no blank line between them, a letter takes over 50 ms.
const LONG = 100_000
const MUCH = 1000 // letters that come or go at once: after them this is looked at again
function tooLong(doc: Text): string | null {
  let letters = 0
  for (const line of doc.iterLines()) {
    letters = /\S/.test(line) ? letters + line.length : 0
    if (letters > LONG) return 'One of its paragraphs is very long, so its Markdown is neither shown formatted nor helped with here. It is kept as it is.'
  }
  return null
}
const says = StateEffect.define<string | null>()
const leftOut = StateField.define<string | null>({
  create: ({ doc }) => tooLong(doc),
  update: (was, { effects }) => effects.reduce((said, effect) => (effect.is(says) ? effect.value : said), was),
})
const marks = new Compartment()
/** What helps with Markdown. Shift+Enter is a new line and nothing more, wherever it is pressed. */
const helpers = keymap.of([{ key: 'Enter', run: goOn, shift: insertNewline }, { key: 'Mod-.', run: tick }, { key: 'Mod-b', run: bold }, { key: 'Mod-i', run: italic }])
/** Shows the Markdown formatted and helps with it, or not: from the change on that makes a paragraph too
 * long, not after. `asks` and `copies`: what the page does for it. */
const colours = (doc: Text, { asks, copies, tasks }: Pick<Opening, 'asks' | 'copies' | 'tasks'>): Extension => {
  const marksFor = (without: string | null) => (without === null ? [
    marked(), preview(copies), slash(!!asks), helpers, tabs, sheets, copies ? keymap.of([{ key: 'Mod-Shift-h', run: copyBlock(copies) }]) : [],
    tasks ? keymap.of([{ key: 'Mod-Shift-.', run: makeTask(tasks) }]) : [],
  ] : [])
  return [leftOut, marks.of(marksFor(tooLong(doc))), EditorState.transactionExtender.of(({ changes, newDoc, startState }) => {
    let much = false
    changes.iterChanges((from, to, start, end) => { much ||= to - from + end - start > MUCH })
    const without = much ? tooLong(newDoc) : startState.field(leftOut)
    return without === startState.field(leftOut) ? null : { effects: [says.of(without), marks.reconfigure(marksFor(without))] }
  })]
}

/** Those of CodeMirror's own that the page or the browser has an act for: Alt+U and Ctrl+U take a selection
 * back and forth, and Ctrl+K on a Mac cuts a line's end. */
const NOT_OURS = ['Alt-u', 'Mod-u', 'Ctrl-k']
const ours = (all: readonly KeyBinding[], but: readonly string[]) => all.filter(({ key, mac }) => ![...NOT_OURS, ...but].includes(key ?? mac ?? ''))
// Tab leaves the editor, as it does any other field, but in a table (`cells.ts`). Alt with an arrow to the side is the
// browser's way back, so the editor doesn't take it.
const keysBut = (...but: string[]) => keymap.of([
  { key: 'Enter', run: insertNewline, shift: insertNewline }, // and not a letter more, but for `helpers`
  { key: 'Mod-]', run: indentMore },
  { key: 'Mod-[', run: indentLess },
  { key: 'Alt-ArrowUp', run: moveLineUp, shift: copyLineUp },
  { key: 'Alt-ArrowDown', run: moveLineDown, shift: copyLineDown },
  { key: 'Shift-Mod-k', run: deleteLine },
  { key: 'Escape', run: simplifySelection },
  { mac: 'Ctrl-z', run: undo, preventDefault: true }, { mac: 'Ctrl-y', run: redo, preventDefault: true }, // as F1 says, besides a Mac's own
  ...ours([...searchKeymap, ...historyKeymap, ...standardKeymap], but),
])

/** What is looked for in a text is no more for the browser to keep than the text is: see
 * tests/fields.test.ts. The editor makes these fields itself, as their panel opens. */
const forNobody = EditorView.updateListener.of(({ view }) => {
  for (const field of view.dom.querySelectorAll('.cm-panels input')) field.setAttribute('autocomplete', 'one-time-code')
})

/** In a low window the page scrolls as well as the text in `box`, whose upper lines go under what stays over the
 * page (`style.css`): the line of the cursor stops clear of that. */
const underHeader = (box: HTMLElement) => EditorView.scrollMargins.of(({ scrollDOM }) => {
  const over = Number.parseFloat(getComputedStyle(box).getPropertyValue('--over')) || 0
  const from = box.closest('.beside-page')?.getBoundingClientRect().top ?? 0
  return scrollDOM.getBoundingClientRect().top < from + over ? { top: over + 10 } : null
})

/** Where Tab goes, for who can't see the line under the text. */
const tabDoes = (language: string, isFixed: boolean): string => {
  if (language !== 'sql') return 'Tab leaves the text. In a table it goes to the next cell: there press Esc, then Tab'
  return isFixed ? 'Tab leaves the text' : 'Ctrl+Space offers names. Tab takes the marked one, else it leaves the text'
}

export function openEditor({ box, text, name, language = 'markdown', engine = '', chooses, wants, readOnly, place, start, moved, typed, untaken: missed, follow, naming, peeks, lit: hearsLit, pageFinds, outlined, sees, takes, asks, copies, tasks, back, moves }: Opening): Editor {
  const root = box.shadowRoot ?? box.attachShadow({ mode: 'open' })
  const fixed = new Compartment()
  // a command may forget to ask whether the text is read-only (`insertNewline` does), so none can change it
  const fixedBy = (on: boolean) => [EditorState.readOnly.of(on), EditorState.changeFilter.of(() => !on), EditorView.contentAttributes.of({ 'aria-readonly': String(on) })]
  let own = true // whether a change is the reader's
  const heads = outlined ? outline(outlined) : null
  const { doc, own: ends } = opening(text)
  const within = (at: number) => Math.min(at, doc.length)
  const cursor = place ? within(place.cursor) : start ? startOf(doc, start) : 0
  const view = new EditorView({
    root,
    parent: root,
    state: EditorState.create({
      doc,
      selection: { anchor: cursor },
      extensions: [
        exact(ends), history(), standing, language === 'sql' ? [words, sql(engine), sqlBox(!!chooses), offers, wants ? wanting(wants) : [], held] : [picked, follow ? links(follow, !!peeks) : [], peeks ? peeking({ ...peeks, open: follow }) : [], naming ? linkNames(naming) : [], sees ? embeds(sees) : [], colours(doc, { asks, copies, tasks }), diagrams(), held, EditorView.contentAttributes.of({ spellcheck: 'true' }), EditorView.lineWrapping],
        takes ? files(takes, asks) : [], keymap.of(moves ? [{ key: 'Alt-ArrowUp', run: () => moves(-1) }, { key: 'Alt-ArrowDown', run: () => moves(1) }] : []), keymap.of(back ? [{ key: 'Mod-z', run: back }, { mac: 'Ctrl-z', run: back }] : []), hearsLit ? lit(hearsLit) : [], pageFinds ? [keymap.of([{ mac: 'Cmd-f', run: openSearchPanel, scope: 'editor search-panel' }]), keysBut('Mod-f', 'Ctrl-f')] : keysBut(), look,
        lineNumbers(), highlightActiveLine(), highlightActiveLineGutter(), highlightSpecialChars(),
        highlightSelectionMatches(), search({ top: true }), underHeader(box), forNobody,
        EditorView.contentAttributes.of({ 'aria-label': name }), EditorView.contentAttributes.compute([EditorState.readOnly], ({ readOnly: isFixed }) => ({ 'aria-description': tabDoes(language, isFixed) })),
        EditorView.updateListener.of((update) => {
          const { docChanged, selectionSet, startState, state } = update
          if (docChanged && own) typed(typedIn(update))
          if ((docChanged || selectionSet) && own) moved?.()
          const now = chosenNow(state)
          if (chosenNow(startState) !== now) chooses?.(now)
          else if (!now && selectionSet && !docChanged) chooses?.(undefined)
        }),
        fixed.of(fixedBy(readOnly)), untaken(missed), heads?.extension ?? [],
      ],
    }),
    scrollTo: place ? EditorView.scrollIntoView(within(place.top), { y: 'start', yMargin: 0 }) : cursor ? EditorView.scrollIntoView(cursor) : undefined, // no further than it must: the page's head shows
  })
  chooses?.(chosenNow(view.state))
  function notOwn(change: TransactionSpec): void {
    own = false
    try {
      view.dispatch(change)
    } finally {
      own = true
    }
  }
  return {
    text: () => textOf(view.state),
    show: (other) => { notOwn(showing(view.state, other)) },
    echo: (made) => { notOwn(echoing(made)) },
    put(text, at) {
      const { from, to } = at ?? view.state.selection.main
      const insert = view.state.toText(text)
      view.dispatch({
        changes: { from, to, insert }, selection: { anchor: at?.cursor ?? from + insert.length },
        scrollIntoView: true, userEvent: 'input', annotations: isolateHistory.of('full'),
      })
    },
    fix: (on) => { view.dispatch({ effects: fixed.reconfigure(fixedBy(on)) }) },
    focus: () => { view.focus() },
    arrive: () => { arrive(view) },
    spot: () => spotAt(view.state.doc, view.state.selection.main.head),
    todo: () => todoAt(view.state),
    reading: (by) => readingOf(view, by, !!view.state.field(leftOut, false)),
    leftOut: () => view.state.field(leftOut, false) ?? null,
    place: () => ({
      cursor: view.state.selection.main.head,
      top: view.lineBlockAtHeight(view.scrollDOM.getBoundingClientRect().top - view.documentTop).from,
    }),
    goTo(heading) {
      const at = sectionAt(view.state.doc.iterLines(), heading)
      if (at === null) return false
      goAnd(view, at, true)
      view.focus()
      return true
    },
    goToHead(nth) {
      const at = heads?.placeOf(nth) ?? null
      if (at === null) return
      goAnd(view, at, true)
      view.focus()
    },
    swap: (at, was, to) => swap(view, startOf(view.state.doc, { kept: at }), was, to),
    goToSpot(at) {
      goAnd(view, startOf(view.state.doc, { kept: at }))
      view.focus()
    },
    light: (typed, snippet) => light(view, typed, snippet),
    stepLit: (by) => { stepLit(by)(view) },
    inSight: () => { inSight(view) },
    staysPut: (change) => stayPut(view, change),
    putOut: () => { putOut(view) },
    find() {
      inSight(view)
      view.focus() // first: what comes with the focus writes to the text, which it can't while the panel opens
      openSearchPanel(view)
      view.dom.querySelector<HTMLElement>('[main-field]')?.focus() // not every browser gives it what is selected
    },
    unpeek: () => { unpeek(view) },
    draw: (known) => { view.dispatch({ effects: draws.of(known) }) },
    written: (now) => { view.dispatch({ effects: writtenFor.of(now) }) },
    names: (known) => { view.dispatch({ effects: knows.of(known) }) },
    offer: () => { ask(view) },
    part: () => partOf(view.state),
    sends: ({ from, to }) => { send(view, from, to) },
    wrong: (at) => markWrong(view, at),
    close: () => { view.destroy() },
  }
}
