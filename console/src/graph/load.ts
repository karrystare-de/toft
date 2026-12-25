// Opens a drawing for a page that has something to draw. Cytoscape.js is loaded with the first of
// them, so that no other page waits for it.
import { Failure } from '../api'
import { fromConsole } from '../recognise'
import type { Drawing, Opening } from './draw'

/** Null when `opening` has nothing to open by the time it is there: its page was left. */
export async function drawWhenLoaded(opening: () => Opening | null): Promise<Drawing | null> {
  const { openDrawing } = await fromConsole(() => import('./draw')).catch(() => {
    throw new Failure({
      code: 'GRAPH_NOT_LOADED',
      message: 'what draws a graph could not be loaded, so it does not show here',
      hint: 'Reload the page. If the console was stopped, start it again with toft console.',
    })
  })
  const now = opening()
  return now && openDrawing(now)
}
