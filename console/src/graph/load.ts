// Opens a drawing for a page that has something to draw. Cytoscape.js is loaded with the first of
// them, so that no other page waits for it.
import { notLoaded } from '../api'
import { fromConsole } from '../recognise'
import type { Drawing, Opening } from './draw'

/** Null when `opening` has nothing to open by the time it is there: its page was left. */
export async function drawWhenLoaded(opening: () => Opening | null): Promise<Drawing | null> {
  const { openDrawing } = await fromConsole(() => import('./draw')).catch(async (error: unknown) => {
    throw await notLoaded('what draws a graph', error, { code: 'GRAPH_NOT_LOADED', hint: 'Reload the page.' })
  })
  const now = opening()
  return now && openDrawing(now)
}
