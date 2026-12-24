// What the console says of a graph (src/toft/console/screens/graph.py).

export interface GraphNode {
  id: string
  type: string
  kind: string | null
  name: string
  level: string
  stage: string | null
  status: string
  tags: string[]
}
/** From `source` to `target`: an artifact, or a run (`run:ID`), which no picture draws. */
export interface GraphLink {
  id: string
  source: string
  type: string
  target: string
  written_by: string
}
export interface GraphCount { filter: string; value: string | null; count: number }
export interface GraphAnswer {
  nodes: GraphNode[]
  links: GraphLink[]
  counts: GraphCount[]
  /** Which answer it is: the server leaves the next one out while it would be this (`ask.ts`). */
  state: string
  unchanged: boolean
  /** The artifacts here have more links between them than one picture draws: it has the newest. */
  more_links: boolean
}

export const countOf = (counts: readonly GraphCount[], filter: string, value: string | null = null): number =>
  counts.find((count) => count.filter === filter && count.value === value)?.count ?? 0

/** What a link has at its other end, seen from `id`; null for a link that is not of it. */
export const otherEnd = (link: GraphLink, id: string): string | null =>
  link.source === id ? link.target : link.target === id ? link.source : null
