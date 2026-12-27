// How a graph looks, and the words that say the same: a colour is never the only sign.
import { visible } from '../text'
import type { GraphNode } from './shapes'

const KINDS: Record<string, string> = {
  // documents, by their kind
  idea: '#b4690e', decision: '#2c5bd8', concept: '#0e7490', design: '#5338b0', problem: '#b42318', research: '#7a6500',
  'meeting notes': '#6a6c72', runbook: '#1b8a4c', pattern: '#a3477f', 'daily log': '#45474d', snippet: '#85878d',
  reference: '#85878d', initiative: '#1d1f22',
  // the others, by their type
  project: '#2c5bd8', scope: '#45474d', lake: '#0e7490', lake_table: '#0e7490', pipeline: '#1b8a4c', task: '#7a4fc8',
  query: '#b4690e', notebook: '#a3477f',
}
/** What it is called: a document by its kind, any other by its type. */
export const calledOf = (node: Pick<GraphNode, 'kind' | 'type'>): string => node.kind ?? node.type
export const colourOf = (called: string): string => KINDS[called.toLowerCase()] ?? '#6a6c72'
/** A document is a circle, anything else a square. */
export const isRound = (node: Pick<GraphNode, 'type'>): boolean => node.type === 'document'

export const WIDEST = 44 // px: a sign, at a scale of 1
/** How wide the sign of one with so many links is: the more, the larger. */
export const sizeOf = (links: number): number => Math.min(WIDEST, 18 + links * 3)

export type Line = 'solid' | 'dashed' | 'dotted'
const LINKS: Record<string, [string, Line]> = {
  mentions: ['#7e8087', 'dashed'], implements: ['#2c5bd8', 'solid'], depends_on: ['#1b8a4c', 'solid'],
  part_of: ['#7a4fc8', 'solid'], alternative_to: ['#b4690e', 'solid'], references: ['#0e7490', 'solid'],
  explains: ['#5338b0', 'solid'], supports: ['#5338b0', 'dotted'], derived_from: ['#a15c00', 'dotted'],
  produced_by: ['#0e7490', 'dotted'], supersedes: ['#b42318', 'solid'], related_to: ['#85878d', 'solid'],
  used_by: ['#a3477f', 'solid'], solves: ['#1b8a4c', 'dotted'], validates: ['#b42318', 'dotted'],
}
/** Every way an artifact can link to another. */
export const LINK_TYPES: readonly string[] = Object.keys(LINKS)
export function lineOf(type: string): { colour: string; line: Line } {
  const [colour, line] = LINKS[type] ?? ['#6a6c72', 'solid']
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
