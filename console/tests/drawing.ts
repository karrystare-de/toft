// The drawing of a graph, made up: happy-dom has no canvas. It keeps what it is told to show, and
// presses what a test presses. `graph.test.ts` has the real one too.
import { vi } from 'vitest'
import type { Drawing, Opening } from '../src/graph/draw'
import type { Places } from '../src/graph/layout'
import type { Lit } from '../src/graph/lit'

export interface Drawn {
  opening: Opening
  /** Each picture it was told to show: names, links, and whether all of it is in sight again. */
  shown: { nodes: string[]; links: string[]; places: Places; middle: string | null; anew: boolean }[]
  lit: Lit | null
  picked: string | null
  over: string | null
  calls: string[]
  closed: boolean
}
export const drawings: Drawn[] = []
export const drawing = (): Drawn => {
  const last = drawings.at(-1)
  if (!last) throw new Error('nothing was drawn')
  return last
}
vi.doMock('../src/graph/draw', () => ({
  openDrawing(opening: Opening): Drawing {
    const one: Drawn = { opening, shown: [], lit: null, picked: null, over: null, calls: [], closed: false }
    drawings.push(one)
    return {
      show: (nodes, links, places, middle, anew) => one.shown.push({ nodes: nodes.map(({ id }) => id), links: links.map(({ id }) => id), places, middle, anew }),
      recolour: (isDark) => one.calls.push(isDark ? 'dark' : 'light'),
      light: (lit, picked, over) => Object.assign(one, { lit, picked, over }),
      zoom: (times) => one.calls.push(`zoom ${times}`),
      fit: () => one.calls.push('fit'),
      reveal: (id) => one.calls.push(`reveal ${id}`),
      close: () => { one.closed = true },
    }
  },
}))
