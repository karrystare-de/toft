// A tick in the editor and one on Today (`docs.daily_tick`) end in the same text. `ticks.json` has
// texts as the server ticks them, line by line (`plugins/docs/tests/test_ticks.py`).
import { describe, expect, it } from 'vitest'
import { boxIn, tick, todoAt } from '../src/editor/ticks'
import { opened, pressIn, useEditors } from './hands'
import texts from './ticks.json'
import todo from './todo.json'

useEditors()

/** Lines that have a box in the editor and none on Today, which shows a quote and a comment as words: by
 * how their text begins. */
const MORE: Record<string, string[]> = { '> - [ ] said': ['1', '2'], '> > 1. [ ] twice': ['1'], '<!--\n': ['2'] }

describe('the editor', () => {
  it.each(texts.map(({ text, ticked }) => [text, ticked] as const))('ticks %j as the server does', (text, ticked) => {
    const lines = text.split('\n').length
    const boxes: Record<string, string> = {}
    for (let n = 1; n <= lines; n++) {
      const view = opened(text)
      const line = view.state.doc.line(n)
      const at = boxIn(view.state, line)
      if (at === null) continue
      view.dispatch({ selection: { anchor: line.to } })
      if (view.state.sliceDoc(at, at + 1) === ' ') tick(view)
      boxes[n] = view.state.doc.toString()
    }
    const more = Object.keys(boxes).filter((line) => !(line in ticked))
    expect(more).toEqual(Object.entries(MORE).find(([start]) => text.startsWith(start))?.[1] ?? [])
    expect(Object.fromEntries(Object.entries(boxes).filter(([line]) => !more.includes(line)))).toEqual(ticked)
  })

  // `plugins/docs/tests/test_make_task.py` reads the same table
  it.each(todo.map(({ text, lines }) => [text, lines] as const))('offers to make a task of the lines of %j that the server takes', (text, lines) => {
    const view = opened(text)
    const { doc } = view.state
    const offered = Array.from({ length: doc.lines }, (_, n) => n + 1).filter((n) => {
      view.dispatch({ selection: { anchor: doc.line(n).to } })
      return todoAt(view.state) !== null
    })
    expect(offered).toEqual(lines)
  })

  it.each([
    ['makes a task of the line on a keyboard with . on its own', { key: '>', keyCode: 190 }, [{ line: 1, says: '- [ ] a' }], '- [ ] a'],
    ['ticks it on a French one, where . is Shift and ;', { key: '.', keyCode: 188 }, [], '- [x] a'],
  ])('by Ctrl+Shift+. %s, as the README says', (_, pressed, tasks, becomes) => {
    const made: unknown[] = []
    const view = opened('- [ ] a', { tasks: (todo) => { made.push(todo) } })
    pressIn(view, 'Ctrl+Shift+.', pressed)
    expect([made, view.state.doc.toString()]).toEqual([tasks, becomes])
  })
})
