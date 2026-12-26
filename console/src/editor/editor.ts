// The editor of a text, a document's or a query's: CodeMirror 6, asked for only when one is opened
// (`load.ts`), as it is larger than all the rest of the page.
//
// It is a shadow tree of its own. There its styles are sheets made by script, which the page's
// Content-Security-Policy allows; in the page itself they would be <style> elements, which it
// refuses. What the page listens for finds the editor's own elements by `composedPath`.
import {
  copyLineDown, copyLineUp, deleteLine, history, historyKeymap, indentLess, indentMore, insertNewline, isolateHistory,
  moveLineDown, moveLineUp, simplifySelection, standardKeymap,
} from '@codemirror/commands'
import { highlightSelectionMatches, search, searchKeymap } from '@codemirror/search'
import { Compartment, EditorState, type Extension, StateEffect, StateField, type Text } from '@codemirror/state'
import {
  EditorView, highlightActiveLine, highlightActiveLineGutter, highlightSpecialChars, type KeyBinding, keymap, lineNumbers,
} from '@codemirror/view'
import { type At, box as sqlBox, type Chosen, chosenNow, markWrong, type Part, partOf, send } from './box'
import { diagrams } from './diagrams'
import { type Known, draws, embeds } from './embeds'
import { exact, opening, showing, textOf } from './exact'
import { files, type Takes } from './files'
import { links } from './links'
import { look, marked } from './look'
import { sectionAt } from './sections'
import { sql, writtenFor } from './sql'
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
  /** Put a text in as its reader would, one step to take back: over what is picked, or at the place that
   * is said, with the cursor where that says. */
  put: (text: string, at?: { from: number; to: number; cursor: number }) => void
  fix: (readOnly: boolean) => void
  focus: () => void
  /** What it leaves out for this text, as the page says it; null when nothing. */
  leftOut: () => string | null
  place: () => Place
  /** Go to the section called `heading`; false when there is none. */
  goTo: (heading: string) => boolean
  /** Draw what is known of the links that show something (`embeds.ts`). */
  draw: (known: Known) => void
  /** Say which engine's SQL it is. */
  written: (engine: string) => void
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
  readOnly: boolean
  place?: Place
  /** Called after each change the reader makes. */
  typed: () => void
  /** Called when something the reader typed is not in the text, as an exception stopped the editor;
   * and with false when it is in it after all. */
  untaken: (is: boolean) => void
  /** Called with a link the reader follows (`links.ts`). Without it, and in SQL, there are none. */
  follow?: (target: string | null) => void
  /** Hears which `![[links]]` are in sight (`embeds.ts`), to have them drawn. */
  sees?: (links: string[]) => void
  /** Takes the files that are pasted or dropped into it (`files.ts`). */
  takes?: Takes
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
    if (letters > LONG) return 'One of its paragraphs is very long, so its Markdown is not coloured here. It is kept as it is.'
  }
  return null
}
const says = StateEffect.define<string | null>()
const leftOut = StateField.define<string | null>({
  create: ({ doc }) => tooLong(doc),
  update: (was, { effects }) => effects.reduce((said, effect) => (effect.is(says) ? effect.value : said), was),
})
const marks = new Compartment()
const marksFor = (without: string | null) => (without === null ? marked() : [])
/** Colours the Markdown, or not: from the change on that makes a paragraph too long, not after. */
const colours = (doc: Text): Extension => [leftOut, marks.of(marksFor(tooLong(doc))), EditorState.transactionExtender.of(({ changes, newDoc, startState }) => {
  let much = false
  changes.iterChanges((from, to, start, end) => { much ||= to - from + end - start > MUCH })
  const without = much ? tooLong(newDoc) : startState.field(leftOut)
  return without === startState.field(leftOut) ? null : { effects: [says.of(without), marks.reconfigure(marksFor(without))] }
})]

/** Those of CodeMirror's own that the page or the browser has an act for: Alt+U and Ctrl+U take a selection
 * back and forth, and Ctrl+K on a Mac cuts a line's end. */
