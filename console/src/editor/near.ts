// Which lines of a text show the signs of their Markdown: those that the cursor or a selection is
// in, while the text has the focus. All others show what the signs mean (`preview.ts`). To hide a
// sign is a look and no more: where a letter is, is the same with it and without.
//
// A line looks another way once the cursor is in it, so what is under the mouse, or below the cursor,
// may move. So while a button of the mouse is down no line changes, and a letter that was clicked is
// the one the cursor is at; and ↑ and ↓ look for their column in the line as it shows then.
import { cursorLineDown, cursorLineUp, selectLineDown, selectLineUp } from '@codemirror/commands'
import { type ChangeDesc, EditorSelection, type EditorState, type Extension, Prec, StateEffect, StateField } from '@codemirror/state'
import { type Command, EditorView, keymap, ViewPlugin } from '@codemirror/view'

export interface Part { from: number; to: number }
interface Near {
  focused: boolean
  /** The lines that showed their signs as the mouse was pressed; null while it is not. */
  held: readonly Part[] | null
}
const focuses = StateEffect.define<boolean>()
const holds = StateEffect.define<boolean>()

const near = StateField.define<Near>({
  create: () => ({ focused: false, held: null }),
  update(was, tr) {
    const { changes, docChanged, effects, startState } = tr
    let { focused, held } = was
    if (held && docChanged) held = mapped(held, changes)
    for (const effect of effects) {
      if (effect.is(focuses)) focused = effect.value
      if (effect.is(holds)) held = effect.value ? barePartsOf(startState) : null
    }
    if (docChanged && tr.isUserEvent('input')) held = null // who types is done with the mouse
    return focused === was.focused && held === was.held ? was : { focused, held }
  },
})
const mapped = (parts: readonly Part[], changes: ChangeDesc): Part[] =>
  parts.map(({ from, to }) => ({ from: changes.mapPos(from, -1), to: changes.mapPos(to, 1) }))

/** The parts of the text whose lines show their signs: each from the start of a line to the end of
 * one. */
export function barePartsOf(state: EditorState): readonly Part[] {
  const now = state.field(near, false)
  if (!now) return [{ from: 0, to: state.doc.length }]
  if (now.held) return now.held
  if (!now.focused) return []
  return state.selection.ranges.map(({ from, to }) => ({ from: state.doc.lineAt(from).from, to: state.doc.lineAt(to).to }))
}
/** Whether what is from `from` to `to` is in a line that shows its signs. */
export const isBare = (parts: readonly Part[], from: number, to = from): boolean => parts.some((part) => from <= part.to && to >= part.from)
/** Whether other lines show their signs now. */
export const nearChanged = (was: EditorState, now: EditorState): boolean => {
  const [before, after] = [barePartsOf(was), barePartsOf(now)]
  return before.length !== after.length || before.some(({ from, to }, at) => from !== after[at]?.from || to !== after[at]?.to)
}

// -- the mouse --------------------------------------------------------------------------------

const watched = ViewPlugin.define((view) => {
  const { dom } = view
  const page = dom.ownerDocument
  const free = () => { if (view.state.field(near).held) view.dispatch({ effects: holds.of(false) }) }
  const released = () => { window.setTimeout(free) } // after what the editor makes of the release itself
  const says = (on: boolean) => { if (view.state.field(near).focused !== on) view.dispatch({ effects: focuses.of(on) }) }
  const comes = () => { says(true) }
  const goes = ({ relatedTarget: to }: FocusEvent) => {
    // to its own find, or another window came to the front: who comes back finds the text as it was
    if ((to instanceof Node && dom.contains(to)) || !page.hasFocus()) return
    says(false)
  }
  dom.addEventListener('focusin', comes)
  dom.addEventListener('focusout', goes)
  // it may be released anywhere, and a drag that the browser took over ends with no release
  for (const what of ENDS) page.addEventListener(what, released, true)
  window.addEventListener('blur', released)
  return {
    destroy() {
      dom.removeEventListener('focusin', comes)
      dom.removeEventListener('focusout', goes)
      for (const what of ENDS) page.removeEventListener(what, released, true)
      window.removeEventListener('blur', released)
    },
  }
})
const ENDS = ['mouseup', 'dragend', 'drop']
const pressed = Prec.highest(EditorView.domEventHandlers({
  mousedown(event, view) {
    if (event.button === 0 && !view.state.field(near).held) view.dispatch({ effects: holds.of(true) })
    return false
  },
}))

