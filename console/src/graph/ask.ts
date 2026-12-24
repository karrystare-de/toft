// Asking for a graph again and again: a large level takes the server a while to read, so it is told
// which answer the page has, and sends another only when there is one.
import { get, inLevel, type Query } from '../api'
import type { GraphAnswer } from './shapes'

const content = (answer: GraphAnswer) => JSON.stringify({ ...answer, state: null })

/** The graph `query` asks for: `had` itself while it would be the same, so that it is not drawn
 * again. */
export async function askGraph(level: string, query: Query, had: GraphAnswer | null, signal: AbortSignal): Promise<GraphAnswer> {
  const said = await get<GraphAnswer>(inLevel(level, 'graph'), { ...query, unless_state: had?.state }, signal)
  if (!had || (!said.unchanged && content(said) !== content(had))) return said
  had.state = said.state // what changed is not in it: the next time goes by this one
  return had
}