const NOT_OURS = ['Alt-u', 'Mod-u', 'Ctrl-k']
const ours = (all: readonly KeyBinding[]) => all.filter(({ key, mac }) => !NOT_OURS.includes(key ?? mac ?? ''))
// Tab leaves the editor, as it does any other field. Alt with an arrow to the side is the
// browser's way back, so the editor doesn't take it.
const keys = keymap.of([
  { key: 'Enter', run: insertNewline, shift: insertNewline }, // and not a letter more
  { key: 'Mod-]', run: indentMore },
  { key: 'Mod-[', run: indentLess },
  { key: 'Alt-ArrowUp', run: moveLineUp, shift: copyLineUp },
  { key: 'Alt-ArrowDown', run: moveLineDown, shift: copyLineDown },
  { key: 'Shift-Mod-k', run: deleteLine },
  { key: 'Escape', run: simplifySelection },
  ...ours([...searchKeymap, ...historyKeymap, ...standardKeymap]),
])

/** What is looked for in a text is no more for the browser to keep than the text is: see
 * tests/fields.test.ts. The editor makes these fields itself, as their panel opens. */
const forNobody = EditorView.updateListener.of(({ view }) => {
  for (const field of view.dom.querySelectorAll('.cm-panels input')) field.setAttribute('autocomplete', 'one-time-code')
})

export function openEditor({ box, text, name, language = 'markdown', engine = '', chooses, readOnly, place, typed, untaken: missed, follow, sees, takes, moves }: Opening): Editor {
  const root = box.shadowRoot ?? box.attachShadow({ mode: 'open' })
  const fixed = new Compartment()
  // a command may forget to ask whether the text is read-only (`insertNewline` does), so none can change it
  const fixedBy = (on: boolean) => [EditorState.readOnly.of(on), EditorState.changeFilter.of(() => !on), EditorView.contentAttributes.of({ 'aria-readonly': String(on) })]
  let own = true // whether a change is the reader's
  const { doc, own: ends } = opening(text)
  const within = (at: number) => Math.min(at, doc.length)
  const view = new EditorView({
    root,
    parent: root,
    state: EditorState.create({
      doc,
      selection: { anchor: within(place?.cursor ?? 0) },
      extensions: [
        exact(ends), history(), language === 'sql' ? [sql(engine), sqlBox(!!chooses)] : [follow ? links(follow) : [], sees ? embeds(sees) : [], colours(doc), diagrams(), EditorView.lineWrapping],
        takes ? files(takes) : [], keymap.of(moves ? [{ key: 'Alt-ArrowUp', run: () => moves(-1) }, { key: 'Alt-ArrowDown', run: () => moves(1) }] : []), keys, look,
        lineNumbers(), highlightActiveLine(), highlightActiveLineGutter(), highlightSpecialChars(),
        highlightSelectionMatches(), search({ top: true }), forNobody,
        EditorView.contentAttributes.of({ 'aria-label': name, 'aria-description': 'Tab leaves the text' }),
        EditorView.updateListener.of(({ docChanged, selectionSet, startState, state }) => {
          if (docChanged && own) typed()
          const now = chosenNow(state)
          if (chosenNow(startState) !== now) chooses?.(now)
          else if (!now && selectionSet && !docChanged) chooses?.(undefined)
        }),
        fixed.of(fixedBy(readOnly)), untaken(missed),
      ],
    }),
    scrollTo: place && EditorView.scrollIntoView(within(place.top), { y: 'start', yMargin: 0 }),
  })
  chooses?.(chosenNow(view.state))
  return {
    text: () => textOf(view.state),
    show(other) {
      own = false
      try {
        view.dispatch(showing(view.state, other))
      } finally {
        own = true
      }
    },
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
    leftOut: () => view.state.field(leftOut, false) ?? null,
    place: () => ({
      cursor: view.state.selection.main.head,
      top: view.lineBlockAtHeight(view.scrollDOM.getBoundingClientRect().top - view.documentTop).from,
    }),
    goTo(heading) {
      const at = sectionAt(view.state.doc.iterLines(), heading)
      if (at === null) return false
      view.dispatch({ selection: { anchor: at }, effects: EditorView.scrollIntoView(at, { y: 'start', yMargin: 0 }) })
      view.focus()
      return true
    },
    draw: (known) => { view.dispatch({ effects: draws.of(known) }) },
    written: (now) => { view.dispatch({ effects: writtenFor.of(now) }) },
    part: () => partOf(view.state),
    sends: ({ from, to }) => { send(view, from, to) },
    wrong: (at) => markWrong(view, at),
    close: () => { view.destroy() },
  }
}
