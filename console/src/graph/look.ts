// How a graph looks, and the words that say the same: a colour is never the only sign. The colours are
// names of `colours.css`.
import { visible } from '../text'
import type { GraphNode } from './shapes'

const KINDS: Record<string, string> = {
  // documents, by their kind
  idea: '--kind-amber', decision: '--kind-blue', concept: '--kind-teal', design: '--kind-violet', problem: '--kind-red',
  research: '--kind-olive', 'meeting notes': '--kind-grey', runbook: '--kind-green', pattern: '--kind-pink',
  'daily log': '--kind-dark', snippet: '--kind-pale', reference: '--kind-pale', initiative: '--kind-ink',
  // the others, by their type
  project: '--kind-blue', scope: '--kind-dark', lake: '--kind-teal', lake_table: '--kind-teal', pipeline: '--kind-green',
  task: '--kind-purple', query: '--kind-amber', notebook: '--kind-pink',
}
/** What it is called: a document by its kind, any other by its type. */
export const calledOf = (node: Pick<GraphNode, 'kind' | 'type'>): string => node.kind ?? node.type
/** The name of its colour: a page takes it as `var(…)`, a canvas its value (`valueOf`). */
export const colourOf = (called: string): string => KINDS[called.toLowerCase()] ?? '--kind-grey'
/** A document is a circle, anything else a square. */
export const isRound = (node: Pick<GraphNode, 'type'>): boolean => node.type === 'document'

export const WIDEST = 44 // px: a sign, at a scale of 1
/** How wide the sign of one with so many links is: the more, the larger. */
export const sizeOf = (links: number): number => Math.min(WIDEST, 18 + links * 3)

export type Line = 'solid' | 'dashed' | 'dotted'
const LINKS: Record<string, [string, Line]> = {
  mentions: ['--kind-pale', 'dashed'], implements: ['--kind-blue', 'solid'], depends_on: ['--kind-green', 'solid'],
  part_of: ['--kind-purple', 'solid'], alternative_to: ['--kind-amber', 'solid'], references: ['--kind-teal', 'solid'],
  explains: ['--kind-violet', 'solid'], supports: ['--kind-violet', 'dotted'], derived_from: ['--kind-amber', 'dotted'],
  produced_by: ['--kind-teal', 'dotted'], supersedes: ['--kind-red', 'solid'], related_to: ['--kind-pale', 'solid'],
  used_by: ['--kind-pink', 'solid'], solves: ['--kind-green', 'dotted'], validates: ['--kind-red', 'dotted'],
}
/** Every way an artifact can link to another. */
export const LINK_TYPES: readonly string[] = Object.keys(LINKS)
export function lineOf(type: string): { colour: string; line: Line } {
  const [colour, line] = LINKS[type] ?? ['--kind-grey', 'solid']
  return { colour, line }
}

/** Its name without `personal:`, which the words under it say. */
export const nameOf = (node: Pick<GraphNode, 'id' | 'name'>): string =>
  visible(node.id.startsWith('personal:') ? node.name.replace(/^personal:/, '') : node.name)
/** What is to be said of it besides its name: whose it is, when it is read-only here, and a status
 * other than active. */
export const besideName = (node: Pick<GraphNode, 'id' | 'status'>): string[] => [
  ...(node.id.startsWith('personal:') ? ['personal'] : []), ...(node.status === 'active' ? [] : [visible(node.status)]),
]
/** What shows beside the mouse: its whole name, its kind, whose it is (`level`, or Personal's) and a
 * status other than active. */
export const tipOf = (node: Pick<GraphNode, 'id' | 'name' | 'kind' | 'type' | 'status'>, level: string): string => [
  nameOf(node), visible(calledOf(node)), node.id.startsWith('personal:') ? 'Personal' : level, ...(node.status === 'active' ? [] : [visible(node.status)]),
].join(' · ')
