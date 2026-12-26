// A tick in the editor and one on Today (`docs.daily_tick`) end in the same text. `ticks.json` has
// texts as the server ticks them, line by line (`plugins/docs/tests/test_ticks.py`).
import { describe, expect, it } from 'vitest'
import { boxIn, tick } from '../src/editor/ticks'
import { opened, useEditors } from './hands'
import texts from './ticks.json'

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
})