/** Two clicks pick a word, and three a line, where the first of them was: by the second the line shows
 * its signs, and another word may be under the mouse. */
const clicks = EditorView.mouseSelectionStyle.of((view, event) => {
  if (event.button !== 0 || event.shiftKey || event.ctrlKey || event.metaKey || event.altKey) return null
  const at = view.posAndSideAtCoords({ x: event.clientX, y: event.clientY }, false)
  if (event.detail < 2) {
    first.set(view, at)
    return null
  }
  const start = first.get(view)
  if (!start || event.detail > 3) return null
  start.pos = Math.min(start.pos, view.state.doc.length)
  const pick = (pos: number, side: number) => (event.detail === 2 ? wordAt(view.state, pos, side) : lineAt(view.state, pos))
  let begun = pick(start.pos, start.assoc)
  let moved = false
  return {
    get(now) {
      moved ||= Math.abs(now.clientX - event.clientX) + Math.abs(now.clientY - event.clientY) > 4
      if (!moved) return EditorSelection.single(begun.from, begun.to)
      const { pos, assoc } = view.posAndSideAtCoords({ x: now.clientX, y: now.clientY }, false)
      const { from, to } = pick(pos, assoc)
      return from < begun.from ? EditorSelection.single(Math.max(to, begun.to), from) : EditorSelection.single(begun.from, Math.max(to, begun.to))
    },
    update({ changes, docChanged }) {
      if (docChanged) begun = { from: changes.mapPos(begun.from), to: changes.mapPos(begun.to) }
      return false
    },
  }
})
const first = new WeakMap<EditorView, { pos: number; assoc: number }>()
function wordAt(state: EditorState, pos: number, side: number): Part {
  const { from, text } = state.doc.lineAt(pos)
  if (!text) return { from: pos, to: pos }
  const kindOf = state.charCategorizer(pos)
  const at = Math.min(Math.max(pos - from - (side < 0 ? 1 : 0), 0), text.length - 1)
  const kind = kindOf(charAt(text, at))
  let [start, end] = [at, at + 1]
  while (start > 0 && kindOf(charAt(text, start - 1)) === kind) start -= 1
  while (end < text.length && kindOf(charAt(text, end)) === kind) end += 1
  return { from: from + start, to: from + end }
}
/** The character at `at`, whole: a letter outside the first plane is two units, a mark goes with it. */
function charAt(text: string, at: number): string {
  const unit = text.charCodeAt(at)
  if (unit >= 0xdc00 && unit < 0xe000 && at > 0) return text.slice(at - 1, at + 1)
  return unit >= 0xd800 && unit < 0xdc00 ? text.slice(at, at + 2) : text.charAt(at)
}
function lineAt(state: EditorState, pos: number): Part {
  const { from, to } = state.doc.lineAt(pos)
  return { from, to: Math.min(to + 1, state.doc.length) }
}

// -- up and down ------------------------------------------------------------------------------

/** One line up or down, as CodeMirror goes, and then to the column again: the line that the cursor came
 * to shows its signs now, and is another one than was measured. */
const vertical = (go: Command, down: boolean): Command => (view) => {
  const { selection: before, doc } = view.state
  const from = doc.lineAt(before.main.head)
  if (!go(view)) return false
  const { main, ranges } = view.state.selection
  const to = doc.lineAt(main.head)
  if (ranges.length > 1 || to.number === from.number || main.goalColumn === undefined || !view.state.field(near).focused) return true
  const row = view.coordsAtPos(down ? to.from : to.to, down ? 1 : -1)
  if (!row) return true
  const x = view.contentDOM.getBoundingClientRect().left + main.goalColumn
  const { pos, assoc } = view.posAndSideAtCoords({ x, y: (row.top + row.bottom) / 2 }, false)
  if (pos === main.head || pos < to.from || pos > to.to) return true
  const range = main.empty && before.main.empty
    ? EditorSelection.cursor(pos, assoc, undefined, main.goalColumn)
    : EditorSelection.range(main.anchor, pos, main.goalColumn)
  view.dispatch({ selection: EditorSelection.create([range]), scrollIntoView: true, userEvent: 'select' })
  return true
}
const arrows = Prec.high(keymap.of([
  { key: 'ArrowUp', run: vertical(cursorLineUp, false), shift: vertical(selectLineUp, false) },
  { key: 'ArrowDown', run: vertical(cursorLineDown, true), shift: vertical(selectLineDown, true) },
]))

export const nearness = (): Extension => [near, watched, pressed, clicks, arrows]
