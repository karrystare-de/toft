// The boxes of a checklist: `- [ ] a line` is open, and `- [x] a line` is done. To tick one changes the
// one letter between its brackets, and each is one step to take back.
import { isolateHistory } from '@codemirror/commands'
import { syntaxTree } from '@codemirror/language'
import type { ChangeSpec, EditorState, Line } from '@codemirror/state'
import { type Command, type EditorView, WidgetType } from '@codemirror/view'

/** Where the letter between the brackets is, of the box that a line begins with; null when the line has
 * none, or is code. */
export function boxIn(state: EditorState, line: Line): number | null {
  const [, lead] = /^((?:[ \t]*>)*[ \t]*(?:(?:[-+*]|\d{1,9}[.)])[ \t]+)+\[)[ xX]\](?:[ \t]|$)/.exec(line.text) ?? []
  if (lead === undefined) return null
  const at = line.from + lead.length
  return isIn(state, at, ['FencedCode', 'CodeBlock']) ? null : at
}
/** Whether what is at `at` is in one of these blocks. */
function isIn(state: EditorState, at: number, blocks: readonly string[]): boolean {
  for (let node: { name: string; parent: unknown } | null = syntaxTree(state).resolveInner(at, 1); node; node = node.parent as typeof node) {
    if (blocks.includes(node.name)) return true
  }
  return false
}
const isOpen = (state: EditorState, at: number) => state.sliceDoc(at, at + 1) === ' '

/** A line of a checklist that is to do: its number in the text, from 1 up, and all of it. */
export interface Todo { line: number; says: string }
/** The one that the cursor is in; null when that is no line that may become a task. `docs.make_task` takes
 * those of a checklist that say something: in no quote, callout, HTML or code, and not one that only shows
 * something, as a card does (`tests/todo.json` holds the two together). */
export function todoAt(state: EditorState): Todo | null {
  const line = state.doc.lineAt(state.selection.main.head)
  const box = boxIn(state, line)
  if (box === null || !isOpen(state, box) || /^[ \t]*>/.test(line.text)) return null
  if (!line.text.slice(box + 2 - line.from).replace(/!\[\[(?:\\.|[^\]\\])*\]\]/g, '').trim()) return null
  return isIn(state, box, ['HTMLBlock', 'CommentBlock', 'ProcessingInstructionBlock']) ? null : { line: line.number, says: line.text }
}
/** Why not, for a line that is none. */
export const NO_TODO = 'The cursor is in no line that can become a task: an open one of a checklist (- [ ] begins it) that says something, and in no quote, callout or code.'
/** Hears which line is to become a task (null: the cursor is in none). Nothing in the editor makes one. */
export type MakesTask = (todo: Todo | null) => void
export const makeTask = (makes: MakesTask): Command => ({ state }) => {
  if (state.readOnly) return false
  makes(todoAt(state))
  return true
}

/** Tick the boxes at `boxes`, or take the ticks off when all are done. */
function turn(view: EditorView, boxes: readonly number[]): boolean {
  const { state } = view
  if (state.readOnly) return false
  if (!boxes.length) return true
  const done = boxes.some((at) => isOpen(state, at))
  const changes: ChangeSpec[] = boxes.filter((at) => isOpen(state, at) === done).map((at) => ({ from: at, to: at + 1, insert: done ? 'x' : ' ' }))
  view.dispatch({ changes, annotations: isolateHistory.of('full'), userEvent: 'input.tick' })
  return true
}
/** Tick the lines that the cursor or a selection is in. */
export const tick: Command = (view) => {
  const { state } = view
  const boxes = new Set<number>()
  for (const { from, to, empty } of state.selection.ranges) {
    for (let at = from; at <= to;) {
      const line = state.doc.lineAt(at)
      const box = empty || line.from < to || line.from === from ? boxIn(state, line) : null // not one it ends before
      if (box !== null) boxes.add(box)
      at = line.to + 1
    }
  }
  return turn(view, [...boxes])
}

/** The box of a line that the cursor is not in. It keeps no focus: a click leaves the cursor where it is. */
export class Box extends WidgetType {
  readonly done: boolean
  readonly of: string
  readonly fixed: boolean
  constructor(done: boolean, of: string, fixed: boolean) {
    super()
    this.done = done
    this.of = of
    this.fixed = fixed
  }
  override eq({ done, of, fixed }: Box): boolean { return done === this.done && of === this.of && fixed === this.fixed }
  override toDOM(view: EditorView): HTMLElement {
    const box = document.createElement('input')
    box.type = 'checkbox'
    box.className = 'cm-tick'
    box.checked = this.done
    box.tabIndex = -1 // the key ticks the line of the cursor (`EditorBox.vue`)
    box.setAttribute('aria-label', this.of)
    box.disabled = this.fixed
    box.addEventListener('mousedown', (event) => { event.preventDefault() })
    box.addEventListener('click', (event) => {
      event.preventDefault() // the text says what it shows
      turn(view, [view.posAtDOM(box) + 1])
    })
    return box
  }
}
